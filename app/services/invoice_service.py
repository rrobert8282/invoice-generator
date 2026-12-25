"""The rules every invoice follows, whether it is typed by hand or comes from a store."""
import secrets
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import case, update
from sqlalchemy.orm import Session

from app import models, schemas

MAX_AMOUNT = Decimal("99999999.99")  # the largest value the amount columns hold
CENT = Decimal("0.01")

CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that are confused when typed from paper
CODE_LENGTH = 16  # about 79 random bits: cannot be guessed


def new_line_item(item: schemas.LineItemCreate) -> models.LineItem:
    return models.LineItem(
        description=item.description,
        quantity=item.quantity,
        unit_price=item.unit_price,
        line_total=line_total(item.quantity, item.unit_price),
    )


def line_total(quantity: Decimal, unit_price: Decimal) -> Decimal:
    return (quantity * unit_price).quantize(CENT)


def recompute_totals(invoice: models.Invoice):
    lines = sum((item.line_total for item in invoice.line_items), Decimal("0"))
    if invoice.prices_include_tax:
        tax_amount = (lines * invoice.tax_rate / (100 + invoice.tax_rate)).quantize(CENT)
        subtotal = lines - tax_amount
    else:
        tax_amount = (lines * invoice.tax_rate / 100).quantize(CENT)
        subtotal = lines
    if subtotal + tax_amount > MAX_AMOUNT:
        raise HTTPException(status_code=422, detail=f"Invoice total may not exceed {MAX_AMOUNT}")
    invoice.subtotal = subtotal
    invoice.tax_amount = tax_amount
    invoice.total = subtotal + tax_amount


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


def issue(invoice: models.Invoice, buyer: dict | None):
    """From here on it is a document someone may hold: later changes to the client
    do not reach it, and its code proves that it is real."""
    invoice.issued_buyer = buyer
    invoice.verification_code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
    invoice.sent_at = invoice.sent_at or datetime.now(timezone.utc)
