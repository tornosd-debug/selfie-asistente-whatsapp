"""Nóminas por mes y su informe mensual en el perfil de la trabajadora

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('documentos_personal', sa.Column('mes', sa.String(7)))
    op.create_table(
        'nominas_mes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=False),
        sa.Column('mes', sa.String(7), nullable=False),
        sa.Column('bruto', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('ss_empresa', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('gastos_centro', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('comision', sa.Numeric(10, 2), nullable=False, server_default='0'),
        sa.Column('jornada_horas', sa.Integer(), nullable=False, server_default='40'),
        sa.Column('publicado', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint('profesional_id', 'mes'),
    )
    op.create_index('ix_nominas_mes_profesional_id', 'nominas_mes', ['profesional_id'])


def downgrade() -> None:
    op.drop_table('nominas_mes')
    op.drop_column('documentos_personal', 'mes')
