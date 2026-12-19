"""Enlaces de pago del TPV virtual Redsys

Revision ID: 0044
Revises: 0043
"""
from alembic import op
import sqlalchemy as sa


revision = '0044'
down_revision = '0043'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'pagos_redsys',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('token', sa.String(40), nullable=False, unique=True),
        sa.Column('pedido', sa.String(12), nullable=False, unique=True),
        sa.Column('importe_cent', sa.Integer(), nullable=False),
        sa.Column('concepto', sa.String(120), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='SET NULL')),
        sa.Column('estado', sa.String(12), nullable=False),
        sa.Column('entorno', sa.String(10), nullable=False),
        sa.Column('autorizacion', sa.String(20), nullable=False),
        sa.Column('codigo_respuesta', sa.String(10), nullable=False),
        sa.Column('creado_por', sa.String(80), nullable=False),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
        sa.Column('pagado_en', sa.DateTime(timezone=True)),
        sa.Column('condiciones_version', sa.String(20), nullable=False, server_default=''),
        sa.Column('condiciones_aceptadas', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_pagos_redsys_clienta_id', 'pagos_redsys', ['clienta_id'])


def downgrade() -> None:
    op.drop_index('ix_pagos_redsys_clienta_id', table_name='pagos_redsys')
    op.drop_table('pagos_redsys')
