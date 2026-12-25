"""What changes for an invoice once it is issued, and prices that already include the tax."""
import pytest

from tests.test_invoices import _extract_pdf_text, draft_invoice_with_item, invoice_payload, make_client


def create(client, price, **changes):
    lines = [{"description": "Work", "quantity": "1", "unit_price": price}]
    payload = invoice_payload(make_client(client)["id"], tax_rate="16", line_items=lines) | changes
    return client.post("/invoices", json=payload).json()


def act(client, invoice, action):
    return client.post(f"/invoices/{invoice['id']}/{action}")


def issued(client):
    return act(client, draft_invoice_with_item(client), "send").json()


def pdf_text(client, invoice):
    return _extract_pdf_text(client.get(f"/invoices/{invoice['id']}/pdf").content)


@pytest.mark.parametrize(
    "price, subtotal, tax", [("116.00", "100.00", "16.00"), ("99.99", "86.20", "13.79"), ("0.01", "0.01", "0.00")]
)
def test_tax_can_be_inside_the_price(client, price, subtotal, tax):
    invoice = create(client, price, prices_include_tax=True)
    assert (invoice["subtotal"], invoice["tax_amount"], invoice["total"]) == (subtotal, tax, price)


def test_tax_goes_on_top_unless_said_otherwise(client):
    invoice = create(client, "116.00")
    assert (invoice["prices_include_tax"], invoice["total"]) == (False, "134.56")
    url = f"/invoices/{invoice['id']}"
    assert client.patch(url, json={"prices_include_tax": None}).status_code == 422
    assert client.patch(url, json={"prices_include_tax": True}).json()["total"] == "116.00"


def test_an_issued_invoice_keeps_its_buyer(client):
    invoice = draft_invoice_with_item(client)
    rename = lambda name: client.patch(f"/clients/{invoice['client_id']}", json={"name": name})  # noqa: E731
    buyer = lambda: client.get(f"/invoices/{invoice['id']}").json()["buyer"]["name"]  # noqa: E731
    rename("New Name")
    assert buyer() == "New Name"
    act(client, invoice, "send")
    rename("Later Name")
    assert buyer() == "New Name"
    text = pdf_text(client, invoice)
    assert "New Name" in text and "Later Name" not in text


def test_issuing_gives_a_code_that_never_changes(client):
    first, second = issued(client), issued(client)
    assert len(first["verification_code"]) == 16
    assert first["verification_code"] != second["verification_code"]
    assert act(client, first, "mark-paid").json()["verification_code"] == first["verification_code"]


def test_the_pdf_says_how_to_check_it_once_issued(client):
    draft = draft_invoice_with_item(client)
    assert "receipts.example.com" not in pdf_text(client, draft)
    invoice = act(client, draft, "send").json()
    code = invoice["verification_code"]
    text = pdf_text(client, invoice)
    assert f"{code[:4]}-{code[4:8]}-{code[8:12]}-{code[12:]}" in text
    assert "receipts.example.com/v" in text


def test_cancelling_depends_on_whether_it_was_paid(client):
    unpaid, paid = issued(client), issued(client)
    act(client, paid, "mark-paid")
    assert act(client, unpaid, "cancel").json()["status"] == "cancelled"
    assert act(client, paid, "cancel").json()["status"] == "refunded"
    for invoice, action in [(unpaid, "cancel"), (paid, "cancel"), (unpaid, "mark-paid"), (unpaid, "send")]:
        assert act(client, invoice, action).status_code == 400
    assert act(client, draft_invoice_with_item(client), "cancel").status_code == 400

    listed = lambda status: [i["id"] for i in client.get("/invoices", params={"status": status}).json()]  # noqa: E731
    assert listed("cancelled") == [unpaid["id"]]
    assert listed("refunded") == [paid["id"]]


def test_another_user_cannot_cancel_it(client, second_user_client):
    invoice = issued(client)
    assert act(second_user_client, invoice, "cancel").status_code == 404
    assert client.get(f"/invoices/{invoice['id']}").json()["status"] == "sent"


def test_deleting_a_client_never_deletes_what_was_issued(client):
    invoice, draft = issued(client), draft_invoice_with_item(client)
    assert client.delete(f"/clients/{invoice['client_id']}").status_code == 409
    assert client.get(f"/invoices/{invoice['id']}").status_code == 200
    assert client.delete(f"/clients/{draft['client_id']}").status_code == 204
