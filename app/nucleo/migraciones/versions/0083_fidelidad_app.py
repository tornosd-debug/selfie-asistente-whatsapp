"""Programa de puntos y amigas de la app de clientas

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0083'
down_revision = '0082'
branch_labels = None
depends_on = None


def _columnas(tabla: str) -> set[str]:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(tabla)}


def upgrade() -> None:
    cols = _columnas('ajustes_marketing')
    for nombre, tipo, defecto in (('fid_activa', sa.Boolean(), sa.false()), ('fid_puntos_por_euro', sa.Integer(), '1'),
                                  ('fid_puntos_premio', sa.Integer(), '100'), ('fid_premio_euros', sa.Integer(), '10'),
                                  ('fid_puntos_amiga', sa.Integer(), '50')):
        if nombre not in cols:
            op.add_column('ajustes_marketing', sa.Column(nombre, tipo, nullable=False, server_default=defecto))
    if 'fid_desde' not in cols:
        op.add_column('ajustes_marketing', sa.Column('fid_desde', sa.Date(), nullable=True))
    if 'movimientos_puntos' not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table('movimientos_puntos',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id'), nullable=False, index=True),
            sa.Column('puntos', sa.Integer(), nullable=False),
            sa.Column('motivo', sa.String(20), nullable=False),
            sa.Column('ref_clienta_id', sa.Integer(), sa.ForeignKey('clientas.id'), nullable=True),
            sa.Column('nota', sa.String(300), nullable=False, server_default=''),
            sa.Column('usuario', sa.String(80), nullable=False, server_default=''),
            sa.Column('creado', sa.DateTime(timezone=True), nullable=False))


def downgrade() -> None:
    op.drop_table('movimientos_puntos')
    for c in ('fid_activa', 'fid_desde', 'fid_puntos_por_euro', 'fid_puntos_premio', 'fid_premio_euros', 'fid_puntos_amiga'):
        op.drop_column('ajustes_marketing', c)
