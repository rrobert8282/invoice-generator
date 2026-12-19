from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import case, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.auth import get_current_user
from app import models, schemas
from app.rate_limit import limit_pdfs
from app.services.pdf_service import render_invoice_pdf

router = APIRouter(tags=["invoices"])


# ---- internal helpers -------------------------------------------------

def get_invoice_or_404(invoice_id: str, current_user: models.User, db: Session) -> models.Invoice:
    invoice = (
        db.query(models.Invoice)
        .options(joinedload(models.Invoice.line_items), joinedload(models.Invoice.client))
        .filter(models.Invoice.id == invoice_id, models.Invoice.user_id == current_user.id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


def get_owned_client_or_404(client_id: str, current_user: models.User, db: Session) -> models.Client:
    client = (
        db.query(models.Client)
        .filter(models.Client.id == client_id, models.Client.user_id == current_user.id)
        .first()
    )
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


def get_line_item_or_404(line_item_id: str, current_user: models.User, db: Session) -> models.LineItem:
    line_item = (
        db.query(models.LineItem)
        .join(models.Invoice)
        .filter(models.LineItem.id == line_item_id, models.Invoice.user_id == current_user.id)
        .first()
    )
    if line_item is None:
        raise HTTPException(status_code=404, detail="Line item not found")
    return line_item


def ensure_draft(invoice: models.Invoice):
    """Line items and most invoice fields are only editable while status is draft.
    Once an invoice is sent, it's treated as a frozen document -- see the
    architecture notes on why totals are stored rather than derived live."""
    if invoice.status != models.InvoiceStatus.draft:
        raise HTTPException(
            status_code=400,
            detail=f"Invoice is {invoice.status.value}; only draft invoices can be modified",
        )


MAX_AMOUNT = Decimal("99999999.99")  # the largest value the amount columns hold


def line_total(quantity: Decimal, unit_price: Decimal) -> Decimal:
    return (quantity * unit_price).quantize(Decimal("0.01"))


def recompute_totals(invoice: models.Invoice):
    subtotal = sum((item.line_total for item in invoice.line_items), Decimal("0"))
    tax_amount = (subtotal * invoice.tax_rate / Decimal("100")).quantize(Decimal("0.01"))
    if subtotal + tax_amount > MAX_AMOUNT:
        raise HTTPException(status_code=422, detail=f"Invoice total may not exceed {MAX_AMOUNT}")
    invoice.subtotal = subtotal
    invoice.tax_amount = tax_amount
    invoice.total = subtotal + tax_amount


def _is_overdue(invoice: models.Invoice) -> bool:
    """'Overdue' is deliberately not a stored status (see architecture notes) --
    it's a sent invoice whose due date has passed, computed at read time so it's
    never possible for the stored status and the real-world due date to drift
    out of sync with each other."""
    if invoice.status != models.InvoiceStatus.sent:
        return False
    due = invoice.due_date
    if due.tzinfo is None:  # SQLite doesn't reliably round-trip tzinfo; assume UTC
        due = due.replace(tzinfo=timezone.utc)
    return due < datetime.now(timezone.utc)


def serialize_invoice(invoice: models.Invoice) -> schemas.InvoiceOut:
    out = schemas.InvoiceOut.model_validate(invoice)
    if _is_overdue(invoice):
        out.status = "overdue"
    return out


def next_invoice_number(user_id: str, db: Session) -> str:
    """Numbers run per user and restart each year. A single UPDATE, so simultaneous
    requests wait for each other and can never get the same number."""
    year = datetime.now(timezone.utc).year
    number = db.scalar(
        update(models.User)
        .where(models.User.id == user_id)
        .values(
            last_invoice_number=case(
                (models.User.invoice_year == year, models.User.last_invoice_number + 1), else_=1
            ),
            invoice_year=year,
        )
        .returning(models.User.last_invoice_number)
        .execution_options(synchronize_session=False)
    )
    return f"INV-{year}-{number:04d}"


# ---- invoice endpoints --------------------------------------------------

@router.post("/invoices", response_model=schemas.InvoiceOut, status_code=201)
def create_invoice(
    payload: schemas.InvoiceCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Confirms the client both exists AND belongs to this user -- creating an
    # invoice against someone else's client returns 404, same as any other
    # cross-user access attempt in this API.
    get_owned_client_or_404(payload.client_id, current_user, db)

    invoice = models.Invoice(
        user_id=current_user.id,
        invoice_number=next_invoice_number(current_user.id, db),
        client_id=payload.client_id,
        issue_date=payload.issue_date,
        due_date=payload.due_date,
        tax_rate=payload.tax_rate,
        notes=payload.notes,
    )

    for item_payload in payload.line_items:
        invoice.line_items.append(
            models.LineItem(
                description=item_payload.description,
                quantity=item_payload.quantity,
                unit_price=item_payload.unit_price,
                line_total=line_total(item_payload.quantity, item_payload.unit_price),
            )
        )

    recompute_totals(invoice)

    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


def status_filter(status: str) -> list:
    """The SQL version of _is_overdue: "overdue" is a view over sent invoices, so "sent" leaves those out."""
    now = datetime.now(timezone.utc)
    if status == "overdue":
        return [models.Invoice.status == models.InvoiceStatus.sent, models.Invoice.due_date < now]
    if status == "sent":
        return [models.Invoice.status == models.InvoiceStatus.sent, models.Invoice.due_date >= now]
    return [models.Invoice.status == models.InvoiceStatus(status)]


VALID_STATUS_FILTERS = {"draft", "sent", "paid", "overdue"}


@router.get("/invoices", response_model=list[schemas.InvoiceOut])
def list_invoices(
    client_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1_000_000),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if status is not None and status not in VALID_STATUS_FILTERS:
        raise HTTPException(
            status_code=400,
            detail=f"status must be one of {sorted(VALID_STATUS_FILTERS)}",
        )

    query = (
        db.query(models.Invoice)
        .options(selectinload(models.Invoice.line_items))
        .filter(models.Invoice.user_id == current_user.id)
    )
    if client_id is not None:
        query = query.filter(models.Invoice.client_id == client_id)

    if status is not None:
        query = query.filter(*status_filter(status))

    invoices = query.order_by(models.Invoice.created_at.desc(), models.Invoice.id).limit(limit).offset(offset)
    return [serialize_invoice(invoice) for invoice in invoices]


@router.get("/invoices/{invoice_id}", response_model=schemas.InvoiceOut)
def get_invoice(
    invoice_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    return serialize_invoice(invoice)


@router.patch("/invoices/{invoice_id}", response_model=schemas.InvoiceOut)
def update_invoice(
    invoice_id: str,
    payload: schemas.InvoiceUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    ensure_draft(invoice)

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(invoice, field, value)

    if "tax_rate" in updates:
        recompute_totals(invoice)

    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


@router.delete("/invoices/{invoice_id}", status_code=204)
def delete_invoice(
    invoice_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    ensure_draft(invoice)
    db.delete(invoice)
    db.commit()


# ---- line item endpoints -------------------------------------------------

@router.post("/invoices/{invoice_id}/line-items", response_model=schemas.InvoiceOut, status_code=201)
def add_line_item(
    invoice_id: str,
    payload: schemas.LineItemCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    ensure_draft(invoice)

    if len(invoice.line_items) >= schemas.MAX_LINE_ITEMS:
        raise HTTPException(status_code=422, detail=f"An invoice may have at most {schemas.MAX_LINE_ITEMS} line items")

    invoice.line_items.append(
        models.LineItem(
            description=payload.description,
            quantity=payload.quantity,
            unit_price=payload.unit_price,
            line_total=line_total(payload.quantity, payload.unit_price),
        )
    )
    recompute_totals(invoice)

    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


@router.patch("/line-items/{line_item_id}", response_model=schemas.InvoiceOut)
def update_line_item(
    line_item_id: str,
    payload: schemas.LineItemUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    line_item = get_line_item_or_404(line_item_id, current_user, db)
    invoice = get_invoice_or_404(line_item.invoice_id, current_user, db)
    ensure_draft(invoice)

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(line_item, field, value)
    line_item.line_total = line_total(line_item.quantity, line_item.unit_price)

    recompute_totals(invoice)

    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


@router.delete("/line-items/{line_item_id}", response_model=schemas.InvoiceOut)
def delete_line_item(
    line_item_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    line_item = get_line_item_or_404(line_item_id, current_user, db)
    invoice = get_invoice_or_404(line_item.invoice_id, current_user, db)
    ensure_draft(invoice)

    db.delete(line_item)
    db.flush()
    db.refresh(invoice)
    recompute_totals(invoice)

    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


# ---- status transitions ---------------------------------------------------

@router.post("/invoices/{invoice_id}/send", response_model=schemas.InvoiceOut)
def send_invoice(
    invoice_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    if invoice.status != models.InvoiceStatus.draft:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot send an invoice that is {invoice.status.value}; only draft invoices can be sent",
        )
    if not invoice.line_items:
        raise HTTPException(status_code=400, detail="Cannot send an invoice with no line items")

    invoice.status = models.InvoiceStatus.sent
    invoice.sent_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


@router.post("/invoices/{invoice_id}/mark-paid", response_model=schemas.InvoiceOut)
def mark_invoice_paid(
    invoice_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    # Note: this also covers the "overdue" case -- overdue is a display-only view
    # over a sent invoice (see _is_overdue), so the real stored status here is
    # still `sent`, and marking it paid works exactly the same way.
    if invoice.status != models.InvoiceStatus.sent:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot mark paid an invoice that is {invoice.status.value}; it must be sent first",
        )

    invoice.status = models.InvoiceStatus.paid
    invoice.paid_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


# ---- PDF ---------------------------------------------------------------

@router.get("/invoices/{invoice_id}/pdf", dependencies=[Depends(limit_pdfs)])
def get_invoice_pdf(
    invoice_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    pdf_bytes = render_invoice_pdf(invoice, invoice.client)
    filename = f"invoice-{invoice.invoice_number}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
