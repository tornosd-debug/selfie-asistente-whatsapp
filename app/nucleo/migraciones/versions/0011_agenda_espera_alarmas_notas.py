"""Agenda: lista de espera, alarmas y notas

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'lista_espera',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clienta_id', sa.Integer(), nullable=True),
        sa.Column('nombre', sa.String(length=200), nullable=False),
        sa.Column('telefono', sa.String(length=30), nullable=False),
        sa.Column('profesional_id', sa.Integer(), nullable=True),
        sa.Column('servicios', sa.String(length=300), nullable=False),
        sa.Column('fecha', sa.Date(), nullable=True),
        sa.Column('franja', sa.String(length=20), nullable=False),
        sa.Column('duracion_min', sa.Integer(), nullable=True),
        sa.Column('notas', sa.Text(), nullable=False),
        sa.Column('atendida', sa.Boolean(), nullable=False),
        sa.Column('creada_por', sa.String(length=120), nullable=False),
        sa.Column('creada_en', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['clienta_id'], ['clientas.id']),
        sa.ForeignKeyConstraint(['profesional_id'], ['profesionales.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_lista_espera_clienta_id', 'lista_espera', ['clienta_id'])
    op.create_index('ix_lista_espera_fecha', 'lista_espera', ['fecha'])
    op.create_table(
        'alarmas_agenda',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('titulo', sa.String(length=200), nullable=False),
        sa.Column('detalle', sa.Text(), nullable=False),
        sa.Column('fecha', sa.Date(), nullable=False),
        sa.Column('hora', sa.Time(), nullable=True),
        sa.Column('repetir', sa.String(length=10), nullable=False),
        sa.Column('para', sa.String(length=300), nullable=False),
        sa.Column('confirmada', sa.Boolean(), nullable=False),
        sa.Column('creada_por', sa.String(length=120), nullable=False),
        sa.Column('creada_en', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_alarmas_agenda_fecha', 'alarmas_agenda', ['fecha'])
    op.create_table(
        'notas_agenda',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('titulo', sa.String(length=200), nullable=False),
        sa.Column('observaciones', sa.Text(), nullable=False),
        sa.Column('propietaria', sa.String(length=120), nullable=False),
        sa.Column('usuaria_id', sa.Integer(), nullable=True),
        sa.Column('creada_en', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('notas_agenda')
    op.drop_index('ix_alarmas_agenda_fecha', table_name='alarmas_agenda')
    op.drop_table('alarmas_agenda')
    op.drop_index('ix_lista_espera_fecha', table_name='lista_espera')
    op.drop_index('ix_lista_espera_clienta_id', table_name='lista_espera')
    op.drop_table('lista_espera')
