"""Tickets: nombre comercial en la cabecera (Selfie Beauty)

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('ajustes_tickets', sa.Column('nombre_comercial', sa.String(120), nullable=False, server_default='Selfie Beauty'))


def downgrade() -> None:
    op.drop_column('ajustes_tickets', 'nombre_comercial')
