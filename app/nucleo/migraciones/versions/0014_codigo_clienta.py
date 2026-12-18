"""Código de clienta de Koibox (el número que ve el equipo), para el listado de Clientes

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('clientas', sa.Column('codigo', sa.String(30), nullable=False, server_default=''))
    op.create_index('ix_clientas_codigo', 'clientas', ['codigo'])


def downgrade() -> None:
    op.drop_index('ix_clientas_codigo', 'clientas')
    op.drop_column('clientas', 'codigo')
