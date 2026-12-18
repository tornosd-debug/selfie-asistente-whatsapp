"""Caja como en Koibox: movimientos de caja, arqueos/cierres de OlivIA e id de Koibox en las ventas

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('ventas') as b:
        b.add_column(sa.Column('koibox_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('observaciones', sa.Text(), nullable=False, server_default=''))
        b.create_unique_constraint('uq_ventas_koibox_id', ['koibox_id'])
    op.create_table(
        'movimientos_caja',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('koibox_id', sa.Integer(), nullable=True, unique=True),
        sa.Column('fecha', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('descripcion', sa.Text(), nullable=False),
        sa.Column('importe', sa.Numeric(10, 2), nullable=False),
        sa.Column('forma_pago', sa.String(40), nullable=False),
        sa.Column('venta_koibox_id', sa.Integer(), nullable=True),
        sa.Column('venta_id', sa.Integer(), sa.ForeignKey('ventas.id', ondelete='SET NULL'), nullable=True),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=True),
        sa.Column('nombre_empleado', sa.String(120), nullable=False),
        sa.Column('origen', sa.String(20), nullable=False),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_movimientos_caja_fecha', 'movimientos_caja', ['fecha'])
    op.create_index('ix_movimientos_caja_venta_id', 'movimientos_caja', ['venta_id'])
    op.create_index('ix_movimientos_caja_venta_koibox_id', 'movimientos_caja', ['venta_koibox_id'])
    op.create_table(
        'cierres_caja',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fecha', sa.Date(), nullable=False, unique=True),
        sa.Column('efectivo_teorico', sa.Numeric(10, 2), nullable=False),
        sa.Column('efectivo_real', sa.Numeric(10, 2), nullable=False),
        sa.Column('tarjeta_teorica', sa.Numeric(10, 2), nullable=False),
        sa.Column('tarjeta_real', sa.Numeric(10, 2), nullable=False),
        sa.Column('siguiente_jornada', sa.Numeric(10, 2), nullable=False),
        sa.Column('recuento', sa.JSON(), nullable=False),
        sa.Column('observaciones', sa.Text(), nullable=False),
        sa.Column('hecho_por', sa.String(120), nullable=False),
        sa.Column('actualizado', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('cierres_caja')
    op.drop_index('ix_movimientos_caja_venta_koibox_id', 'movimientos_caja')
    op.drop_index('ix_movimientos_caja_venta_id', 'movimientos_caja')
    op.drop_index('ix_movimientos_caja_fecha', 'movimientos_caja')
    op.drop_table('movimientos_caja')
    with op.batch_alter_table('ventas') as b:
        b.drop_constraint('uq_ventas_koibox_id', type_='unique')
        b.drop_column('observaciones')
        b.drop_column('koibox_id')
