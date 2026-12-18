"""Beneficio real en Caja: gastos del negocio por categoría (los de la futura fase de gastos) y ajustes

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'gastos_negocio',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('concepto', sa.String(120), nullable=False),
        sa.Column('categoria', sa.String(40), nullable=False, server_default='otros'),
        sa.Column('tipo', sa.String(20), nullable=False, server_default='fijo'),
        sa.Column('importe_mensual', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('orden', sa.Integer(), nullable=False, server_default='0'),
    )
    op.create_table(
        'ajustes_beneficio',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('pct_producto', sa.Numeric(5, 2), nullable=False, server_default='0'),
        sa.Column('pct_comisiones', sa.Numeric(5, 2), nullable=False, server_default='0'),
        sa.Column('dias_abiertos', sa.JSON(), nullable=True),
        sa.Column('mes_normal', sa.Numeric(12, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_table('ajustes_beneficio')
    op.drop_table('gastos_negocio')
