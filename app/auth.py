import hashlib
import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app import models

# No fallback: with a known or guessable key, anyone could forge a login for any user.
SECRET_KEY = os.getenv("SECRET_KEY", "")
if len(SECRET_KEY.encode()) < 32:
    raise RuntimeError("SECRET_KEY must be set to at least 32 bytes (generate one: openssl rand -hex 32)")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    password = plain_password.encode()
    # bcrypt raises on longer input, and no account can have such a password.
    return len(password) <= 72 and bcrypt.checkpw(password, hashed_password.encode())


# Checked when the email is unknown, so a login takes as long as one for a real account.
UNKNOWN_USER_HASH = hash_password("no account uses this password")


def create_access_token(subject: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": subject, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> models.User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        raise credentials_exception

    user = db.query(models.User).filter(models.User.id == payload["sub"]).first()
    if user is None:
        raise credentials_exception
    return user


def hash_api_key(key: str) -> str:
    # Unlike a password, a key is long and random, so a fast hash is enough.
    return hashlib.sha256(key.encode()).hexdigest()


def get_store_account(key: str | None = Depends(api_key_header), db: Session = Depends(get_db)) -> models.User:
    """The account a store's key belongs to. The key only opens /orders, never the rest."""
    user = db.query(models.User).filter(models.User.api_key_hash == hash_api_key(key)).first() if key else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing API key")
    return user
