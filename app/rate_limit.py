"""In-memory request limits. Counts are per process, which fits the single instance this runs on;
give `limits` a Redis storage before running more than one."""
from fastapi import Depends, HTTPException, Request
from limits import RateLimitItem, parse
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter

from app import models
from app.auth import get_current_user

limiter = MovingWindowRateLimiter(MemoryStorage())

REGISTRATIONS_PER_IP = parse("5/hour")
LOGINS_PER_IP = parse("10/minute")
FAILED_LOGINS_PER_ACCOUNT = parse("20/15 minutes")
PDFS_PER_USER = parse("30/minute")


def too_many_requests(limit: RateLimitItem) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many requests, try again later",
        headers={"Retry-After": str(limit.get_expiry())},
    )


def client_ip(request: Request) -> str:
    # Cloudflare, in front of Render, sets this header and rejects requests that bring their own.
    return request.headers.get("cf-connecting-ip") or request.client.host


def limit_registrations(request: Request) -> None:
    if not limiter.hit(REGISTRATIONS_PER_IP, "register", client_ip(request)):
        raise too_many_requests(REGISTRATIONS_PER_IP)


def limit_logins(request: Request) -> None:
    if not limiter.hit(LOGINS_PER_IP, "login", client_ip(request)):
        raise too_many_requests(LOGINS_PER_IP)


def limit_pdfs(current_user: models.User = Depends(get_current_user)) -> None:
    if not limiter.hit(PDFS_PER_USER, "pdf", current_user.id):
        raise too_many_requests(PDFS_PER_USER)


def check_failed_logins(email: str) -> None:
    if not limiter.test(FAILED_LOGINS_PER_ACCOUNT, "failed-login", email):
        raise too_many_requests(FAILED_LOGINS_PER_ACCOUNT)


def record_failed_login(email: str) -> None:
    limiter.hit(FAILED_LOGINS_PER_ACCOUNT, "failed-login", email)
