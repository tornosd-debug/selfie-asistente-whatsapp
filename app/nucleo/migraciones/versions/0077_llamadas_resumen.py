"""Grabación, transcripción y resumen de las llamadas de la centralita

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-27
"""
from alembic import op
import sqlalchemy as sa


revision = '0077'
down_revision = '0076'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('llamadas')}
    if 'grabacion_id' not in cols:
        op.add_column('llamadas', sa.Column('grabacion_id', sa.String(200), nullable=False, server_default=''))
    if 'proceso' not in cols:
        op.add_column('llamadas', sa.Column('proceso', sa.String(20), nullable=False, server_default=''))
    if 'intentos' not in cols:
        op.add_column('llamadas', sa.Column('intentos', sa.Integer, nullable=False, server_default='0'))
    if 'transcripcion' not in cols:
        op.add_column('llamadas', sa.Column('transcripcion', sa.Text, nullable=False, server_default=''))
    if 'resumen' not in cols:
        op.add_column('llamadas', sa.Column('resumen', sa.Text, nullable=False, server_default=''))


def downgrade() -> None:
    for c in ('resumen', 'transcripcion', 'intentos', 'proceso', 'grabacion_id'):
        op.drop_column('llamadas', c)
