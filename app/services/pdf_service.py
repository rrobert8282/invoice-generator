from pathlib import Path

import segno
from fastapi import Response
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup
from weasyprint import HTML
from weasyprint.urls import URLFetcher

from app import config, models
from app.texts import TEXTS, format_day

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def make_environment() -> Environment:
    # Autoescape: invoice text is user input, and markup in it would make WeasyPrint
    # fetch whatever it points to while rendering.
    env = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=select_autoescape(["html"]))
    env.globals.update(config=config, language=config.LANGUAGE, text=TEXTS[config.LANGUAGE])
    env.filters["day"] = lambda date: format_day(date, config.LANGUAGE)
    env.filters["money"] = "${:,.2f}".format
    env.filters["quantity"] = lambda number: f"{number:.2f}".removesuffix(".00")
    env.filters["code"] = grouped
    return env


def grouped(code: str) -> str:
    """ABCD-EFGH-...: easier to type from paper."""
    return "-".join(code[i : i + 4] for i in range(0, len(code), 4))


_env = make_environment()

# The template needs no outside files, so any URL here came from user input and could
# read server files (file://) or reach internal hosts.
_no_fetching = URLFetcher(allowed_protocols=())


def render_template(name: str, **values) -> str:
    return _env.get_template(name).render(**values)


def qr_code(url: str) -> Markup:
    # Drawn in the page itself, because nothing may be fetched. Safe markup: segno only draws shapes.
    return Markup(segno.make(url, error="m", micro=False).svg_inline(omitsize=True, border=0))


def render_invoice_pdf(invoice: models.Invoice) -> bytes:
    code = invoice.verification_code
    html = render_template(
        "invoice.html",
        invoice=invoice,
        buyer=invoice.buyer,
        qr=qr_code(f"{config.PUBLIC_URL}/v/{code}") if code else None,
    )
    return HTML(string=html, url_fetcher=_no_fetching).write_pdf()


def pdf_response(invoice: models.Invoice) -> Response:
    return Response(
        content=render_invoice_pdf(invoice),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="invoice-{invoice.invoice_number}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )
