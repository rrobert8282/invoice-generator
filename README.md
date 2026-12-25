# Invoice Generator

A backend API for freelancers and small businesses to manage clients and generate
professional PDF invoices. Built with FastAPI, SQLAlchemy, PostgreSQL, and WeasyPrint.

![Sample invoice PDF](docs/sample-invoice.png)

## Live demo

**https://invoice-generator-6bl0.onrender.com** — deployed for evaluation
purposes (free tier, not for production use; see "Running locally" below to
self-host). Try it via the interactive docs at
[`/docs`](https://invoice-generator-6bl0.onrender.com/docs):

1. Register a user via `POST /auth/register`, or use the seeded demo account:
   `demo@example.com` / `demopassword123`
2. Click **Authorize** at the top of the docs page and log in
3. Try any endpoint directly in the browser, including downloading a real
   generated PDF from `GET /invoices/{id}/pdf`

Note: the free tier spins down after inactivity, so the first request after a
while may take 30-60 seconds to respond while it wakes back up.

## Features

- Client management (CRUD)
- Invoice management with nested line items, computed subtotal/tax/total
- Status lifecycle: `draft → sent → paid`, with a computed `overdue` view
  (a sent invoice past its due date — not a separate stored state)
- Draft-lock enforcement: once an invoice is sent, it's treated as a frozen
  document — line items and invoice fields can no longer be edited
- Professional PDF generation (`GET /invoices/{id}/pdf`) via WeasyPrint
- Filtering invoices by client and status
- Receipts for a store's online orders, sent by the store itself with an API key
- A QR and a code on everything issued, and a public page that says whether it is real
- Prices that already include the tax, or tax on top
- English or Spanish PDFs
- Dockerized end-to-end — same image runs locally and in production

## Tech stack

- **API**: FastAPI + SQLAlchemy
- **DB**: PostgreSQL (Neon in production, containerized Postgres for local dev)
- **PDF**: WeasyPrint (HTML/CSS → PDF) + Jinja2 templates
- **QR codes**: segno
- **Migrations**: Alembic
- **Tests**: pytest, covering CRUD, totals math, status transitions,
  draft-lock enforcement, filtering, auth/multi-tenant isolation, and PDF
  generation (including extracting real text from generated PDFs to verify
  content, not just checking the file is well-formed)

## Settings

Each business has its own deployment. The app does not start without the required ones.

| Variable | | What it is |
|---|---|---|
| `DATABASE_URL` | required | Postgres |
| `SECRET_KEY` | required | Signs the sign-in tokens: `openssl rand -hex 32` |
| `BUSINESS_NAME` | required | The name at the top of every PDF |
| `PUBLIC_URL` | required | This API's own address. It is printed in every QR, so use a domain you will keep |
| `BUSINESS_DETAILS` | | One line under the name: address, phone… |
| `STORE_URL` | | The store whose orders come here. Adds a link to the order, for its staff, on the page a QR opens |
| `LANGUAGE` | `en` | `en` or `es` |
| `CLIENT_IP_HEADER` | | The header where the host writes the visitor's address: `x-forwarded-for` on Vercel, `CF-Connecting-IP` on Render. Only one the host overwrites, or visitors can dodge the limits |
| `RATE_LIMIT_STORAGE` | `memory://` | A `rediss://` address when more than one copy runs |
| `PUBLIC_DEMO` | | `true` lets anyone register and read `/docs` |
| `MIGRATE_ON_START` | `true` | `false` when migrations run separately (Docker image only) |

## Running locally

### With Docker

```bash
docker compose up --build
```

This starts the API on `http://localhost:8000` and a Postgres container. First
build takes a few minutes (installing WeasyPrint's system dependencies).
Database schema is managed by Alembic migrations, which run automatically
before the server starts (see `Dockerfile`'s `CMD` / `docker-compose.yml`'s
`command`). To generate a new migration after changing a model:
```bash
docker compose exec api alembic revision --autogenerate -m "describe the change"
docker compose exec api alembic upgrade head
```

Run the test suite:
```bash
docker compose exec api sh -c "pip install -r requirements-dev.txt && python -m pytest tests/ -v"
```

Seed demo data (a demo user, 3 clients, and 4 invoices covering every status):
```bash
docker compose exec api python scripts/seed.py
```

### Without Docker

Docker only brings Postgres and the libraries that WeasyPrint draws with. With those installed it is not needed
(Ubuntu or WSL; the tests use SQLite, so they do not need Postgres):

```bash
sudo apt install libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 fonts-liberation
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests/

export DATABASE_URL=postgresql://user:password@localhost:5432/invoice_db SECRET_KEY=$(openssl rand -hex 32)
export BUSINESS_NAME="Example Business" PUBLIC_URL=http://localhost:8000 PUBLIC_DEMO=true
alembic upgrade head
uvicorn app.main:app --reload
```

## Deploying on Vercel

Vercel runs the `Dockerfile` (container support is in beta). It stops after a few idle minutes and starts again with the
next request.

1. Import the repository and choose the **Container** preset: with `requirements.txt` there, Vercel would otherwise take
   it for a plain FastAPI app, without the libraries the PDFs need.
2. Set the variables above, and `PORT=8000`, `MIGRATE_ON_START=false`, `CLIENT_IP_HEADER=x-forwarded-for`. Several copies
   may run at once, so `RATE_LIMIT_STORAGE` needs a Redis (Upstash, for example).
3. Before each deploy that brings a migration, run `alembic upgrade head` from your computer with the production
   `DATABASE_URL`.
4. Make the account, as below.

## Accounts and keys

Registration is closed unless `PUBLIC_DEMO=true`. With the deployment's `DATABASE_URL` and other settings:

```bash
python scripts/account.py create you@example.com   # asks for the password
python scripts/account.py key you@example.com      # a key for the store, shown once; the one before stops working
```

The password is for people and for the console; the key only opens `/orders`.

## Receipts for a store

A store calls with its key in `X-API-Key`:

```bash
curl -X PUT http://localhost:8000/orders/20260102-ABC234 \
  -H "X-API-Key: <key>" -H "Content-Type: application/json" \
  -d '{
    "status": "paid",
    "issue_date": "2026-01-02T00:00:00Z",
    "buyer": {"name": "Ana Ruiz", "email": "ana@example.com", "phone": null, "address": null},
    "line_items": [{"description": "Vase", "quantity": 2, "unit_price": "140.00"}],
    "total": "280.00"
  }'
```

- Prices include tax. If the lines do not add up to `total`, it answers 422 and makes nothing.
- It is safe to repeat: an order has one receipt. Later calls only move it forward, to `collected` or `refunded`; what
  was bought and by whom stays as it was first sent.
- `GET /orders/{reference}/pdf` answers with the PDF.
- Only the store can change these: `/invoices/{id}/cancel` refuses them.

### Checking that one is real

Everything issued has a random code. Its QR opens `/v/{code}`, and `/v` has a box to type it. The page shows the number,
order, date, total and whether it is valid, collected, cancelled or refunded: never who bought or what. A copied receipt
has the same code, so compare the page with the paper, and mark the order collected in the store when handing it over.

## Authentication

Every endpoint except `/health`, `/auth/*`, `/v` and `/orders` requires a
JWT bearer token. Multi-tenant: each user only sees and can act on their own
clients and invoices — accessing another user's data returns 404, not 403 (so
the API never confirms whether a given ID exists at all for a user it doesn't
belong to).

```bash
# Register
curl -X POST http://localhost:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "a-real-password"}'

# Log in (form-encoded, not JSON -- this is what makes the FastAPI docs'
# "Authorize" button work out of the box)
curl -X POST http://localhost:8000/auth/login \
  -d "username=you@example.com&password=a-real-password"

# Use the returned access_token on every other request
curl http://localhost:8000/clients \
  -H "Authorization: Bearer <token>"
```

Passwords need 15 to 72 characters. Logins, registrations and PDFs are rate limited
(`app/rate_limit.py`); past the limit the API answers 429 with a `Retry-After` header.

## API overview

| Method | Endpoint | Description |
|---|---|---|
| POST | `/auth/register` | Create a user account (only with `PUBLIC_DEMO=true`) |
| POST | `/auth/login` | Log in, returns a JWT access token |
| POST | `/clients` | Create a client |
| GET | `/clients?limit=&offset=` | List clients, newest first (50 by default, 100 at most) |
| GET | `/clients/{id}` | Get a client |
| PATCH | `/clients/{id}` | Update a client |
| DELETE | `/clients/{id}` | Delete a client, unless it has issued invoices |
| POST | `/invoices` | Create an invoice (with nested line items) |
| GET | `/invoices?client_id=&status=&limit=&offset=` | List/filter invoices, newest first (50 by default, 100 at most) |
| GET | `/invoices/{id}` | Get an invoice |
| PATCH | `/invoices/{id}` | Update an invoice (draft only) |
| DELETE | `/invoices/{id}` | Delete an invoice (draft only) |
| POST | `/invoices/{id}/send` | draft → sent |
| POST | `/invoices/{id}/mark-paid` | sent → paid |
| POST | `/invoices/{id}/cancel` | sent → cancelled, paid → refunded |
| POST | `/invoices/{id}/line-items` | Add a line item (draft only) |
| PATCH | `/line-items/{id}` | Update a line item (draft only) |
| DELETE | `/line-items/{id}` | Delete a line item (draft only) |
| GET | `/invoices/{id}/pdf` | Download the invoice as a PDF |
| PUT | `/orders/{reference}` | A store's order: make its receipt, or update its state (API key) |
| GET | `/orders/{reference}/pdf` | Download an order's receipt (API key) |
| GET | `/v`, `/v/{code}` | Public page: is this receipt real? |

## Known gaps

- **No email delivery.** PDFs are generated on demand. A store attaches its receipts to its own emails.
- **Not a tax document.** In Mexico a receipt from here is a proof of purchase, not a CFDI.
- **Invoice numbers can have gaps.** Each user has their own sequence, restarted
  every year; a deleted draft's number is not used again.
- **No password reset flow.** Registration and login only, for now.

## Future work

- Stripe payment links on invoices, so clients can pay directly from the PDF
  or a hosted invoice page
- Email delivery of invoices (SendGrid/SES)
- Recurring/subscription invoices
- Multi-currency support
- Partial payments / payment history per invoice
- Cron-based auto-flip to `overdue` (currently computed at read time instead)
- A logo and colors per business
