"""Flowww como ventas normales: hora de cada línea y equivalencias de servicios

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0048'
down_revision = '0047'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Producción ya aplicó esto cuando se llamaba 0047: se comprueba qué existe para no repetirlo
    insp = sa.inspect(op.get_bind())
    if 'hora' not in {c['name'] for c in insp.get_columns('flowww_lineas')}:
        op.add_column('flowww_lineas', sa.Column('hora', sa.Time(), nullable=True))
    if 'flowww_equivalencias' in insp.get_table_names():
        return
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
