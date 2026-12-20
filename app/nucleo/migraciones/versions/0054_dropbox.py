"""Buzón y Dropbox: cuentas de entrada/salida y documentos ya copiados

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0054'
down_revision = '0053'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tablas = insp.get_table_names()
    if 'dropbox_conexion' not in tablas:
        op.create_table(
            'dropbox_conexion',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('rol', sa.String(10), nullable=False, server_default='salida'),
            sa.Column('refresh_token', sa.Text(), nullable=False, server_default=''),
            sa.Column('cuenta', sa.String(160), nullable=False, server_default=''),
            sa.Column('carpeta', sa.String(300), nullable=False, server_default=''),
            sa.Column('estado_oauth', sa.String(60), nullable=False, server_default=''),
            sa.Column('estado_oauth_hasta', sa.DateTime(timezone=True)),
            sa.Column('conectada_en', sa.DateTime(timezone=True)),
            sa.Column('ultimo_error', sa.String(300), nullable=False, server_default=''),
        )
    if 'dropbox_envios' not in tablas:
        op.create_table(
            'dropbox_envios',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('documento_id', sa.Integer(), sa.ForeignKey('buzon_documentos.id', ondelete='CASCADE'), nullable=False, index=True),
            sa.Column('conexion_id', sa.Integer(), sa.ForeignKey('dropbox_conexion.id', ondelete='CASCADE'), nullable=False, index=True),
            sa.Column('enviado', sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table('dropbox_envios')
    op.drop_table('dropbox_conexion')
