"""Productos: lo editado o movido en OlivIA no lo pisa la copia de Koibox

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('productos', sa.Column('gestion_local', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('productos', 'gestion_local')
