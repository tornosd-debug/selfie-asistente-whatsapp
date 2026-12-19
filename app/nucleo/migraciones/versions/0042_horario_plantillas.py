"""Plantillas de horario semanal guardadas con nombre

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0042'
down_revision = '0041'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'horario_plantillas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nombre', sa.String(80), nullable=False, unique=True),
        sa.Column('tramos', sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('horario_plantillas')
