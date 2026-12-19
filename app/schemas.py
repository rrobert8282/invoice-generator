from datetime import datetime
from decimal import Decimal
from typing import Annotated, List, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

MAX_LINE_ITEMS = 100

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(max_length=2000)]
Phone = Annotated[str, StringConstraints(max_length=40)]
Quantity = Annotated[Decimal, Field(gt=0, le=100_000, max_digits=10, decimal_places=2)]
Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]


def fits_bcrypt(password: str) -> str:
    if len(password.encode()) > 72:
        raise ValueError("Password must be at most 72 bytes")  # bcrypt cannot use more
    return password


class UserCreate(BaseModel):
    email: Annotated[EmailStr, AfterValidator(str.lower)]
    password: Annotated[str, Field(min_length=15), AfterValidator(fits_bcrypt)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ClientCreate(BaseModel):
    name: ShortText
    email: EmailStr
    phone: Optional[Phone] = None
    address: Optional[LongText] = None


class ClientUpdate(BaseModel):
    # A default of None means "not sent"; sending null is rejected, because these are required columns.
    name: ShortText = None
    email: EmailStr = None
    phone: Optional[Phone] = None
    address: Optional[LongText] = None


# Output has no limits, so records saved before the limits existed can still be read.
class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: str
    phone: Optional[str] = None
    address: Optional[str] = None
    created_at: datetime


class LineItemCreate(BaseModel):
    description: ShortText
    quantity: Quantity
    unit_price: Money


class LineItemUpdate(BaseModel):
    description: ShortText = None
    quantity: Quantity = None
    unit_price: Money = None


class LineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal


class InvoiceCreate(BaseModel):
    client_id: str
    issue_date: datetime
    due_date: datetime
    tax_rate: Percent = Decimal("0")
    notes: Optional[LongText] = None
    line_items: List[LineItemCreate] = Field(default_factory=list, max_length=MAX_LINE_ITEMS)


class InvoiceUpdate(BaseModel):
    # Deliberately excludes client_id and status -- client reassignment and status
    # transitions are separate concerns (status transitions land in Phase 3).
    issue_date: datetime = None
    due_date: datetime = None
    tax_rate: Percent = None
    notes: Optional[LongText] = None


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    invoice_number: str
    client_id: str
    status: str
    issue_date: datetime
    due_date: datetime
    sent_at: Optional[datetime] = None
    paid_at: Optional[datetime] = None
    tax_rate: Decimal
    notes: Optional[str] = None
    subtotal: Decimal
    tax_amount: Decimal
    total: Decimal
    created_at: datetime
    updated_at: datetime
    line_items: List[LineItemOut] = []
