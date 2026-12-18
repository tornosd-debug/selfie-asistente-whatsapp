"""Caja inicial a mano en el arqueo (la API de Koibox no da la apertura de caja)

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('cierres_caja') as b:
        b.add_column(sa.Column('caja_inicial', sa.Numeric(10, 2), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('cierres_caja') as b:
        b.drop_column('caja_inicial')
