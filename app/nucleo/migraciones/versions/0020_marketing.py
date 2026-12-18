"""Pestaña Marketing: ajustes (enlace de reseñas y textos), reseñas pedidas y tarjetas regalo

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'ajustes_marketing',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('enlace_resenas', sa.String(500), nullable=False, server_default=''),
        sa.Column('texto_resena', sa.Text(), nullable=False, server_default=''),
        sa.Column('texto_cumple', sa.Text(), nullable=False, server_default=''),
    )
    op.create_table(
        'resenas_pedidas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('cita_id', sa.Integer(), sa.ForeignKey('citas.id', ondelete='SET NULL'), nullable=True),
        sa.Column('pedida_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('pedida_en', sa.DateTime(timezone=True), nullable=False, index=True),
    )
    op.create_table(
        'tarjetas_regalo',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('codigo', sa.String(20), nullable=False, unique=True),
        sa.Column('importe', sa.Numeric(10, 2), nullable=False),
        sa.Column('saldo', sa.Numeric(10, 2), nullable=False),
        sa.Column('servicio', sa.String(200), nullable=False, server_default=''),
        sa.Column('de', sa.String(200), nullable=False, server_default=''),
        sa.Column('para', sa.String(200), nullable=False, server_default=''),
        sa.Column('movil_para', sa.String(30), nullable=False, server_default=''),
        sa.Column('mensaje', sa.Text(), nullable=False, server_default=''),
        sa.Column('caduca', sa.Date(), nullable=True),
        sa.Column('anulada', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('creada_por', sa.String(120), nullable=False, server_default=''),
        sa.Column('creada_en', sa.DateTime(timezone=True), nullable=False, index=True),
    )
    op.create_table(
        'movimientos_tarjeta_regalo',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tarjeta_id', sa.Integer(), sa.ForeignKey('tarjetas_regalo.id', ondelete='CASCADE'),
                  nullable=False, index=True),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('importe', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('nota', sa.String(300), nullable=False, server_default=''),
        sa.Column('por', sa.String(120), nullable=False, server_default=''),
        sa.Column('fecha', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('movimientos_tarjeta_regalo')
    op.drop_table('tarjetas_regalo')
    op.drop_table('resenas_pedidas')
    op.drop_table('ajustes_marketing')
