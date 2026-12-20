"""Alias bancarios de los proveedores y pago de facturas desde un sobre de la caja 2

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0058'
down_revision = '0057'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'alias' not in {c['name'] for c in insp.get_columns('proveedores')}:
        op.add_column('proveedores', sa.Column('alias', sa.JSON(), nullable=False, server_default='[]'))
    if 'pago_reserva_id' not in {c['name'] for c in insp.get_columns('facturas_proveedor')}:
        op.add_column('facturas_proveedor', sa.Column('pago_reserva_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('facturas_proveedor', 'pago_reserva_id')
    op.drop_column('proveedores', 'alias')
