"""Clave de Google para la hoja de la gestoría, subida desde la app (cifrada)

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0058'
down_revision = '0057'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'ajustes_hoja' not in insp.get_table_names():
        op.create_table(
            'ajustes_hoja',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('credenciales', sa.Text(), nullable=False, server_default=''),
            sa.Column('subida_en', sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    op.drop_table('ajustes_hoja')
