"""Historial de sesiones de bono gastadas desde OlivIA

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa


revision = '0074'
down_revision = '0073'
branch_labels = None
depends_on = None


def upgrade() -> None:
    if 'bonos_sesiones' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'bonos_sesiones',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('bono_id', sa.Integer, sa.ForeignKey('bonos_vendidos.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('servicio_id', sa.Integer, sa.ForeignKey('servicios.id'), nullable=True),
        sa.Column('servicio_nombre', sa.String(200), nullable=False, server_default=''),
        sa.Column('cantidad', sa.Integer, nullable=False, server_default='1'),
        sa.Column('fecha', sa.DateTime(timezone=True), nullable=False),
        sa.Column('profesional_id', sa.Integer, sa.ForeignKey('profesionales.id'), nullable=True),
        sa.Column('venta_id', sa.Integer, sa.ForeignKey('ventas.id', ondelete='SET NULL'), nullable=True),
        sa.Column('por', sa.String(120), nullable=False, server_default=''),
        sa.Column('deshecha', sa.Boolean, nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_table('bonos_sesiones')
