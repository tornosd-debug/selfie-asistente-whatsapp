"""Señal ligada a una cita: cita pendiente de pago, hueco retenido y envío por WhatsApp

Revision ID: 0092
Revises: 0091
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa


revision = '0092'
down_revision = '0091'
branch_labels = None
depends_on = None


def upgrade() -> None:
    columnas = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('pagos_redsys')}
    if 'cita_id' not in columnas:
        op.add_column('pagos_redsys', sa.Column('cita_id', sa.Integer, nullable=True))
        op.create_index('ix_pagos_redsys_cita_id', 'pagos_redsys', ['cita_id'])
    if 'libera_en' not in columnas:
        op.add_column('pagos_redsys', sa.Column('libera_en', sa.DateTime(timezone=True), nullable=True))
    if 'enviado_en' not in columnas:
        op.add_column('pagos_redsys', sa.Column('enviado_en', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_index('ix_pagos_redsys_cita_id', table_name='pagos_redsys')
    op.drop_column('pagos_redsys', 'enviado_en')
    op.drop_column('pagos_redsys', 'libera_en')
    op.drop_column('pagos_redsys', 'cita_id')
