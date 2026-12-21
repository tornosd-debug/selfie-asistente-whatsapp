"""Productos con varias unidades por envase y unidades sueltas

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0064'
down_revision = '0063'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    prod = {c['name'] for c in insp.get_columns('productos')}
    if 'unidades_por_envase' not in prod:
        op.add_column('productos', sa.Column('unidades_por_envase', sa.Integer(), nullable=True))
    if 'unidades_sueltas' not in prod:
        op.add_column('productos', sa.Column('unidades_sueltas', sa.Integer(), nullable=False, server_default='0'))
    if 'sueltas_despues' not in {c['name'] for c in insp.get_columns('movimientos_stock')}:
        op.add_column('movimientos_stock', sa.Column('sueltas_despues', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('movimientos_stock', 'sueltas_despues')
    op.drop_column('productos', 'unidades_sueltas')
    op.drop_column('productos', 'unidades_por_envase')
