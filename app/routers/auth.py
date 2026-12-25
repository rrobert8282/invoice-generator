from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.database import get_db
from app import config, models, schemas
from app.auth import UNKNOWN_USER_HASH, create_access_token, hash_password, verify_password
from app.rate_limit import check_failed_logins, limit_logins, limit_registrations, record_failed_login

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=schemas.UserOut,
    status_code=201,
    dependencies=[Depends(limit_registrations)],
)
def register(payload: schemas.UserCreate, db: Session = Depends(get_db)):
    if not config.PUBLIC_DEMO:
        raise HTTPException(status_code=403, detail="Registration is closed")
    existing = db.query(models.User).filter(models.User.email == payload.email).first()
    if existing is not None:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = models.User(email=payload.email, hashed_password=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=schemas.Token, dependencies=[Depends(limit_logins)])
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    # OAuth2PasswordRequestForm names the field "username" even though we're using
    # email as the login identifier -- this is what makes FastAPI's interactive
    # docs "Authorize" button work out of the box, so it's kept as-is rather than
    # renamed to "email".
    email = form_data.username.strip().lower()
    check_failed_logins(email)
    user = db.query(models.User).filter(models.User.email == email).first()
    password_matches = verify_password(form_data.password, user.hashed_password if user else UNKNOWN_USER_HASH)
    if user is None or not password_matches:
        record_failed_login(email)
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    token = create_access_token(subject=user.id)
    return schemas.Token(access_token=token)
