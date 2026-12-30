"""Códigos promocionales y su rastro en los pagos

Revision ID: 0090
Revises: 0089
"""
from alembic import op
import sqlalchemy as sa


revision = '0090'
down_revision = '0089'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'codigos_promo',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('codigo', sa.String(30), nullable=False, unique=True),
        sa.Column('tipo', sa.String(3), nullable=False),
        sa.Column('valor', sa.Numeric(10, 2), nullable=False),
        sa.Column('caduca', sa.Date()),
        sa.Column('max_usos', sa.Integer()),
        sa.Column('usos', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('activo', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('nota', sa.String(120), nullable=False, server_default=''),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column('pagos_redsys', sa.Column('promo_codigo', sa.String(30), nullable=False, server_default=''))
    op.add_column('pagos_redsys', sa.Column('promo_descuento_precio_cent', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('pagos_redsys', 'promo_descuento_precio_cent')
    op.drop_column('pagos_redsys', 'promo_codigo')
    op.drop_table('codigos_promo')
