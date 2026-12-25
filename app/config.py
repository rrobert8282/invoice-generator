"""Settings from the environment. The app refuses to start without the required ones:
a receipt with the wrong name or a code that leads nowhere cannot be fixed once it is sent."""
import os

from app.texts import TEXTS


def _required(name: str, purpose: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be set: {purpose}")
    return value


def _web_address(name: str, value: str) -> str:
    if value and not value.startswith(("https://", "http://")):
        raise RuntimeError(f"{name} must start with https://")
    return value.rstrip("/")


BUSINESS_NAME = _required("BUSINESS_NAME", "the name at the top of every receipt")
BUSINESS_DETAILS = os.getenv("BUSINESS_DETAILS", "").strip()  # one line under it: address, phone...

# Printed in every QR code, so it has to keep working for as long as the receipts do.
PUBLIC_URL = _web_address("PUBLIC_URL", _required("PUBLIC_URL", "the address the QR codes lead to"))
STORE_URL = _web_address("STORE_URL", os.getenv("STORE_URL", "").strip())  # the store whose orders come here

LANGUAGE = os.getenv("LANGUAGE", "en")
if LANGUAGE not in TEXTS:
    raise RuntimeError(f"LANGUAGE must be one of {', '.join(sorted(TEXTS))}")

# The header where the host writes the visitor's address. Only name one that the host overwrites:
# visitors can write any other themselves and dodge the limits.
CLIENT_IP_HEADER = os.getenv("CLIENT_IP_HEADER", "").strip()
RATE_LIMIT_STORAGE = os.getenv("RATE_LIMIT_STORAGE", "memory://")

# Lets anyone register and read /docs. Without it, accounts are made with scripts/account.py.
PUBLIC_DEMO = os.getenv("PUBLIC_DEMO") == "true"
