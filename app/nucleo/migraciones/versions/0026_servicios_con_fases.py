"""Servicios con fases (los combinados pasan a ser servicios), texto web y escandallo

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('servicios', sa.Column('texto_web', sa.Text(), nullable=False, server_default=''))
    op.add_column('servicios', sa.Column('gestion_local', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('servicios', sa.Column('combinado_koibox_id', sa.Integer(), nullable=True))
    op.create_index('ix_servicios_combinado_koibox_id', 'servicios', ['combinado_koibox_id'], unique=True)
    op.create_table(
        'fases_servicio',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('servicio_id', sa.Integer(), sa.ForeignKey('servicios.id', ondelete='CASCADE'), nullable=False),
        sa.Column('orden', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('tipo', sa.String(10), nullable=False, server_default='trabajo'),
        sa.Column('nombre', sa.String(200), nullable=False, server_default=''),
        sa.Column('duracion_min', sa.Integer(), nullable=False, server_default='0'),
    )
    op.create_index('ix_fases_servicio_servicio_id', 'fases_servicio', ['servicio_id'])
    op.create_table(
        'escandallo_servicio',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('servicio_id', sa.Integer(), sa.ForeignKey('servicios.id', ondelete='CASCADE'), nullable=False),
        sa.Column('producto_id', sa.Integer(), sa.ForeignKey('productos.id'), nullable=False),
        sa.Column('cantidad', sa.Numeric(10, 3), nullable=False, server_default='1'),
    )
    op.create_index('ix_escandallo_servicio_servicio_id', 'escandallo_servicio', ['servicio_id'])
    _servicios_desde_combinados()


def _servicios_desde_combinados() -> None:
    """Los combinados ya copiados pasan a ser servicios con fases, sin esperar a la copia de esta noche."""
    bd = op.get_bind()
    meta = sa.MetaData()
    meta.reflect(bind=bd, only=('servicios', 'servicios_combinados', 'pasos_combinado', 'fases_servicio'))
    sv, cb, pc, fs = (meta.tables[n] for n in ('servicios', 'servicios_combinados', 'pasos_combinado',
                                               'fases_servicio'))
    for c in bd.execute(sa.select(cb)).mappings().all():
        pasos = bd.execute(sa.select(pc).where(pc.c.combinado_id == c['id']).order_by(pc.c.orden)).mappings().all()
        fases, precio, categoria = [], 0, None
        for p in pasos:
            if p['tipo'] == 'espera':
                fases.append(('espera', 'Espera', p['duracion_min'] or 0))
                continue
            base = bd.execute(sa.select(sv).where(sv.c.id == p['servicio_id'])).mappings().first() \
                if p['servicio_id'] else None
            if base is None:
                continue
            precio += base['precio'] or 0
            categoria = categoria or base['categoria_id']
            fases.append(('trabajo', base['nombre'], p['duracion_min'] or base['duracion_min'] or 0))
        nuevo = bd.execute(sv.insert().values(
            nombre=c['nombre'], activo=c['activo'], online=c['online'], categoria_id=categoria, precio=precio,
            duracion_min=sum(f[2] for f in fases), combinado_koibox_id=c['koibox_id'], detalle='', texto_web='',
            descuento_online=0))
        sid = nuevo.inserted_primary_key[0]
        for i, (tipo, nombre, minutos) in enumerate(fases):
            bd.execute(fs.insert().values(servicio_id=sid, orden=i, tipo=tipo, nombre=nombre[:200],
                                          duracion_min=minutos))


def downgrade() -> None:
    op.drop_table('escandallo_servicio')
    op.drop_table('fases_servicio')
    op.drop_index('ix_servicios_combinado_koibox_id', table_name='servicios')
    op.drop_column('servicios', 'combinado_koibox_id')
    op.drop_column('servicios', 'gestion_local')
    op.drop_column('servicios', 'texto_web')
