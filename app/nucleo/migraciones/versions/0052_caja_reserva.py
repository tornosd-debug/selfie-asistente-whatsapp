"""Caja 2 (reserva): cambio de la caja del día y sobres de retirada hasta llevarlos al banco

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0052'
down_revision = '0051'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'movimientos_reserva',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fecha', sa.Date(), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('importe', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('recuento', sa.JSON(), nullable=False),
        sa.Column('descripcion', sa.Text(), nullable=False, server_default=''),
        sa.Column('cierre_fecha', sa.Date(), nullable=True, unique=True),
        sa.Column('llevado_banco', sa.Date(), nullable=True),
        sa.Column('llevado_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('hecho_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_movimientos_reserva_fecha', 'movimientos_reserva', ['fecha'])
    op.create_index('ix_movimientos_reserva_tipo', 'movimientos_reserva', ['tipo'])


def downgrade() -> None:
    op.drop_table('movimientos_reserva')
