import pytest

from app.rate_limit import FAILED_LOGINS_PER_ACCOUNT, LOGINS_PER_IP, PDFS_PER_USER, REGISTRATIONS_PER_IP
from tests.test_invoices import draft_invoice_with_item

PASSWORD = "testpassword123"


def log_in(api, email="user@example.com", password=PASSWORD, ip="203.0.113.1"):
    return api.post(
        "/auth/login", data={"username": email, "password": password}, headers={"CF-Connecting-IP": ip}
    )


def test_logins_are_limited_per_address(unauthenticated_client):
    for _ in range(LOGINS_PER_IP.amount):
        assert log_in(unauthenticated_client).status_code == 401
    blocked = log_in(unauthenticated_client)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) == LOGINS_PER_IP.get_expiry()
    assert log_in(unauthenticated_client, ip="203.0.113.2").status_code == 401


def test_failed_logins_are_limited_per_account_across_addresses(unauthenticated_client):
    for i in range(FAILED_LOGINS_PER_ACCOUNT.amount):
        assert log_in(unauthenticated_client, ip=f"203.0.113.{i}").status_code == 401
    assert log_in(unauthenticated_client, email="USER@example.com", ip="198.51.100.1").status_code == 429
    assert log_in(unauthenticated_client, email="other@example.com", ip="198.51.100.2").status_code == 401


def test_successful_logins_do_not_lock_a_shared_account(unauthenticated_client):
    unauthenticated_client.post("/auth/register", json={"email": "user@example.com", "password": PASSWORD})
    for i in range(FAILED_LOGINS_PER_ACCOUNT.amount + 1):
        assert log_in(unauthenticated_client, ip=f"203.0.113.{i}").status_code == 200


def test_registrations_are_limited_per_address(unauthenticated_client):
    statuses = [
        unauthenticated_client.post(
            "/auth/register", json={"email": f"user{i}@example.com", "password": PASSWORD}
        ).status_code
        for i in range(REGISTRATIONS_PER_IP.amount + 1)
    ]
    assert statuses == [201] * REGISTRATIONS_PER_IP.amount + [429]


def test_pdfs_are_limited_per_user(client, monkeypatch):
    monkeypatch.setattr("app.routers.invoices.render_invoice_pdf", lambda invoice, client: b"%PDF-")
    url = f"/invoices/{draft_invoice_with_item(client)['id']}/pdf"
    statuses = [client.get(url).status_code for _ in range(PDFS_PER_USER.amount + 1)]
    assert statuses == [200] * PDFS_PER_USER.amount + [429]


@pytest.mark.parametrize("password", ["short-password", "x" * 73, "é" * 37])
def test_passwords_outside_the_length_limits_are_rejected(unauthenticated_client, password):
    response = unauthenticated_client.post(
        "/auth/register", json={"email": "user@example.com", "password": password}
    )
    assert response.status_code == 422


def test_login_with_an_overlong_password_is_rejected(unauthenticated_client):
    unauthenticated_client.post("/auth/register", json={"email": "user@example.com", "password": PASSWORD})
    assert log_in(unauthenticated_client, password="x" * 100).status_code == 401


def test_email_capitals_do_not_matter(unauthenticated_client):
    first = unauthenticated_client.post("/auth/register", json={"email": "User@Example.com", "password": PASSWORD})
    assert first.json()["email"] == "user@example.com"
    assert log_in(unauthenticated_client, email="USER@example.com").status_code == 200
    again = unauthenticated_client.post("/auth/register", json={"email": "user@EXAMPLE.com", "password": PASSWORD})
    assert again.status_code == 400
