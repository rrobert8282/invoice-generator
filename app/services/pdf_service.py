from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML
from weasyprint.urls import URLFetcher

from app import models

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

# Autoescape: invoice text is user input, and markup in it would make WeasyPrint
# fetch whatever it points to while rendering.
_env = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=select_autoescape(["html"]))

# Swap this for a real business name/logo once you have one -- Phase 6 candidate:
# make this per-user/configurable instead of hardcoded.
BUSINESS_NAME = "Your Business Name"

# The template needs no outside files, so any URL here came from user input and could
# read server files (file://) or reach internal hosts.
_no_fetching = URLFetcher(allowed_protocols=())


def render_invoice_pdf(invoice: models.Invoice, client: models.Client) -> bytes:
    """Renders an Invoice + its Client into invoice PDF bytes.
    Kept as a standalone function (not inline in the router) so it can be
    unit-tested with a plain model instance, no HTTP layer involved."""
    template = _env.get_template("invoice.html")
    html_content = template.render(
        invoice=invoice,
        client=client,
        business_name=BUSINESS_NAME,
    )
    return HTML(string=html_content, url_fetcher=_no_fetching).write_pdf()
