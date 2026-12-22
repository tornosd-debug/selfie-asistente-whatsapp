"""Calendario de fondos de temporada: fechas editables por el equipo

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-22
"""
from alembic import op
import sqlalchemy as sa


revision = '0072'
down_revision = '0071'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('ajustes_marketing')}
    if 'calendario_fondos' not in cols:
        op.add_column('ajustes_marketing', sa.Column('calendario_fondos', sa.Text, nullable=False, server_default=''))


def downgrade() -> None:
    op.drop_column('ajustes_marketing', 'calendario_fondos')
