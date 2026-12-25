"""receipts that can be checked, orders from a store, and cancelled invoices

Revision ID: c5d2f7a81b34
Revises: b7c41d9e2a60
Create Date: 2026-12-23 12:00:00

"""
import secrets

from alembic import op
import sqlalchemy as sa


revision = 'c5d2f7a81b34'
down_revision = 'b7c41d9e2a60'
branch_labels = None
depends_on = None

CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def upgrade():
    op.execute("ALTER TYPE invoicestatus ADD VALUE IF NOT EXISTS 'cancelled'")
    op.execute("ALTER TYPE invoicestatus ADD VALUE IF NOT EXISTS 'refunded'")

    op.add_column('users', sa.Column('api_key_hash', sa.String(), nullable=True))
    op.create_unique_constraint('uq_users_api_key_hash', 'users', ['api_key_hash'])

    op.alter_column('invoices', 'client_id', existing_type=sa.String(), nullable=True)
    op.add_column('invoices', sa.Column('order_reference', sa.String(), nullable=True))
    op.add_column('invoices', sa.Column('collected_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('invoices', sa.Column('issued_buyer', sa.JSON(), nullable=True))
    op.add_column('invoices', sa.Column('verification_code', sa.String(), nullable=True))
    op.add_column('invoices', sa.Column('prices_include_tax', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_unique_constraint('uq_invoices_user_order', 'invoices', ['user_id', 'order_reference'])
    op.create_unique_constraint('uq_invoices_verification_code', 'invoices', ['verification_code'])

    # Invoices already issued get what new ones get when they are.
    op.execute("""
        UPDATE invoices
        SET issued_buyer = json_build_object(
            'name', clients.name, 'email', clients.email, 'phone', clients.phone, 'address', clients.address
        )
        FROM clients
        WHERE clients.id = invoices.client_id AND invoices.status IN ('sent', 'paid')
    """)
    db = op.get_bind()
    issued = db.scalars(sa.text("SELECT id FROM invoices WHERE status IN ('sent', 'paid')")).all()
    codes = [{"id": id, "code": "".join(secrets.choice(CODE_LETTERS) for _ in range(16))} for id in issued]
    if codes:
        db.execute(sa.text("UPDATE invoices SET verification_code = :code WHERE id = :id"), codes)


def downgrade():
    # Fails if there are orders from a store: without a client, the old schema cannot hold them.
    op.alter_column('invoices', 'client_id', existing_type=sa.String(), nullable=False)
    op.drop_constraint('uq_invoices_verification_code', 'invoices', type_='unique')
    op.drop_constraint('uq_invoices_user_order', 'invoices', type_='unique')
    op.drop_column('invoices', 'prices_include_tax')
    op.drop_column('invoices', 'verification_code')
    op.drop_column('invoices', 'issued_buyer')
    op.drop_column('invoices', 'collected_at')
    op.drop_column('invoices', 'order_reference')
    op.drop_constraint('uq_users_api_key_hash', 'users', type_='unique')
    op.drop_column('users', 'api_key_hash')
    # The two new statuses stay in the type: PostgreSQL cannot remove them.
