"""Foto del perfil de cada profesional (se ve en la cabecera de su columna en la agenda)

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('profesionales', sa.Column('foto', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('profesionales', 'foto')
