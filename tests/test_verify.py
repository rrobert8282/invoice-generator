"""The public page behind a receipt's QR code."""
import os
import subprocess
import sys

import pytest

from app import config
from app.rate_limit import CHECKS_PER_IP
from tests.test_invoices import draft_invoice_with_item
from tests.test_orders import ORDER, URL, saved, store  # noqa: F401 -- store is a fixture


def issued(client):
    invoice = draft_invoice_with_item(client)
    return client.post(f"/invoices/{invoice['id']}/send").json()


@pytest.fixture
def order_code(client, store):  # noqa: F811
    store.put(URL, json=ORDER)
    return saved(client)[0]["verification_code"]


def test_each_state_has_its_own_answer(client, store, unauthenticated_client):  # noqa: F811
    invoice = issued(client)
    page = lambda: unauthenticated_client.get(f"/v/{invoice['verification_code']}").text  # noqa: E731
    assert "Real, not paid yet" in page()
    client.post(f"/invoices/{invoice['id']}/mark-paid")
    assert "Real receipt" in page()
    client.post(f"/invoices/{invoice['id']}/cancel")
    assert "No longer valid" in page()


@pytest.mark.parametrize(
    "status, answer", [("paid", "Real receipt"), ("collected", "Already collected"), ("refunded", "No longer valid")]
)
def test_orders_follow_the_store(store, order_code, status, answer):  # noqa: F811
    store.put(URL, json=ORDER | {"status": status})
    assert answer in store.get(f"/v/{order_code}").text


def test_the_page_proves_the_sale_without_saying_who_or_what(store, order_code):  # noqa: F811
    page = store.get(f"/v/{order_code}")
    for shown in ["20261223-ABC234", "$400.00", "Dec 23, 2026", "https://store.example.com/admin/orders/20261223-ABC234"]:
        assert shown in page.text
    for private in ["Ana", "ana@example.com", "55 1234 5678", "Juárez", "Vaso"]:
        assert private not in page.text


def test_a_code_can_be_typed_in_any_way(unauthenticated_client, order_code):
    typed = f" {order_code[:4]}-{order_code[4:8]} {order_code[8:]}".lower()
    assert "Real receipt" in unauthenticated_client.get("/v", params={"code": typed}).text


@pytest.mark.parametrize("code", ["A" * 16, "short", "<script>alert(1)</script>", "é" * 16, "%"])
def test_unknown_codes_are_not_found(client, unauthenticated_client, code):
    page = unauthenticated_client.get("/v", params={"code": code})
    assert page.status_code == 404
    assert "Not found" in page.text
    assert "<script>" not in page.text


def test_a_draft_has_no_code(client):
    assert draft_invoice_with_item(client)["verification_code"] is None


def test_the_page_is_private_and_cannot_be_framed(unauthenticated_client):
    headers = unauthenticated_client.get("/v").headers
    assert "default-src 'none'" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-robots-tag"] == "noindex"


def test_guessing_codes_is_limited_per_address(unauthenticated_client):
    check = lambda ip: unauthenticated_client.get("/v/x", headers={"CF-Connecting-IP": ip}).status_code  # noqa: E731
    assert [check("203.0.113.1") for _ in range(CHECKS_PER_IP.amount + 1)] == [404] * CHECKS_PER_IP.amount + [429]
    assert check("203.0.113.2") == 404


def test_only_the_configured_header_says_who_is_asking(unauthenticated_client, monkeypatch):
    monkeypatch.setattr(config, "CLIENT_IP_HEADER", "")
    statuses = [
        unauthenticated_client.get("/v/x", headers={"CF-Connecting-IP": f"203.0.113.{i}"}).status_code
        for i in range(CHECKS_PER_IP.amount + 1)
    ]
    assert statuses[-1] == 429


def test_registration_is_closed_outside_the_demo(unauthenticated_client, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    account = {"email": "new@example.com", "password": "testpassword123"}
    assert unauthenticated_client.post("/auth/register", json=account).status_code == 403


def start_with(**changes):
    env = {name: value for name, value in (os.environ | changes).items() if value is not None}
    code = "from app.main import app; print([getattr(r, 'path', '') for r in app.routes])"
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)


def test_the_docs_are_closed_outside_the_demo():
    result = start_with(PUBLIC_DEMO=None)
    assert result.returncode == 0
    assert "/docs" not in result.stdout and "/openapi.json" not in result.stdout


@pytest.mark.parametrize(
    "name, value", [("BUSINESS_NAME", None), ("PUBLIC_URL", None), ("PUBLIC_URL", "receipts.example.com"), ("LANGUAGE", "xx")]
)
def test_the_app_refuses_to_start_with_wrong_settings(name, value):
    result = start_with(**{name: value})
    assert result.returncode != 0
    assert f"{name} must" in result.stderr
