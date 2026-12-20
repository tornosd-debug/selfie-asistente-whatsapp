"""CIF del proveedor en facturas y proveedores (hoja de la gestoría)

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0057'
down_revision = '0056'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for tabla in ('facturas_proveedor', 'proveedores'):
        if 'cif' not in {c['name'] for c in insp.get_columns(tabla)}:
            op.add_column(tabla, sa.Column('cif', sa.String(20), nullable=False, server_default=''))


def downgrade() -> None:
    op.drop_column('proveedores', 'cif')
    op.drop_column('facturas_proveedor', 'cif')
