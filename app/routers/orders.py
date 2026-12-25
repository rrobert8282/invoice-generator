"""What a store calls about its own orders, with its API key."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models, schemas
from app.auth import get_store_account
from app.database import get_db
from app.rate_limit import limit_store
from app.services.invoice_service import issue, new_line_item, next_invoice_number, recompute_totals
from app.services.pdf_service import pdf_response

router = APIRouter(prefix="/orders", tags=["orders"], dependencies=[Depends(limit_store)])

Reference = Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{1,40}$")]


def find_order(reference: str, account: models.User, db: Session) -> models.Invoice | None:
    return (
        db.query(models.Invoice)
        .filter(models.Invoice.user_id == account.id, models.Invoice.order_reference == reference)
        .first()
    )


def new_receipt(reference: str, order: schemas.OrderIn, account: models.User, db: Session) -> models.Invoice:
    invoice = models.Invoice(
        user_id=account.id,
        order_reference=reference,
        status=models.InvoiceStatus.paid,
        issue_date=order.issue_date,
        due_date=order.issue_date,
        paid_at=datetime.now(timezone.utc),
        # The store does not say which rate each product has, so none is shown.
        tax_rate=Decimal("0"),
        prices_include_tax=True,
        line_items=[new_line_item(item) for item in order.line_items],
    )
    recompute_totals(invoice)
    if invoice.total != order.total:
        raise HTTPException(status_code=422, detail=f"The lines add up to {invoice.total}, not {order.total}")
    issue(invoice, order.buyer.model_dump() if order.buyer else None)
    invoice.invoice_number = next_invoice_number(account.id, db)
    db.add(invoice)
    return invoice


def follow(invoice: models.Invoice, status: str):
    """Only forwards: a late or repeated message never brings back a refunded or collected receipt."""
    if status == "refunded":
        invoice.status = models.InvoiceStatus.refunded
    if status == "collected" and invoice.collected_at is None:
        invoice.collected_at = datetime.now(timezone.utc)


@router.put("/{reference}", response_model=schemas.OrderOut)
def save_order(
    reference: Reference,
    order: schemas.OrderIn,
    account: models.User = Depends(get_store_account),
    db: Session = Depends(get_db),
):
    """Safe to repeat: the first call makes the receipt, and later ones only move its state."""
    account_id = account.id
    invoice = find_order(reference, account, db) or new_receipt(reference, order, account, db)
    follow(invoice, order.status)
    try:
        db.commit()
    except IntegrityError:
        # Another request made it at the same moment. That one stays.
        db.rollback()
        invoice = find_order(reference, db.get(models.User, account_id), db)
        if invoice is None:
            raise
        follow(invoice, order.status)
        db.commit()
    return schemas.OrderOut(invoice_number=invoice.invoice_number, status=invoice.status.value)


@router.get("/{reference}/pdf")
def get_order_pdf(
    reference: Reference,
    account: models.User = Depends(get_store_account),
    db: Session = Depends(get_db),
):
    invoice = find_order(reference, account, db)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return pdf_response(invoice)
