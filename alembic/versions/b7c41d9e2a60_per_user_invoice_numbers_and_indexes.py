"""per-user invoice numbers, foreign key indexes and lowercase emails

Revision ID: b7c41d9e2a60
Revises: e89188894eec
Create Date: 2026-12-18 20:40:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b7c41d9e2a60'
down_revision = 'e89188894eec'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('invoice_year', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('users', sa.Column('last_invoice_number', sa.Integer(), nullable=False, server_default='0'))
    # Continue each user's numbering after the highest number they already have (INV-<year>-<number>).
    op.execute("""
        UPDATE users
        SET invoice_year = latest.year, last_invoice_number = latest.number
        FROM (
            SELECT DISTINCT ON (user_id)
                user_id,
                split_part(invoice_number, '-', 2)::int AS year,
                split_part(invoice_number, '-', 3)::int AS number
            FROM invoices
            ORDER BY user_id, year DESC, number DESC
        ) AS latest
        WHERE latest.user_id = users.id
    """)
    op.drop_constraint('invoices_invoice_number_key', 'invoices', type_='unique')
    op.create_unique_constraint('uq_invoices_user_number', 'invoices', ['user_id', 'invoice_number'])

    op.create_index('ix_clients_user_id', 'clients', ['user_id'])
    op.create_index('ix_invoices_user_created', 'invoices', ['user_id', 'created_at'])
    op.create_index('ix_invoices_client_id', 'invoices', ['client_id'])
    op.create_index('ix_line_items_invoice_id', 'line_items', ['invoice_id'])

    # Fails, changing nothing, if two accounts differ only in capitals: those need merging by hand.
    op.execute("UPDATE users SET email = lower(email) WHERE email <> lower(email)")


def downgrade():
    op.drop_index('ix_line_items_invoice_id', table_name='line_items')
    op.drop_index('ix_invoices_client_id', table_name='invoices')
    op.drop_index('ix_invoices_user_created', table_name='invoices')
    op.drop_index('ix_clients_user_id', table_name='clients')
    # Fails if two users already share a number, which the old global rule cannot represent.
    op.drop_constraint('uq_invoices_user_number', 'invoices', type_='unique')
    op.create_unique_constraint('invoices_invoice_number_key', 'invoices', ['invoice_number'])
    op.drop_column('users', 'last_invoice_number')
    op.drop_column('users', 'invoice_year')
