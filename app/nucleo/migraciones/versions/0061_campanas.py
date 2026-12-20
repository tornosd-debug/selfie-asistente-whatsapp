"""Calendario de campañas de marketing

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0061'
down_revision = '0060'
branch_labels = None
depends_on = None


def upgrade() -> None:
    if 'campanas' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'campanas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('clave', sa.String(60), nullable=False, unique=True),
        sa.Column('tipo', sa.String(20), nullable=False, server_default='fecha'),
        sa.Column('titulo', sa.String(160), nullable=False),
        sa.Column('evento', sa.Date()),
        sa.Column('inicio', sa.Date(), nullable=False),
        sa.Column('fin', sa.Date(), nullable=False),
        sa.Column('foco', sa.String(160), nullable=False, server_default=''),
        sa.Column('foto', sa.String(40), nullable=False, server_default=''),
        sa.Column('gancho', sa.String(160), nullable=False, server_default=''),
        sa.Column('texto', sa.Text(), nullable=False, server_default=''),
        sa.Column('oferta', sa.String(120), nullable=False, server_default=''),
        sa.Column('motivo', sa.Text(), nullable=False, server_default=''),
        sa.Column('datos', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('estado', sa.String(12), nullable=False, server_default='propuesta'),
        sa.Column('web', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_campanas_inicio', 'campanas', ['inicio'])


def downgrade() -> None:
    op.drop_table('campanas')
