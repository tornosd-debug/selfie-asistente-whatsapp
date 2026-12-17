"""Resumen en cifras de cada copia y datos privados cifrados de las fichas

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('sincronizaciones') as tabla:
        tabla.add_column(sa.Column('resumen', sa.JSON(), nullable=True))
    with op.batch_alter_table('clientas') as tabla:
        tabla.add_column(sa.Column('informacion_clinica_cifrada', sa.Text(), nullable=True))
        tabla.add_column(sa.Column('dni_cifrado', sa.Text(), nullable=True))
        tabla.add_column(sa.Column('privados_leidos_en', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('clientas') as tabla:
        tabla.drop_column('privados_leidos_en')
        tabla.drop_column('dni_cifrado')
        tabla.drop_column('informacion_clinica_cifrada')
    with op.batch_alter_table('sincronizaciones') as tabla:
        tabla.drop_column('resumen')
