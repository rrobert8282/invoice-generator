"""The public page a receipt's QR code opens. Anyone can hold a receipt, so it shows only
what proves it: never who bought or what."""
import re

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import config, models
from app.database import get_db
from app.rate_limit import limit_checks
from app.services.invoice_service import CODE_LENGTH
from app.services.pdf_service import render_template

router = APIRouter(prefix="/v", include_in_schema=False, dependencies=[Depends(limit_checks)])

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
}


def find_receipt(typed: str, db: Session) -> models.Invoice | None:
    code = re.sub(r"[^A-Z0-9]", "", typed.upper())
    if len(code) != CODE_LENGTH:
        return None
    return db.query(models.Invoice).filter(models.Invoice.verification_code == code).first()


def outcome_of(invoice: models.Invoice | None) -> str:
    if invoice is None:
        return "unknown"
    if invoice.status in (models.InvoiceStatus.cancelled, models.InvoiceStatus.refunded):
        return "void"
    if invoice.collected_at is not None:
        return "collected"
    return "valid" if invoice.status == models.InvoiceStatus.paid else "unpaid"


def order_link(invoice: models.Invoice | None) -> str | None:
    if invoice is None or invoice.order_reference is None or not config.STORE_URL:
        return None
    return f"{config.STORE_URL}/admin/orders/{invoice.order_reference}"


def page(typed: str | None, db: Session) -> Response:
    invoice = find_receipt(typed, db) if typed else None
    outcome = outcome_of(invoice) if typed else None
    html = render_template("verify.html", invoice=invoice, outcome=outcome, order_link=order_link(invoice))
    return HTMLResponse(html, status_code=404 if outcome == "unknown" else 200, headers=HEADERS)


@router.get("")
def check_typed_code(code: str | None = Query(None, max_length=64), db: Session = Depends(get_db)):
    return page(code, db)


@router.get("/{code}")
def check_scanned_code(code: str, db: Session = Depends(get_db)):
    return page(code[:64], db)
