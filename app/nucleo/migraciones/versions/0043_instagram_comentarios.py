"""Reglas de palabra clave y comentarios de Instagram

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0043'
down_revision = '0042'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'reglas_instagram',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('palabra', sa.String(40), nullable=False, unique=True),
        sa.Column('respuesta_publica', sa.Text(), nullable=False),
        sa.Column('mensaje_privado', sa.Text(), nullable=False),
        sa.Column('activa', sa.Boolean(), nullable=False),
    )
    op.create_table(
        'comentarios_instagram',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('comentario_id', sa.String(100), nullable=False, unique=True),
        sa.Column('igsid', sa.String(60), nullable=False),
        sa.Column('usuario', sa.String(100), nullable=False),
        sa.Column('texto', sa.Text(), nullable=False),
        sa.Column('regla_id', sa.Integer(), sa.ForeignKey('reglas_instagram.id', ondelete='SET NULL')),
        sa.Column('palabra', sa.String(40), nullable=False),
        sa.Column('estado', sa.String(20), nullable=False),
        sa.Column('detalle', sa.Text(), nullable=False),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_comentarios_instagram_creado', 'comentarios_instagram', ['creado'])


def downgrade() -> None:
    op.drop_index('ix_comentarios_instagram_creado', table_name='comentarios_instagram')
    op.drop_table('comentarios_instagram')
    op.drop_table('reglas_instagram')
