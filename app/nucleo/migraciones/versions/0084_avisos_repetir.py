"""Repetir tareas por semanas (como en Horarios)

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0084'
down_revision = '0083'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('avisos_empleada')}
    if 'semanas' not in cols:
        op.add_column('avisos_empleada', sa.Column('semanas', sa.Integer))
    if 'numeros_semana' not in cols:
        op.add_column('avisos_empleada', sa.Column('numeros_semana', sa.JSON, nullable=False, server_default='[]'))


def downgrade() -> None:
    op.drop_column('avisos_empleada', 'numeros_semana')
    op.drop_column('avisos_empleada', 'semanas')
