"""Móvil de cada cuenta del equipo, para mandarle por SMS el código con el que crea su clave

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa


revision = '0076'
down_revision = '0075'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('usuarias')}
    if 'movil' not in cols:
        op.add_column('usuarias', sa.Column('movil', sa.String(20), nullable=False, server_default=''))


def downgrade() -> None:
    op.drop_column('usuarias', 'movil')
