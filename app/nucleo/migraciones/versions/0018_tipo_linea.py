"""Líneas de venta con su tipo (servicio, producto, bono, pack...), id de Koibox y precio de catálogo

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('lineas_venta') as b:
        b.add_column(sa.Column('tipo', sa.String(30), nullable=False, server_default=''))
        b.add_column(sa.Column('item_koibox_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('precio_catalogo', sa.Numeric(10, 2), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('lineas_venta') as b:
        b.drop_column('precio_catalogo')
        b.drop_column('item_koibox_id')
        b.drop_column('tipo')
