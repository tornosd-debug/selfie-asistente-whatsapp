"""Ficha «Anónimo» (cita sin ficha) marcada en la clienta

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0067'
down_revision = '0066'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'es_anonima' not in {c['name'] for c in insp.get_columns('clientas')}:
        op.add_column('clientas', sa.Column('es_anonima', sa.Boolean(), nullable=False, server_default=sa.false()))
    # La ficha genérica de Koibox se llama «Anónimo» y no tiene código
    op.execute("UPDATE clientas SET es_anonima = true WHERE lower(trim(nombre)) IN ('anónimo', 'anonimo') "
               "AND coalesce(apellido1, '') = '' AND coalesce(codigo, '') = '' AND unida_a_id IS NULL")


def downgrade() -> None:
    op.drop_column('clientas', 'es_anonima')
