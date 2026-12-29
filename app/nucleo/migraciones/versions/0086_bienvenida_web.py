"""Descuento de bienvenida: clientas dadas de alta por la web de reservas

Revision ID: 0086
Revises: 0085
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = '0086'
down_revision = '0085'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('clientas')}
    if 'bienvenida_pct' not in cols:
        op.add_column('clientas', sa.Column('bienvenida_pct', sa.Integer, nullable=False, server_default='0'))
    if 'bienvenida_usada_en' not in cols:
        op.add_column('clientas', sa.Column('bienvenida_usada_en', sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column('clientas', 'bienvenida_usada_en')
    op.drop_column('clientas', 'bienvenida_pct')
