"""Clave API de acceso total (para que Claude trabaje en OlivIA sin la app)

Revision ID: 0093
Revises: 0092
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa


revision = '0093'
down_revision = '0092'
branch_labels = None
depends_on = None


def upgrade() -> None:
    columnas = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('claves_api')}
    if 'ambito' not in columnas:
        op.add_column('claves_api', sa.Column('ambito', sa.String(10), nullable=False, server_default='externo'))


def downgrade() -> None:
    op.drop_column('claves_api', 'ambito')
