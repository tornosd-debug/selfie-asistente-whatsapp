"""Consentimientos asignables a equipos (cubren los servicios de cada equipo)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('plantilla_recursos',
    sa.Column('recurso_id', sa.Integer(), nullable=False),
    sa.Column('plantilla_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['plantilla_id'], ['plantillas_consentimiento.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recurso_id'], ['recursos.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('recurso_id', 'plantilla_id')
    )


def downgrade() -> None:
    op.drop_table('plantilla_recursos')
