import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.auth import ALGORITHM, SECRET_KEY


def test_register_new_user(unauthenticated_client):
    response = unauthenticated_client.post(
        "/auth/register", json={"email": "new@example.com", "password": "supersecure12345"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new@example.com"
    assert "hashed_password" not in body
    assert "password" not in body


def test_register_duplicate_email_rejected(unauthenticated_client):
    unauthenticated_client.post(
        "/auth/register", json={"email": "dupe@example.com", "password": "supersecure12345"}
    )
    response = unauthenticated_client.post(
        "/auth/register", json={"email": "dupe@example.com", "password": "anotherpassword"}
    )
    assert response.status_code == 400


def test_register_short_password_rejected(unauthenticated_client):
    response = unauthenticated_client.post(
        "/auth/register", json={"email": "shortpw@example.com", "password": "short"}
    )
    assert response.status_code == 422


def test_login_success(unauthenticated_client):
    unauthenticated_client.post(
        "/auth/register", json={"email": "login@example.com", "password": "supersecure12345"}
    )
    response = unauthenticated_client.post(
        "/auth/login", data={"username": "login@example.com", "password": "supersecure12345"}
    )
    assert response.status_code == 200
    assert "access_token" in response.json()
    assert response.json()["token_type"] == "bearer"


def test_login_wrong_password_rejected(unauthenticated_client):
    unauthenticated_client.post(
        "/auth/register", json={"email": "wrongpw@example.com", "password": "supersecure12345"}
    )
    response = unauthenticated_client.post(
        "/auth/login", data={"username": "wrongpw@example.com", "password": "nope"}
    )
    assert response.status_code == 401


def test_login_unknown_user_rejected(unauthenticated_client):
    response = unauthenticated_client.post(
        "/auth/login", data={"username": "ghost@example.com", "password": "whatever123"}
    )
    assert response.status_code == 401


def test_protected_route_requires_token(unauthenticated_client):
    response = unauthenticated_client.get("/clients")
    assert response.status_code == 401


def test_protected_route_rejects_garbage_token(unauthenticated_client):
    unauthenticated_client.headers.update({"Authorization": "Bearer not-a-real-token"})
    response = unauthenticated_client.get("/clients")
    assert response.status_code == 401


def _user_id(client) -> str:
    token = client.headers["Authorization"].removeprefix("Bearer ")
    return jwt.decode(token, options={"verify_signature": False})["sub"]


@pytest.mark.parametrize(
    "claims, key",
    [
        ({}, SECRET_KEY),  # never expires
        ({"exp": datetime.now(timezone.utc) - timedelta(minutes=1)}, SECRET_KEY),  # expired
        ({"exp": datetime.now(timezone.utc) + timedelta(minutes=5)}, "another-key-that-is-32-bytes-long"),
    ],
    ids=["no-exp", "expired", "wrong-key"],
)
def test_tokens_for_a_real_user_are_refused_unless_signed_and_expiring(client, unauthenticated_client, claims, key):
    token = jwt.encode({"sub": _user_id(client), **claims}, key, algorithm=ALGORITHM)
    unauthenticated_client.headers.update({"Authorization": f"Bearer {token}"})
    assert unauthenticated_client.get("/clients").status_code == 401


def test_a_token_without_a_subject_is_refused(unauthenticated_client):
    expires = datetime.now(timezone.utc) + timedelta(minutes=5)
    token = jwt.encode({"exp": expires}, SECRET_KEY, algorithm=ALGORITHM)
    unauthenticated_client.headers.update({"Authorization": f"Bearer {token}"})
    assert unauthenticated_client.get("/clients").status_code == 401


# ---- cross-user data isolation ---------------------------------------------

def test_users_cannot_see_each_others_clients(client, second_user_client):
    client.post("/clients", json={"name": "My Client", "email": "myclient@example.com"})
    response = second_user_client.get("/clients")
    assert response.status_code == 200
    assert response.json() == []


def test_users_cannot_access_each_others_client_by_id(client, second_user_client):
    created = client.post("/clients", json={"name": "My Client", "email": "myclient2@example.com"}).json()
    response = second_user_client.get(f"/clients/{created['id']}")
    assert response.status_code == 404


def test_users_cannot_delete_each_others_clients(client, second_user_client):
    created = client.post("/clients", json={"name": "My Client", "email": "myclient3@example.com"}).json()
    response = second_user_client.delete(f"/clients/{created['id']}")
    assert response.status_code == 404
    # confirm it's still there for the actual owner
    assert client.get(f"/clients/{created['id']}").status_code == 200


def _invoice_payload(client_id):
    now = datetime.now(timezone.utc)
    return {
        "client_id": client_id,
        "issue_date": now.isoformat(),
        "due_date": now.isoformat(),
        "tax_rate": "0",
        "line_items": [],
    }


def test_users_cannot_see_each_others_invoices(client, second_user_client):
    c = client.post("/clients", json={"name": "Owned Client", "email": "ownedclient@example.com"}).json()
    client.post("/invoices", json=_invoice_payload(c["id"]))

    response = second_user_client.get("/invoices")
    assert response.status_code == 200
    assert response.json() == []


def test_users_cannot_access_each_others_invoice_by_id(client, second_user_client):
    c = client.post("/clients", json={"name": "Owned Client", "email": "ownedclient2@example.com"}).json()
    invoice = client.post("/invoices", json=_invoice_payload(c["id"])).json()

    response = second_user_client.get(f"/invoices/{invoice['id']}")
    assert response.status_code == 404


def test_cannot_create_invoice_for_another_users_client(client, second_user_client):
    c = client.post("/clients", json={"name": "Owned Client", "email": "ownedclient3@example.com"}).json()
    response = second_user_client.post("/invoices", json=_invoice_payload(c["id"]))
    assert response.status_code == 404


def test_users_cannot_download_each_others_invoice_pdf(client, second_user_client):
    c = client.post("/clients", json={"name": "Owned Client", "email": "ownedclient4@example.com"}).json()
    invoice = client.post("/invoices", json=_invoice_payload(c["id"])).json()

    response = second_user_client.get(f"/invoices/{invoice['id']}/pdf")
    assert response.status_code == 404


@pytest.mark.parametrize("secret", [None, "", "dev-secret-change-me"])
def test_app_refuses_to_start_without_a_strong_secret(secret):
    env = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
    if secret is not None:
        env["SECRET_KEY"] = secret
    result = subprocess.run([sys.executable, "-c", "import app.main"], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "SECRET_KEY must be set" in result.stderr


def test_another_users_line_item_looks_like_a_missing_one(client, second_user_client):
    c = client.post("/clients", json={"name": "Owned", "email": "owned@example.com"}).json()
    payload = _invoice_payload(c["id"]) | {"line_items": [{"description": "Work", "quantity": "1", "unit_price": "10"}]}
    item_id = client.post("/invoices", json=payload).json()["line_items"][0]["id"]

    theirs = second_user_client.delete(f"/line-items/{item_id}")
    missing = second_user_client.delete("/line-items/missing")
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json()
