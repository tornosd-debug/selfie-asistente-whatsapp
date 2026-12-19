"""Tickets propios: ajustes, contadores, registros inalterables y registro de eventos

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

TABLAS_INALTERABLES = ('tickets_propios', 'eventos_sif')
MENSAJE = 'Los registros de facturacion no se pueden modificar ni borrar'


def upgrade() -> None:
    op.create_table(
        'ajustes_tickets',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('activo', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('nif', sa.String(20), nullable=False, server_default=''),
        sa.Column('razon_social', sa.String(200), nullable=False, server_default=''),
        sa.Column('domicilio', sa.String(300), nullable=False, server_default=''),
        sa.Column('serie_ticket', sa.String(6), nullable=False, server_default='T'),
        sa.Column('serie_rectificativa', sa.String(6), nullable=False, server_default='R'),
        sa.Column('pie', sa.String(300), nullable=False, server_default=''),
        sa.Column('con_qr', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('activado_en', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        'contadores_ticket',
        sa.Column('serie', sa.String(10), primary_key=True),
        sa.Column('ultimo', sa.Integer(), nullable=False, server_default='0'),
    )
    op.create_table(
        'tickets_propios',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('serie', sa.String(10), nullable=False),
        sa.Column('numero', sa.Integer(), nullable=False),
        sa.Column('numero_serie', sa.String(30), nullable=False, unique=True),
        sa.Column('tipo', sa.String(4), nullable=False),
        sa.Column('fecha', sa.Date(), nullable=False),
        sa.Column('fecha_hora', sa.String(40), nullable=False),
        sa.Column('venta_id', sa.Integer(), sa.ForeignKey('ventas.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('rectifica_id', sa.Integer(), sa.ForeignKey('tickets_propios.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('motivo', sa.String(300), nullable=False, server_default=''),
        sa.Column('importe_total', sa.Numeric(12, 2), nullable=False),
        sa.Column('cuota_total', sa.Numeric(12, 2), nullable=False),
        sa.Column('desglose', sa.JSON(), nullable=True),
        sa.Column('lineas', sa.JSON(), nullable=True),
        sa.Column('pagos', sa.JSON(), nullable=True),
        sa.Column('emisor', sa.JSON(), nullable=True),
        sa.Column('emitido_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('huella_anterior', sa.String(64), nullable=False, server_default=''),
        sa.Column('huella', sa.String(64), nullable=False),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('serie', 'numero', name='uq_ticket_serie_numero'),
    )
    op.create_index('ix_tickets_propios_fecha', 'tickets_propios', ['fecha'])
    op.create_index('ix_tickets_propios_venta_id', 'tickets_propios', ['venta_id'])
    op.create_index('ix_tickets_propios_rectifica_id', 'tickets_propios', ['rectifica_id'])
    op.create_table(
        'eventos_sif',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fecha_hora', sa.String(40), nullable=False),
        sa.Column('tipo', sa.String(40), nullable=False),
        sa.Column('detalle', sa.Text(), nullable=False, server_default=''),
        sa.Column('usuaria', sa.String(120), nullable=False, server_default=''),
        sa.Column('huella_anterior', sa.String(64), nullable=False, server_default=''),
        sa.Column('huella', sa.String(64), nullable=False),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_eventos_sif_tipo', 'eventos_sif', ['tipo'])
    # Defensa en la propia base de datos: estas tablas solo admiten altas
    dialecto = op.get_bind().dialect.name
    if dialecto == 'postgresql':
        op.execute(f"CREATE FUNCTION rechazar_cambio_registro() RETURNS trigger AS $$ BEGIN "
                   f"RAISE EXCEPTION '{MENSAJE}'; END; $$ LANGUAGE plpgsql")
    for t in TABLAS_INALTERABLES:
        for accion in ('UPDATE', 'DELETE'):
            if dialecto == 'postgresql':
                op.execute(f"CREATE TRIGGER {t}_no_{accion.lower()} BEFORE {accion} ON {t} "
                           f"FOR EACH ROW EXECUTE FUNCTION rechazar_cambio_registro()")
            elif dialecto == 'sqlite':
                op.execute(f"CREATE TRIGGER {t}_no_{accion.lower()} BEFORE {accion} ON {t} "
                           f"BEGIN SELECT RAISE(ABORT, '{MENSAJE}'); END")


def downgrade() -> None:
    dialecto = op.get_bind().dialect.name
    for t in TABLAS_INALTERABLES:
        for accion in ('update', 'delete'):
            op.execute(f"DROP TRIGGER IF EXISTS {t}_no_{accion}" + (f" ON {t}" if dialecto == 'postgresql' else ''))
    if dialecto == 'postgresql':
        op.execute('DROP FUNCTION IF EXISTS rechazar_cambio_registro()')
    op.drop_table('eventos_sif')
    op.drop_table('tickets_propios')
    op.drop_table('contadores_ticket')
    op.drop_table('ajustes_tickets')
