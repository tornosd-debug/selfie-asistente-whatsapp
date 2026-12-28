"""Estado de entrega (enviado, entregado, leído) de los mensajes salientes

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0082'
down_revision = '0081'
branch_labels = None
depends_on = None


def _columnas(tabla: str) -> set[str]:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(tabla)}


def upgrade() -> None:
    if 'estado' not in _columnas('mensajes'):
        op.add_column('mensajes', sa.Column('estado', sa.String(12), nullable=False, server_default=''))


def downgrade() -> None:
    op.drop_column('mensajes', 'estado')
