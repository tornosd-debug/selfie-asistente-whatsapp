"""Sincronización de clientas con Google Contactos

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0066'
down_revision = '0065'
branch_labels = None
depends_on = None


def upgrade() -> None:
    tablas = set(sa.inspect(op.get_bind()).get_table_names())
    if 'ajustes_contactos' not in tablas:
        op.create_table(
            'ajustes_contactos',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('cliente_oauth', sa.Text(), nullable=False, server_default=''),
            sa.Column('refresh_token', sa.Text(), nullable=False, server_default=''),
            sa.Column('cuenta', sa.String(160), nullable=False, server_default=''),
            sa.Column('grupo', sa.String(80), nullable=False, server_default=''),
            sa.Column('estado_oauth', sa.String(60), nullable=False, server_default=''),
            sa.Column('estado_oauth_hasta', sa.DateTime(timezone=True)),
            sa.Column('conectada_en', sa.DateTime(timezone=True)),
            sa.Column('ultimo_error', sa.String(300), nullable=False, server_default=''),
            sa.Column('ultima_pasada', sa.DateTime(timezone=True)),
        )
    if 'contactos_google' not in tablas:
        op.create_table(
            'contactos_google',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), nullable=False, unique=True),
            sa.Column('recurso', sa.String(80), nullable=False, server_default=''),
            sa.Column('etag', sa.String(80), nullable=False, server_default=''),
            sa.Column('huella', sa.String(64), nullable=False, server_default=''),
        )


def downgrade() -> None:
    op.drop_table('contactos_google')
    op.drop_table('ajustes_contactos')
