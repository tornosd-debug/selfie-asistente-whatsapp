"""Proveedor estable o de paso

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0060'
down_revision = '0059'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'frecuencia' not in {c['name'] for c in insp.get_columns('proveedores')}:
        op.add_column('proveedores', sa.Column('frecuencia', sa.String(8), nullable=False, server_default='estable'))


def downgrade() -> None:
    op.drop_column('proveedores', 'frecuencia')
