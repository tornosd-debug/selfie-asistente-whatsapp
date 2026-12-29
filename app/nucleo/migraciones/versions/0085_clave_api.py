"""Clave API externa (como la de Koibox) y su registro de usos

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = '0085'
down_revision = '0084'
branch_labels = None
depends_on = None


def upgrade() -> None:
    tablas = set(sa.inspect(op.get_bind()).get_table_names())
    if 'claves_api' not in tablas:
        op.create_table(
            'claves_api',
            sa.Column('id', sa.Integer, primary_key=True),
            sa.Column('huella', sa.String(64), nullable=False),
            sa.Column('prefijo', sa.String(16), nullable=False),
            sa.Column('creada', sa.DateTime(timezone=True), nullable=False),
            sa.Column('creada_por', sa.String(80), nullable=False, server_default=''),
            sa.Column('revocada_en', sa.DateTime(timezone=True)),
            sa.Column('ultimo_uso', sa.DateTime(timezone=True)),
            sa.Column('usos', sa.Integer, nullable=False, server_default='0'),
        )
        op.create_index('ix_claves_api_huella', 'claves_api', ['huella'], unique=True)
    if 'usos_clave_api' not in tablas:
        op.create_table(
            'usos_clave_api',
            sa.Column('id', sa.Integer, primary_key=True),
            sa.Column('clave_id', sa.Integer, sa.ForeignKey('claves_api.id', ondelete='CASCADE'), nullable=False),
            sa.Column('cuando', sa.DateTime(timezone=True), nullable=False),
            sa.Column('metodo', sa.String(8), nullable=False),
            sa.Column('ruta', sa.String(200), nullable=False),
            sa.Column('estado', sa.Integer, nullable=False),
            sa.Column('ip', sa.String(64), nullable=False, server_default=''),
        )
        op.create_index('ix_usos_clave_api_clave_id', 'usos_clave_api', ['clave_id'])
        op.create_index('ix_usos_clave_api_cuando', 'usos_clave_api', ['cuando'])


def downgrade() -> None:
    op.drop_table('usos_clave_api')
    op.drop_table('claves_api')
