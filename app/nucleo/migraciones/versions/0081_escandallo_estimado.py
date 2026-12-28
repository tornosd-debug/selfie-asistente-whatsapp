"""Escandallo: líneas y costes estimados (marcados para revisar)

Revision ID: 0081
Revises: 0080
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0081'
down_revision = '0080'
branch_labels = None
depends_on = None


def _columnas(tabla: str) -> set[str]:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(tabla)}


def upgrade() -> None:
    if 'estimado' not in _columnas('escandallo_servicio'):
        op.add_column('escandallo_servicio', sa.Column('estimado', sa.Boolean, nullable=False, server_default=sa.false()))
    if 'coste_estimado' not in _columnas('productos'):
        op.add_column('productos', sa.Column('coste_estimado', sa.Numeric(10, 4)))


def downgrade() -> None:
    op.drop_column('productos', 'coste_estimado')
    op.drop_column('escandallo_servicio', 'estimado')
