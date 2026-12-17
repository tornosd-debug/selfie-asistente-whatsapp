"""Resumen en cifras de cada copia (revisión de notas de las fichas)

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('sincronizaciones') as tabla:
        tabla.add_column(sa.Column('resumen', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sincronizaciones') as tabla:
        tabla.drop_column('resumen')
