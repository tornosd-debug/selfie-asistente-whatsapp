"""Permiso para ver datos de salud y registro de quién los consulta

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('usuarias') as tabla:
        tabla.add_column(sa.Column('ve_datos_salud', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        'accesos_datos',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('usuaria', sa.String(length=80), nullable=False),
        sa.Column('clienta_id', sa.Integer(), nullable=False),
        sa.Column('que', sa.String(length=80), nullable=False),
        sa.Column('cuando', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['clienta_id'], ['clientas.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_accesos_datos_clienta_id', 'accesos_datos', ['clienta_id'])
    op.create_index('ix_accesos_datos_cuando', 'accesos_datos', ['cuando'])


def downgrade() -> None:
    op.drop_table('accesos_datos')
    with op.batch_alter_table('usuarias') as tabla:
        tabla.drop_column('ve_datos_salud')
