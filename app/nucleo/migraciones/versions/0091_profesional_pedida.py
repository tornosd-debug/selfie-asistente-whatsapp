"""Cita con profesional pedida expresamente por la clienta (distintivo: no se mueve)

Revision ID: 0091
Revises: 0090
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa


revision = '0091'
down_revision = '0090'
branch_labels = None
depends_on = None


def upgrade() -> None:
    columnas = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('citas')}
    if 'profesional_pedida' not in columnas:
        op.add_column('citas', sa.Column('profesional_pedida', sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('citas', 'profesional_pedida')
