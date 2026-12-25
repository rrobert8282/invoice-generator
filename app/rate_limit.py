"""Request limits. Counted in memory unless RATE_LIMIT_STORAGE names a Redis, which a host that
runs several copies of the app needs: each copy would count on its own."""
from fastapi import Depends, HTTPException, Request
from limits import RateLimitItem, parse
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter

from app import config, models
from app.auth import get_current_user, get_store_account

limiter = MovingWindowRateLimiter(storage_from_string(config.RATE_LIMIT_STORAGE))

REGISTRATIONS_PER_IP = parse("5/hour")
LOGINS_PER_IP = parse("10/minute")
FAILED_LOGINS_PER_ACCOUNT = parse("20/15 minutes")
PDFS_PER_USER = parse("30/minute")
REQUESTS_PER_STORE = parse("300/minute")
CHECKS_PER_IP = parse("30/minute")


def too_many_requests(limit: RateLimitItem) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many requests, try again later",
        headers={"Retry-After": str(limit.get_expiry())},
    )


def client_ip(request: Request) -> str:
    # In a list, the last address is the one the host added.
    given = request.headers.get(config.CLIENT_IP_HEADER, "") if config.CLIENT_IP_HEADER else ""
    return given.split(",")[-1].strip() or request.client.host


def limit_registrations(request: Request) -> None:
    if not limiter.hit(REGISTRATIONS_PER_IP, "register", client_ip(request)):
        raise too_many_requests(REGISTRATIONS_PER_IP)


def limit_logins(request: Request) -> None:
    if not limiter.hit(LOGINS_PER_IP, "login", client_ip(request)):
        raise too_many_requests(LOGINS_PER_IP)


def limit_pdfs(current_user: models.User = Depends(get_current_user)) -> None:
    if not limiter.hit(PDFS_PER_USER, "pdf", current_user.id):
        raise too_many_requests(PDFS_PER_USER)


def limit_store(account: models.User = Depends(get_store_account)) -> None:
    if not limiter.hit(REQUESTS_PER_STORE, "store", account.id):
        raise too_many_requests(REQUESTS_PER_STORE)


def limit_checks(request: Request) -> None:
    if not limiter.hit(CHECKS_PER_IP, "check", client_ip(request)):
        raise too_many_requests(CHECKS_PER_IP)


def check_failed_logins(email: str) -> None:
    if not limiter.test(FAILED_LOGINS_PER_ACCOUNT, "failed-login", email):
        raise too_many_requests(FAILED_LOGINS_PER_ACCOUNT)


def record_failed_login(email: str) -> None:
    limiter.hit(FAILED_LOGINS_PER_ACCOUNT, "failed-login", email)
