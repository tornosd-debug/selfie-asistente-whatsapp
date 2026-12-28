"""Ajustes de llamadas (IA y tonos) y teléfonos VIP

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0078'
down_revision = '0077'
branch_labels = None
depends_on = None


def upgrade() -> None:
    tablas = set(sa.inspect(op.get_bind()).get_table_names())
    if 'ajustes_llamadas' not in tablas:
        op.create_table('ajustes_llamadas',
                        sa.Column('id', sa.Integer, primary_key=True),
                        sa.Column('ia_activa', sa.Boolean, nullable=False, server_default=sa.true()),
                        sa.Column('tonos_antes_ia', sa.Integer, nullable=False, server_default='4'))
    if 'llamadas_vip' not in tablas:
        op.create_table('llamadas_vip',
                        sa.Column('id', sa.Integer, primary_key=True),
                        sa.Column('telefono', sa.String(30), nullable=False, unique=True),
                        sa.Column('nombre', sa.String(120), nullable=False, server_default=''),
                        sa.Column('creado', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade() -> None:
    op.drop_table('llamadas_vip')
    op.drop_table('ajustes_llamadas')
