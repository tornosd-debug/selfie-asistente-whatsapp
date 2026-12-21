"""Control de asistencia: fichajes de jornada con historial de cambios

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0068'
down_revision = '0067'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tablas = set(insp.get_table_names())
    if 'registra_jornada' not in {c['name'] for c in insp.get_columns('perfiles_personal')}:
        op.add_column('perfiles_personal', sa.Column('registra_jornada', sa.Boolean(), nullable=False, server_default=sa.true()))
    if 'fichajes' not in tablas:
        op.create_table(
            'fichajes',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=False),
            sa.Column('fecha', sa.Date(), nullable=False),
            sa.Column('entrada', sa.Time(), nullable=False),
            sa.Column('salida', sa.Time()),
            sa.Column('propuesta_entrada', sa.Time()),
            sa.Column('registrada_entrada', sa.DateTime(timezone=True), nullable=False),
            sa.Column('registrada_salida', sa.DateTime(timezone=True)),
            sa.Column('origen', sa.String(10), nullable=False, server_default='app'),
            sa.Column('anulado', sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        op.create_index('ix_fichajes_profesional_id', 'fichajes', ['profesional_id'])
        op.create_index('ix_fichajes_fecha', 'fichajes', ['fecha'])
    if 'fichaje_cambios' not in tablas:
        op.create_table(
            'fichaje_cambios',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('fichaje_id', sa.Integer(), sa.ForeignKey('fichajes.id'), nullable=False),
            sa.Column('cuando', sa.DateTime(timezone=True), nullable=False),
            sa.Column('quien', sa.String(80), nullable=False),
            sa.Column('accion', sa.String(12), nullable=False),
            sa.Column('antes', sa.JSON()),
            sa.Column('despues', sa.JSON()),
            sa.Column('motivo', sa.String(300), nullable=False, server_default=''),
        )
        op.create_index('ix_fichaje_cambios_fichaje_id', 'fichaje_cambios', ['fichaje_id'])


def downgrade() -> None:
    op.drop_table('fichaje_cambios')
    op.drop_table('fichajes')
    op.drop_column('perfiles_personal', 'registra_jornada')
