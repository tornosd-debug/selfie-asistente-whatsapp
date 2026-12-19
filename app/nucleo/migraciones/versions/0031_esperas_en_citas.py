"""Citas con tramos de espera: la profesional queda libre

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('citas', sa.Column('esperas', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('citas', 'esperas')
