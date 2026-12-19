"""Ausencias de las profesionales (vacaciones, asuntos propios, baja)

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0036'
down_revision = '0035'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'ausencias',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=False),
        sa.Column('desde', sa.Date(), nullable=False),
        sa.Column('hasta', sa.Date(), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False, server_default='vacaciones'),
        sa.Column('nota', sa.String(200), nullable=False, server_default=''),
    )
    op.create_index('ix_ausencias_profesional_id', 'ausencias', ['profesional_id'])
    op.create_index('ix_ausencias_desde', 'ausencias', ['desde'])
    op.create_index('ix_ausencias_hasta', 'ausencias', ['hasta'])


def downgrade() -> None:
    op.drop_table('ausencias')
