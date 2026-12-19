from datetime import datetime, timedelta, timezone

import pytest


def make_client(client, name="Test Client", email="client@example.com"):
    return client.post("/clients", json={"name": name, "email": email}).json()


def invoice_payload(client_id, tax_rate="0", line_items=None, due_date=None):
    now = datetime.now(timezone.utc)
    return {
        "client_id": client_id,
        "issue_date": now.isoformat(),
        "due_date": (due_date or (now + timedelta(days=14))).isoformat(),
        "tax_rate": tax_rate,
        "line_items": line_items or [],
    }


def test_name_200_returns_201(client):
    response = client.post("/clients", json={"name": "A" * 200, "email": "a@example.com"})
    assert response.status_code == 201


def test_name_201_returns_422(client):
    response = client.post("/clients", json={"name": "A" * 201, "email": "a@example.com"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "quantity, unit_price, expected_status",
    [
        ("-1", "10.00", 422),
        ("0", "10.00", 422),
        ("1", "-0.01", 422),
    ],
)
def test_invalid_line_item_values(client, quantity, unit_price, expected_status):
    c = make_client(client)
    response = client.post(
        "/invoices",
        json=invoice_payload(
            c["id"],
            line_items=[{"description": "Work", "quantity": quantity, "unit_price": unit_price}],
        ),
    )
    assert response.status_code == expected_status


def test_tax_rate_100_returns_201(client):
    c = make_client(client)
    response = client.post("/invoices", json=invoice_payload(c["id"], tax_rate="100"))
    assert response.status_code == 201


def test_tax_rate_100_01_returns_422(client):
    c = make_client(client)
    response = client.post("/invoices", json=invoice_payload(c["id"], tax_rate="100.01"))
    assert response.status_code == 422


def test_tax_rate_minus_1_returns_422(client):
    c = make_client(client)
    response = client.post("/invoices", json=invoice_payload(c["id"], tax_rate="-1"))
    assert response.status_code == 422


def test_100_line_items_returns_201(client):
    c = make_client(client)
    line_items = [{"description": f"Item {i}", "quantity": "1", "unit_price": "10.00"} for i in range(100)]
    response = client.post("/invoices", json=invoice_payload(c["id"], line_items=line_items))
    assert response.status_code == 201


def test_101_line_items_returns_422(client):
    c = make_client(client)
    line_items = [{"description": f"Item {i}", "quantity": "1", "unit_price": "10.00"} for i in range(101)]
    response = client.post("/invoices", json=invoice_payload(c["id"], line_items=line_items))
    assert response.status_code == 422


def test_add_line_item_to_100_item_invoice_returns_422(client):
    c = make_client(client)
    line_items = [{"description": f"Item {i}", "quantity": "1", "unit_price": "10.00"} for i in range(100)]
    invoice = client.post("/invoices", json=invoice_payload(c["id"], line_items=line_items)).json()
    response = client.post(
        f"/invoices/{invoice['id']}/line-items",
        json={"description": "Extra", "quantity": "1", "unit_price": "10.00"},
    )
    assert response.status_code == 422


def test_large_total_returns_422(client):
    c = make_client(client)
    response = client.post(
        "/invoices",
        json=invoice_payload(
            c["id"],
            line_items=[{"description": "Expensive", "quantity": "100000", "unit_price": "99999999.99"}],
        ),
    )
    assert response.status_code == 422


def test_patch_client_name_none_returns_422(client):
    c = make_client(client)
    response = client.patch(f"/clients/{c['id']}", json={"name": None})
    assert response.status_code == 422


def test_invoice_pagination(client):
    c = make_client(client)
    ids = []
    for _ in range(3):
        invoice = client.post("/invoices", json=invoice_payload(c["id"])).json()
        ids.append(invoice["id"])

    page1 = client.get("/invoices?limit=2").json()
    page2 = client.get("/invoices?limit=2&offset=2").json()

    assert len(page1) == 2
    assert len(page2) == 1
    assert set(inv["id"] for inv in page1 + page2) == set(ids)


def test_invoice_limit_0_returns_422(client):
    response = client.get("/invoices?limit=0")
    assert response.status_code == 422


def test_invoice_limit_101_returns_422(client):
    response = client.get("/invoices?limit=101")
    assert response.status_code == 422


def test_client_pagination(client):
    c1 = make_client(client, name="Client One", email="one@example.com")
    c2 = make_client(client, name="Client Two", email="two@example.com")

    page1 = client.get("/clients?limit=1").json()
    page2 = client.get("/clients?limit=1&offset=1").json()

    assert len(page1) == 1
    assert len(page2) == 1
    assert page1[0]["id"] != page2[0]["id"]
