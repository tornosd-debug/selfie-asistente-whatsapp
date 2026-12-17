"""Usuarias de la app del equipo y autora de los mensajes escritos desde la app

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'usuarias',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('usuario', sa.String(length=60), nullable=False),
        sa.Column('nombre', sa.String(length=80), nullable=False),
        sa.Column('rol', sa.String(length=20), nullable=False),
        sa.Column('profesional_id', sa.Integer(), nullable=True),
        sa.Column('clave_hash', sa.String(length=300), nullable=False),
        sa.Column('clave_cambiada_en', sa.DateTime(timezone=True), nullable=False),
        sa.Column('activa', sa.Boolean(), nullable=False),
        sa.Column('ultimo_acceso', sa.DateTime(timezone=True), nullable=True),
        sa.Column('creada', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['profesional_id'], ['profesionales.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('usuario'),
    )
    with op.batch_alter_table('mensajes') as tabla:
        tabla.add_column(sa.Column('usuaria', sa.String(length=80), nullable=False, server_default=''))


def downgrade() -> None:
    with op.batch_alter_table('mensajes') as tabla:
        tabla.drop_column('usuaria')
    op.drop_table('usuarias')
