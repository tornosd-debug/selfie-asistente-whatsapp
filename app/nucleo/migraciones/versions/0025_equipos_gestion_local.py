"""Equipos: editar y borrar también los de Koibox sin que la copia los pise

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('recursos', sa.Column('gestion_local', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('recursos', sa.Column('eliminado', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('recursos', 'eliminado')
    op.drop_column('recursos', 'gestion_local')
