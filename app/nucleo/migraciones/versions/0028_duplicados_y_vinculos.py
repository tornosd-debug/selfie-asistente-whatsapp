"""Unir fichas duplicadas (reversible) y vínculos entre clientes

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Esta migración se llamó también «0027» (igual que la del LEAXER): si ya se aplicó con ese número, no se repite
    if 'uniones_clientas' in sa.inspect(op.get_bind()).get_table_names():
        return
    with op.batch_alter_table('clientas') as t:
        t.add_column(sa.Column('unida_a_id', sa.Integer(), nullable=True))
        t.add_column(sa.Column('unida_en', sa.DateTime(timezone=True), nullable=True))
        t.create_foreign_key('fk_clientas_unida_a', 'clientas', ['unida_a_id'], ['id'])
        t.create_index('ix_clientas_unida_a_id', ['unida_a_id'])
    op.create_table(
        'uniones_clientas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('principal_id', sa.Integer(), sa.ForeignKey('clientas.id'), nullable=False),
        sa.Column('absorbida_id', sa.Integer(), sa.ForeignKey('clientas.id'), nullable=False),
        sa.Column('por', sa.String(120), nullable=False, server_default=''),
        sa.Column('motivo', sa.String(300), nullable=False, server_default=''),
        sa.Column('detalle', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('creada', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('deshecha_en', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_uniones_clientas_principal_id', 'uniones_clientas', ['principal_id'])
    op.create_index('ix_uniones_clientas_absorbida_id', 'uniones_clientas', ['absorbida_id'])
    op.create_table(
        'parejas_revisadas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('a_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), nullable=False),
        sa.Column('b_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), nullable=False),
        sa.Column('por', sa.String(120), nullable=False, server_default=''),
        sa.Column('creada', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('a_id', 'b_id'),
    )
    op.create_index('ix_parejas_revisadas_a_id', 'parejas_revisadas', ['a_id'])
    op.create_index('ix_parejas_revisadas_b_id', 'parejas_revisadas', ['b_id'])
    op.create_table(
        'vinculos_clientas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), nullable=False),
        sa.Column('otra_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('nota', sa.String(300), nullable=False, server_default=''),
        sa.Column('por', sa.String(120), nullable=False, server_default=''),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('clienta_id', 'otra_id'),
    )
    op.create_index('ix_vinculos_clientas_clienta_id', 'vinculos_clientas', ['clienta_id'])
    op.create_index('ix_vinculos_clientas_otra_id', 'vinculos_clientas', ['otra_id'])


def downgrade() -> None:
    op.drop_table('vinculos_clientas')
    op.drop_table('parejas_revisadas')
    op.drop_table('uniones_clientas')
    with op.batch_alter_table('clientas') as t:
        t.drop_index('ix_clientas_unida_a_id')
        t.drop_constraint('fk_clientas_unida_a', type_='foreignkey')
        t.drop_column('unida_en')
        t.drop_column('unida_a_id')
