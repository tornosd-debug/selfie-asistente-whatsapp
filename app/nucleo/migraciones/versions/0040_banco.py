"""Extracto del banco y su emparejado con las facturas de proveedores

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'movimientos_banco',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fecha', sa.Date(), nullable=False),
        sa.Column('fecha_valor', sa.Date(), nullable=True),
        sa.Column('concepto', sa.String(500), nullable=False, server_default=''),
        sa.Column('contraparte', sa.String(200), nullable=False, server_default=''),
        sa.Column('importe', sa.Numeric(12, 2), nullable=False),
        sa.Column('saldo', sa.Numeric(12, 2), nullable=True),
        sa.Column('huella', sa.String(64), nullable=False, unique=True),
        sa.Column('clase', sa.String(20), nullable=False, server_default='proveedor'),
        sa.Column('estado', sa.String(12), nullable=False, server_default='pendiente'),
        sa.Column('factura_id', sa.Integer(), sa.ForeignKey('facturas_proveedor.id', ondelete='SET NULL'), nullable=True),
        sa.Column('automatico', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('categoria', sa.String(40), nullable=False, server_default=''),
        sa.Column('nota', sa.String(300), nullable=False, server_default=''),
        sa.Column('importado_en', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_movimientos_banco_fecha', 'movimientos_banco', ['fecha'])
    op.create_index('ix_movimientos_banco_estado', 'movimientos_banco', ['estado'])
    op.create_index('ix_movimientos_banco_factura_id', 'movimientos_banco', ['factura_id'])
    op.create_table(
        'reglas_banco',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contraparte', sa.String(200), nullable=False, unique=True),
        sa.Column('categoria', sa.String(40), nullable=False, server_default='otros'),
        sa.Column('nota', sa.String(300), nullable=False, server_default=''),
    )


def downgrade() -> None:
    op.drop_table('reglas_banco')
    op.drop_index('ix_movimientos_banco_factura_id', table_name='movimientos_banco')
    op.drop_index('ix_movimientos_banco_estado', table_name='movimientos_banco')
    op.drop_index('ix_movimientos_banco_fecha', table_name='movimientos_banco')
    op.drop_table('movimientos_banco')
