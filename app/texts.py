"""The words on receipts and on the page that checks them."""
from datetime import datetime

MONTHS_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

TEXTS = {
    "en": {
        "invoice": "INVOICE",
        "order_receipt": "RECEIPT",
        "bill_to": "Bill To",
        "details": "Details",
        "order": "Order",
        "issue_date": "Issue date",
        "due_date": "Due date",
        "description": "Description",
        "quantity": "Qty",
        "unit_price": "Unit Price",
        "amount": "Amount",
        "subtotal": "Subtotal",
        "tax": "Tax",
        "total": "Total",
        "tax_included": "Prices include tax.",
        "notes": "Notes",
        "thanks": "Thank you for your business.",
        "not_fiscal": "",
        "scan": "Scan to check that this receipt is real, or type its code at",
        "status": {
            "draft": "draft", "sent": "sent", "paid": "paid", "cancelled": "cancelled", "refunded": "refunded",
        },
        "check_title": "Check a receipt",
        "check_how": "Type the code printed next to the receipt's QR code.",
        "check_code": "Code",
        "check_button": "Check",
        "check_another": "Check another",
        "open_order": "Open the order (store staff)",
        "number": "Number",
        "date": "Date",
        "outcome": {
            "valid": ("Real receipt", "This business issued it, and it is paid."),
            "unpaid": ("Real, not paid yet", "This business issued it, and is waiting for the payment."),
            "collected": ("Already collected", "The receipt is real, but its order was already handed over."),
            "void": ("No longer valid", "This business issued it, and later cancelled or refunded it."),
            "unknown": ("Not found", "This business has no receipt with that code. Check that it is typed correctly."),
        },
    },
    "es": {
        "invoice": "NOTA DE VENTA",
        "order_receipt": "COMPROBANTE DE COMPRA",
        "bill_to": "Cliente",
        "details": "Datos",
        "order": "Pedido",
        "issue_date": "Fecha",
        "due_date": "Fecha límite de pago",
        "description": "Descripción",
        "quantity": "Cant.",
        "unit_price": "Precio",
        "amount": "Importe",
        "subtotal": "Subtotal",
        "tax": "IVA",
        "total": "Total",
        "tax_included": "Los precios incluyen IVA.",
        "notes": "Notas",
        "thanks": "Gracias por tu compra.",
        "not_fiscal": "Este documento no es un comprobante fiscal.",
        "scan": "Escanea para confirmar que es auténtico, o escribe su código en",
        "status": {
            "draft": "borrador", "sent": "por pagar", "paid": "pagado",
            "cancelled": "cancelado", "refunded": "reembolsado",
        },
        "check_title": "Revisar un comprobante",
        "check_how": "Escribe el código que está junto al QR del comprobante.",
        "check_code": "Código",
        "check_button": "Revisar",
        "check_another": "Revisar otro",
        "open_order": "Abrir el pedido (personal de la tienda)",
        "number": "Número",
        "date": "Fecha",
        "outcome": {
            "valid": ("Comprobante auténtico", "Lo emitió este negocio y está pagado."),
            "unpaid": ("Auténtico, por pagar", "Lo emitió este negocio y todavía espera el pago."),
            "collected": ("Ya se entregó", "El comprobante es auténtico, pero su pedido ya se entregó."),
            "void": ("Ya no es válido", "Lo emitió este negocio y después lo canceló o devolvió el dinero."),
            "unknown": ("No encontrado", "Este negocio no tiene un comprobante con ese código. Revisa que esté bien escrito."),
        },
    },
}


def format_day(date: datetime, language: str) -> str:
    if language == "es":
        return f"{date.day} de {MONTHS_ES[date.month - 1]} de {date.year}"
    return date.strftime("%b %d, %Y")
