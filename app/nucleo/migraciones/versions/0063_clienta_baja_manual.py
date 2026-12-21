"""Clienta marcada a mano como no activa

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0063'
down_revision = '0062'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'baja_manual' not in {c['name'] for c in insp.get_columns('clientas')}:
        op.add_column('clientas', sa.Column('baja_manual', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('clientas', 'baja_manual')
