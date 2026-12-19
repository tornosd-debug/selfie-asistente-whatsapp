"""Facturas de proveedores leídas con IA, para dar entrada al stock

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'facturas_proveedor',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('estado', sa.String(12), nullable=False, server_default='borrador'),
        sa.Column('proveedor', sa.String(160), nullable=False, server_default=''),
        sa.Column('numero', sa.String(80), nullable=False, server_default=''),
        sa.Column('fecha', sa.Date(), nullable=True),
        sa.Column('categoria', sa.String(40), nullable=False, server_default='producto'),
        sa.Column('base', sa.Numeric(12, 2), nullable=True),
        sa.Column('iva_importe', sa.Numeric(12, 2), nullable=True),
        sa.Column('total', sa.Numeric(12, 2), nullable=True),
        sa.Column('avisos', sa.JSON(), nullable=True),
        sa.Column('nota', sa.String(500), nullable=False, server_default=''),
        sa.Column('creada', sa.DateTime(timezone=True), nullable=True),
        sa.Column('creada_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('confirmada_en', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_facturas_proveedor_estado', 'facturas_proveedor', ['estado'])
    op.create_table(
        'lineas_factura',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('factura_id', sa.Integer(), sa.ForeignKey('facturas_proveedor.id', ondelete='CASCADE'), nullable=False),
        sa.Column('orden', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('descripcion', sa.String(300), nullable=False, server_default=''),
        sa.Column('referencia', sa.String(80), nullable=False, server_default=''),
        sa.Column('unidades', sa.Numeric(10, 3), nullable=False, server_default='1'),
        sa.Column('coste_unitario', sa.Numeric(12, 4), nullable=True),
        sa.Column('iva', sa.Numeric(5, 2), nullable=True),
        sa.Column('importe', sa.Numeric(12, 2), nullable=True),
        sa.Column('accion', sa.String(10), nullable=False, server_default='stock'),
        sa.Column('producto_id', sa.Integer(), sa.ForeignKey('productos.id', ondelete='SET NULL'), nullable=True),
        sa.Column('dudosa', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('precio_venta', sa.Numeric(10, 2), nullable=True),
        sa.Column('aplicar_precio', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('ix_lineas_factura_factura_id', 'lineas_factura', ['factura_id'])
    op.create_table(
        'archivos_factura',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('factura_id', sa.Integer(), sa.ForeignKey('facturas_proveedor.id', ondelete='CASCADE'), nullable=False),
        sa.Column('nombre', sa.String(200), nullable=False, server_default=''),
        sa.Column('tipo_mime', sa.String(80), nullable=False, server_default=''),
        sa.Column('datos', sa.LargeBinary(), nullable=False),
    )
    op.create_index('ix_archivos_factura_factura_id', 'archivos_factura', ['factura_id'])


def downgrade() -> None:
    op.drop_table('archivos_factura')
    op.drop_table('lineas_factura')
    op.drop_table('facturas_proveedor')
