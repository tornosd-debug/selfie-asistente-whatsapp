"""Flowww como ventas normales: hora de cada línea y equivalencias de servicios

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flowww_lineas', sa.Column('hora', sa.Time(), nullable=True))
    op.create_table(
        'flowww_equivalencias',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('producto', sa.String(200), nullable=False),
        sa.Column('familia', sa.String(80), nullable=False, server_default=''),
        sa.Column('servicio_id', sa.Integer(), sa.ForeignKey('servicios.id'), nullable=True),
        sa.Column('metodo', sa.String(12), nullable=False, server_default='ninguno'),
        sa.Column('confirmada', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('por', sa.String(120), nullable=False, server_default=''),
        sa.UniqueConstraint('producto', 'familia'),
    )
    op.create_index('ix_flowww_equivalencias_metodo', 'flowww_equivalencias', ['metodo'])


def downgrade() -> None:
    op.drop_table('flowww_equivalencias')
    op.drop_column('flowww_lineas', 'hora')
