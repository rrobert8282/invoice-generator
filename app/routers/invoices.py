from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.auth import get_current_user
from app import models, schemas
from app.rate_limit import limit_pdfs
from app.services.invoice_service import issue, line_total, new_line_item, next_invoice_number, recompute_totals
from app.services.pdf_service import pdf_response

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
        prices_include_tax=payload.prices_include_tax,
        notes=payload.notes,
        line_items=[new_line_item(item) for item in payload.line_items],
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


VALID_STATUS_FILTERS = {"draft", "sent", "paid", "overdue", "cancelled", "refunded"}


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
        .options(selectinload(models.Invoice.line_items), selectinload(models.Invoice.client))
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

    if "tax_rate" in updates or "prices_include_tax" in updates:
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

    invoice.line_items.append(new_line_item(payload))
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
    issue(invoice, invoice.buyer)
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


@router.post("/invoices/{invoice_id}/cancel", response_model=schemas.InvoiceOut)
def cancel_invoice(
    invoice_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """An issued invoice is never deleted: whoever holds it can see that it no longer counts."""
    invoice = get_invoice_or_404(invoice_id, current_user, db)
    if invoice.order_reference is not None:
        raise HTTPException(status_code=400, detail="This receipt follows its order: cancel or refund it in the store")

    after = {
        models.InvoiceStatus.sent: models.InvoiceStatus.cancelled,
        models.InvoiceStatus.paid: models.InvoiceStatus.refunded,
    }
    if invoice.status not in after:
        raise HTTPException(status_code=400, detail=f"Cannot cancel an invoice that is {invoice.status.value}")

    invoice.status = after[invoice.status]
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
    return pdf_response(invoice)
