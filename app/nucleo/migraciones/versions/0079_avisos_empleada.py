"""Tareas diarias y producto estrella para las empleadas

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0079'
down_revision = '0078'
branch_labels = None
depends_on = None


def upgrade() -> None:
    tablas = set(sa.inspect(op.get_bind()).get_table_names())
    if 'avisos_empleada' not in tablas:
        op.create_table('avisos_empleada',
                        sa.Column('id', sa.Integer, primary_key=True),
                        sa.Column('tipo', sa.String(10), nullable=False),
                        sa.Column('titulo', sa.String(200), nullable=False),
                        sa.Column('detalle', sa.Text, nullable=False, server_default=''),
                        sa.Column('profesionales', sa.JSON, nullable=False),
                        sa.Column('dias_semana', sa.JSON, nullable=False),
                        sa.Column('desde', sa.Date),
                        sa.Column('hasta', sa.Date),
                        sa.Column('activo', sa.Boolean, nullable=False, server_default=sa.true()),
                        sa.Column('creado', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    if 'avisos_hechos' not in tablas:
        op.create_table('avisos_hechos',
                        sa.Column('id', sa.Integer, primary_key=True),
                        sa.Column('aviso_id', sa.Integer, sa.ForeignKey('avisos_empleada.id', ondelete='CASCADE'), nullable=False),
                        sa.Column('profesional_id', sa.Integer, sa.ForeignKey('profesionales.id', ondelete='CASCADE'), nullable=False),
                        sa.Column('fecha', sa.Date, nullable=False),
                        sa.Column('hecha_en', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
                        sa.UniqueConstraint('aviso_id', 'profesional_id', 'fecha'))
        op.create_index('ix_avisos_hechos_aviso_id', 'avisos_hechos', ['aviso_id'])


def downgrade() -> None:
    op.drop_table('avisos_hechos')
    op.drop_table('avisos_empleada')
