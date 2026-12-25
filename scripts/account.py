"""
Makes the accounts of a deployment, where registration is closed, and the keys stores use.

    python scripts/account.py create you@example.com   # asks for the password
    python scripts/account.py key you@example.com      # a new key; the one before stops working

Uses the database in DATABASE_URL, so it can also run from your computer.
"""
import argparse
import secrets
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import ValidationError

from app import models, schemas
from app.auth import hash_api_key, hash_password
from app.database import SessionLocal


def create(db, email: str):
    try:
        account = schemas.UserCreate(email=email, password=getpass("Password (at least 15 characters): "))
    except ValidationError as error:
        sys.exit("\n".join(problem["msg"] for problem in error.errors()))
    if db.query(models.User).filter(models.User.email == account.email).first():
        sys.exit(f"{account.email} already has an account")
    db.add(models.User(email=account.email, hashed_password=hash_password(account.password)))
    db.commit()
    print(f"Created {account.email}")


def new_key(db, email: str):
    user = db.query(models.User).filter(models.User.email == email.lower()).first()
    if user is None:
        sys.exit(f"{email} has no account")
    key = secrets.token_urlsafe(32)
    user.api_key_hash = hash_api_key(key)
    db.commit()
    print(f"INVOICES_API_KEY={key}\nPut it in the store's settings now: it cannot be shown again.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["create", "key"])
    parser.add_argument("email")
    args = parser.parse_args()
    with SessionLocal() as db:
        {"create": create, "key": new_key}[args.action](db, args.email)


if __name__ == "__main__":
    main()
