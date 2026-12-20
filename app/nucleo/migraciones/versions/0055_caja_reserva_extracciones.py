"""Caja 2: extracciones (pagos varios y adelantos a trabajadoras que se descuentan en la nómina)

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0055'
down_revision = '0054'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('movimientos_reserva') as b:
        b.add_column(sa.Column('motivo', sa.String(20), nullable=False, server_default=''))
        b.add_column(sa.Column('sobre_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id', name='fk_reserva_profesional'), nullable=True))
        b.add_column(sa.Column('mes_descuento', sa.String(7), nullable=True))
        b.add_column(sa.Column('descontado', sa.Boolean(), nullable=False, server_default=sa.false()))
        b.create_index('ix_movimientos_reserva_sobre_id', ['sobre_id'])
        b.create_index('ix_movimientos_reserva_profesional_id', ['profesional_id'])


def downgrade() -> None:
    with op.batch_alter_table('movimientos_reserva') as b:
        b.drop_index('ix_movimientos_reserva_profesional_id')
        b.drop_index('ix_movimientos_reserva_sobre_id')
        for c in ('descontado', 'mes_descuento', 'profesional_id', 'sobre_id', 'motivo'):
            b.drop_column(c)
