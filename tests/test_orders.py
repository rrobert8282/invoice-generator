"""What a store can do with its key, and what nobody else can."""
import pytest

from app import models
from app.auth import hash_api_key
from app.main import MAX_BODY_BYTES
from app.rate_limit import REQUESTS_PER_STORE
from tests.test_invoices import _extract_pdf_text

KEY = "a-store-key-only-for-tests"
URL = "/orders/20261223-ABC234"

ORDER = {
    "status": "paid",
    "issue_date": "2026-12-23T00:00:00Z",
    "buyer": {"name": "Ana Ruiz", "email": "ana@example.com", "phone": "55 1234 5678", "address": "Av. Juárez 10"},
    "line_items": [
        {"description": "Vaso turquesa", "quantity": "2", "unit_price": "140.00"},
        {"description": "Envío", "quantity": "1", "unit_price": "120.00"},
    ],
    "total": "400.00",
}


def give_key(db_session, email, key):
    db_session.query(models.User).filter_by(email=email).one().api_key_hash = hash_api_key(key)
    db_session.commit()


@pytest.fixture
def store(client, db_session, unauthenticated_client):
    give_key(db_session, "default@example.com", KEY)
    unauthenticated_client.headers.update({"X-API-Key": KEY})
    return unauthenticated_client


def saved(client):
    return client.get("/invoices").json()


def test_an_order_becomes_a_paid_receipt(client, store):
    response = store.put(URL, json=ORDER)
    assert response.status_code == 200
    [invoice] = saved(client)
    assert response.json() == {"invoice_number": invoice["invoice_number"], "status": "paid"}
    assert invoice["order_reference"] == "20261223-ABC234"
    assert invoice["client_id"] is None
    assert invoice["buyer"] == ORDER["buyer"]
    assert invoice["total"] == "400.00"
    assert len(invoice["verification_code"]) == 16
    assert client.get("/clients").json() == []


def test_repeating_an_order_changes_nothing(client, store):
    store.put(URL, json=ORDER)
    before = saved(client)
    changed = ORDER | {"line_items": ORDER["line_items"][:1], "total": "280.00", "buyer": None}
    assert store.put(URL, json=changed).status_code == 200
    assert saved(client) == before


def test_the_state_only_moves_forwards(client, store):
    states = []
    for status in ["paid", "collected", "paid", "refunded", "collected", "paid"]:
        store.put(URL, json=ORDER | {"status": status})
        [invoice] = saved(client)
        states.append((invoice["status"], invoice["collected_at"] is not None))
    assert states == [("paid", False), ("paid", True), ("paid", True)] + [("refunded", True)] * 3


def test_an_order_agreed_in_a_chat_has_no_buyer(client, store):
    assert store.put(URL, json=ORDER | {"buyer": None}).status_code == 200
    assert saved(client)[0]["buyer"] is None
    assert "Bill To" not in _extract_pdf_text(store.get(f"{URL}/pdf").content)


def test_the_store_downloads_the_receipt(store):
    store.put(URL, json=ORDER)
    response = store.get(f"{URL}/pdf")
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    text = _extract_pdf_text(response.content)
    for expected in ["Test Business", "Ana Ruiz", "20261223-ABC234", "Vaso turquesa", "$400.00", "Prices include tax."]:
        assert expected in text


@pytest.mark.parametrize(
    "change",
    [
        {"total": "399.99"},
        {"line_items": []},
        {"line_items": [{"description": "x", "quantity": "1", "unit_price": "-1"}]},
        {"line_items": [{"description": "x", "quantity": "1", "unit_price": "1"}] * 101, "total": "101"},
        {"line_items": [{"description": "x" * 201, "quantity": "1", "unit_price": "400"}]},
        {"status": "draft"},
        {"buyer": {"name": "", "email": "ana@example.com"}},
    ],
)
def test_wrong_orders_are_refused(client, store, change):
    assert store.put(URL, json=ORDER | change).status_code == 422
    assert saved(client) == []


@pytest.mark.parametrize("reference", ["x" * 41, "a.b", "a%20b", "%3Cb%3E"])
def test_references_that_are_not_references_are_refused(store, reference):
    assert store.put(f"/orders/{reference}", json=ORDER).status_code == 422


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": ""}, {"X-API-Key": "wrong"}, {"X-API-Key": hash_api_key(KEY)}])
def test_orders_need_the_key(store, headers):
    del store.headers["X-API-Key"]
    assert store.put(URL, json=ORDER, headers=headers).status_code == 401
    assert store.get(f"{URL}/pdf", headers=headers).status_code == 401


def test_a_session_does_not_open_orders_and_the_key_opens_nothing_else(client, store):
    assert client.put(URL, json=ORDER).status_code == 401
    assert store.get("/invoices").status_code == 401
    assert store.get("/clients").status_code == 401


def test_a_store_never_reaches_another_stores_orders(client, store, second_user_client, db_session):
    store.put(URL, json=ORDER)
    give_key(db_session, "second@example.com", "another-key")
    other = {"X-API-Key": "another-key"}
    assert store.get(f"{URL}/pdf", headers=other).status_code == 404
    assert store.put(URL, json=ORDER | {"status": "refunded"}, headers=other).status_code == 200  # its own order
    assert [invoice["status"] for invoice in saved(client)] == ["paid"]
    assert [invoice["status"] for invoice in saved(second_user_client)] == ["refunded"]


def test_an_order_is_not_cancelled_or_changed_by_hand(client, store):
    store.put(URL, json=ORDER)
    id = saved(client)[0]["id"]
    assert client.post(f"/invoices/{id}/cancel").status_code == 400
    assert client.patch(f"/invoices/{id}", json={"notes": "x"}).status_code == 400
    assert client.delete(f"/invoices/{id}").status_code == 400


def test_requests_are_limited_per_store(store):
    statuses = [store.get("/orders/none/pdf").status_code for _ in range(REQUESTS_PER_STORE.amount + 1)]
    assert statuses == [404] * REQUESTS_PER_STORE.amount + [429]


def test_large_bodies_are_refused(store):
    assert store.put(URL, content=b"x" * (MAX_BODY_BYTES + 1)).status_code == 413
    pieces = (piece for piece in [b"{", b"}"])
    assert store.put(URL, content=pieces).status_code == 411
