"""Histórico de Flowww: clientas, líneas de ticket, pagos y serie mensual de facturación

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'flowww_clientas',
        sa.Column('id_flowww', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('nombre', sa.String(120), nullable=False, server_default=''),
        sa.Column('apellido1', sa.String(120), nullable=False, server_default=''),
        sa.Column('apellido2', sa.String(120), nullable=False, server_default=''),
        sa.Column('email', sa.String(200), nullable=False, server_default=''),
        sa.Column('movil_normalizado', sa.String(20), nullable=False, server_default=''),
        sa.Column('fecha_nacimiento', sa.Date(), nullable=True),
        sa.Column('fecha_alta', sa.Date(), nullable=True),
        sa.Column('facturacion_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('notas', sa.Text(), nullable=False, server_default=''),
        sa.Column('en_listado', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('estado', sa.String(20), nullable=False, server_default='sin_vincular'),
        sa.Column('motivo', sa.String(200), nullable=False, server_default=''),
        sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id'), nullable=True),
        sa.Column('candidata_id', sa.Integer(), sa.ForeignKey('clientas.id'), nullable=True),
        sa.Column('manual', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('revisada_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('revisada_en', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_flowww_clientas_movil_normalizado', 'flowww_clientas', ['movil_normalizado'])
    op.create_index('ix_flowww_clientas_estado', 'flowww_clientas', ['estado'])
    op.create_index('ix_flowww_clientas_clienta_id', 'flowww_clientas', ['clienta_id'])
    op.create_table(
        'flowww_lineas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ticket', sa.String(30), nullable=False),
        sa.Column('fecha', sa.Date(), nullable=True),
        sa.Column('id_flowww', sa.Integer(), nullable=True),
        sa.Column('familia', sa.String(80), nullable=False, server_default=''),
        sa.Column('producto', sa.String(200), nullable=False, server_default=''),
        sa.Column('tipo', sa.String(40), nullable=False, server_default=''),
        sa.Column('unidades', sa.Numeric(8, 2), nullable=True),
        sa.Column('total', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('base', sa.Numeric(10, 2), nullable=True),
        sa.Column('iva', sa.Numeric(10, 2), nullable=True),
        sa.Column('vendedor', sa.String(60), nullable=False, server_default=''),
        sa.Column('profesional', sa.String(60), nullable=False, server_default=''),
        sa.Column('vendedor_original', sa.String(80), nullable=False, server_default=''),
        sa.Column('profesional_original', sa.String(80), nullable=False, server_default=''),
        sa.Column('sesion', sa.Integer(), nullable=True),
        sa.Column('rectificada', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('ix_flowww_lineas_ticket', 'flowww_lineas', ['ticket'])
    op.create_index('ix_flowww_lineas_fecha', 'flowww_lineas', ['fecha'])
    op.create_index('ix_flowww_lineas_id_flowww', 'flowww_lineas', ['id_flowww'])
    op.create_table(
        'flowww_pagos',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ticket', sa.String(30), nullable=False),
        sa.Column('fecha', sa.Date(), nullable=True),
        sa.Column('id_flowww', sa.Integer(), nullable=True),
        sa.Column('forma_pago', sa.String(60), nullable=False, server_default=''),
        sa.Column('total', sa.Numeric(10, 2), nullable=False, server_default='0'),
    )
    op.create_index('ix_flowww_pagos_ticket', 'flowww_pagos', ['ticket'])
    op.create_index('ix_flowww_pagos_fecha', 'flowww_pagos', ['fecha'])
    op.create_index('ix_flowww_pagos_id_flowww', 'flowww_pagos', ['id_flowww'])
    op.create_table(
        'facturacion_mensual',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('anio', sa.Integer(), nullable=False),
        sa.Column('mes', sa.Integer(), nullable=False),
        sa.Column('importe', sa.Numeric(12, 2), nullable=True),
        sa.Column('fiscal', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('nota', sa.String(200), nullable=False, server_default=''),
        sa.UniqueConstraint('anio', 'mes', 'fiscal'),
    )
    op.create_index('ix_facturacion_mensual_anio', 'facturacion_mensual', ['anio'])
    op.create_table(
        'facturacion_familia',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('anio', sa.Integer(), nullable=False),
        sa.Column('familia', sa.String(40), nullable=False),
        sa.Column('importe', sa.Numeric(12, 2), nullable=True),
    )
    op.create_index('ix_facturacion_familia_anio', 'facturacion_familia', ['anio'])


def downgrade() -> None:
    for t in ('facturacion_familia', 'facturacion_mensual', 'flowww_pagos', 'flowww_lineas', 'flowww_clientas'):
        op.drop_table(t)
