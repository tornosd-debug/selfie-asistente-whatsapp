"""Excepciones manuales a la cláusula de devoluciones de pagos

Revision ID: 0045
Revises: 0044
"""
from alembic import op
import sqlalchemy as sa


revision = '0045'
down_revision = '0044'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('pagos_redsys', sa.Column('excepcion', sa.String(20), nullable=False, server_default=''))
    op.add_column('pagos_redsys', sa.Column('excepcion_motivo', sa.String(300), nullable=False, server_default=''))
    op.add_column('pagos_redsys', sa.Column('excepcion_por', sa.String(80), nullable=False, server_default=''))
    op.add_column('pagos_redsys', sa.Column('excepcion_en', sa.DateTime(timezone=True)))


def downgrade() -> None:
    for c in ('excepcion_en', 'excepcion_por', 'excepcion_motivo', 'excepcion'):
        op.drop_column('pagos_redsys', c)
