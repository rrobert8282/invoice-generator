import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, String, Numeric, ForeignKey, DateTime, Enum, Index, Integer, Text, UniqueConstraint, false
from sqlalchemy.orm import relationship

from app.database import Base


def gen_uuid():
    return str(uuid.uuid4())


class InvoiceStatus(str, enum.Enum):
    draft = "draft"
    sent = "sent"
    paid = "paid"
    cancelled = "cancelled"  # after being sent, and before being paid
    refunded = "refunded"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("api_key_hash", name="uq_users_api_key_hash"),)

    id = Column(String, primary_key=True, default=gen_uuid)
    email = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    # What a store signs its requests with; only the hash is kept. See scripts/account.py.
    api_key_hash = Column(String, nullable=True)
    # The last invoice number given out and its year; see next_invoice_number().
    invoice_year = Column(Integer, nullable=False, default=0, server_default="0")
    last_invoice_number = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    clients = relationship("Client", back_populates="owner", cascade="all, delete-orphan")


class Client(Base):
    __tablename__ = "clients"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    phone = Column(String, nullable=True)
    address = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    owner = relationship("User", back_populates="clients")
    invoices = relationship("Invoice", back_populates="client", cascade="all, delete-orphan")


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("user_id", "invoice_number", name="uq_invoices_user_number"),
        UniqueConstraint("user_id", "order_reference", name="uq_invoices_user_order"),
        UniqueConstraint("verification_code", name="uq_invoices_verification_code"),
        Index("ix_invoices_user_created", "user_id", "created_at"),
    )

    id = Column(String, primary_key=True, default=gen_uuid)
    # Denormalized from client.user_id -- kept directly on Invoice so listing/filtering
    # a user's invoices doesn't require a join through Client on every request.
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    invoice_number = Column(String, nullable=False)
    # None for a store's orders: its shoppers are not kept as clients.
    client_id = Column(String, ForeignKey("clients.id"), nullable=True, index=True)
    order_reference = Column(String, nullable=True)  # the store's own number for the sale
    status = Column(Enum(InvoiceStatus), default=InvoiceStatus.draft, nullable=False)

    issue_date = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    due_date = Column(DateTime(timezone=True), nullable=False)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    collected_at = Column(DateTime(timezone=True), nullable=True)  # an order picked up at the store

    # Both set when it is issued; see issue().
    issued_buyer = Column(JSON(none_as_null=True), nullable=True)
    verification_code = Column(String, nullable=True)

    tax_rate = Column(Numeric(5, 2), default=0)
    prices_include_tax = Column(Boolean, nullable=False, default=False, server_default=false())
    notes = Column(Text, nullable=True)

    # Stored (not derived) totals -- frozen once the invoice leaves draft status.
    subtotal = Column(Numeric(10, 2), default=0)
    tax_amount = Column(Numeric(10, 2), default=0)
    total = Column(Numeric(10, 2), default=0)

    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    client = relationship("Client", back_populates="invoices")
    line_items = relationship("LineItem", back_populates="invoice", cascade="all, delete-orphan")

    @property
    def buyer(self) -> dict | None:
        """Who it is for: as the client is now while it is a draft, as they were once it is issued."""
        if self.verification_code or not self.client:
            return self.issued_buyer
        return {field: getattr(self.client, field) for field in ("name", "email", "phone", "address")}


class LineItem(Base):
    __tablename__ = "line_items"

    id = Column(String, primary_key=True, default=gen_uuid)
    invoice_id = Column(String, ForeignKey("invoices.id"), nullable=False, index=True)
    description = Column(String, nullable=False)
    quantity = Column(Numeric(10, 2), nullable=False)
    unit_price = Column(Numeric(10, 2), nullable=False)
    line_total = Column(Numeric(10, 2), nullable=False)

    invoice = relationship("Invoice", back_populates="line_items")
