"""Foto propia en las campañas

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0062'
down_revision = '0061'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'foto_propia' not in {c['name'] for c in insp.get_columns('campanas')}:
        op.add_column('campanas', sa.Column('foto_propia', sa.LargeBinary()))


def downgrade() -> None:
    op.drop_column('campanas', 'foto_propia')
