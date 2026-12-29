"""Menú de cada mensaje del Chat: reacción, destacado, editado, borrado en OlivIA y mensaje citado

Revision ID: 0088
Revises: 0087
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = '0088'
down_revision = '0087'
branch_labels = None
depends_on = None


def upgrade() -> None:
    columnas = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('mensajes')}
    if 'reaccion' not in columnas:
        op.add_column('mensajes', sa.Column('reaccion', sa.String(16), nullable=False, server_default=''))
    for nombre in ('destacado', 'editado', 'borrado'):
        if nombre not in columnas:
            op.add_column('mensajes', sa.Column(nombre, sa.Boolean, nullable=False, server_default=sa.false()))
    if 'citado_id' not in columnas:
        op.add_column('mensajes', sa.Column('citado_id', sa.Integer, nullable=True))


def downgrade() -> None:
    for nombre in ('citado_id', 'borrado', 'editado', 'destacado', 'reaccion'):
        op.drop_column('mensajes', nombre)
