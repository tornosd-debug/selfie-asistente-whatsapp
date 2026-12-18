"""Retirada de efectivo en el arqueo (efectivo real = billetes + monedas + retirada)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('cierres_caja') as b:
        b.add_column(sa.Column('retirada', sa.Numeric(10, 2), nullable=False, server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('cierres_caja') as b:
        b.drop_column('retirada')
