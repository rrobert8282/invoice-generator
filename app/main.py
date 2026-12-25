from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import config
from app.routers import auth, clients, invoices, orders, verify

MAX_BODY_BYTES = 256_000  # an invoice with every line full fits

# The schema is managed by Alembic migrations, never by create_all(): that is what makes
# changing it safe against a real database with real data.
app = FastAPI(
    title="Invoice Generator API",
    docs_url="/docs" if config.PUBLIC_DEMO else None,
    redoc_url=None,
    openapi_url="/openapi.json" if config.PUBLIC_DEMO else None,
)


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    """Refuse large bodies before reading them. One sent in pieces could be any size."""
    if "transfer-encoding" in request.headers:
        return JSONResponse({"detail": "Content-Length required"}, status_code=411)
    if int(request.headers.get("content-length", 0)) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "Request body too large"}, status_code=413)
    return await call_next(request)


# Added last so it runs first, and the refusals above carry these headers too.
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"  # the address of a receipt holds its code
    response.headers["Strict-Transport-Security"] = "max-age=63072000"
    return response


app.include_router(auth.router)
app.include_router(clients.router)
app.include_router(invoices.router)
app.include_router(orders.router)
app.include_router(verify.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
