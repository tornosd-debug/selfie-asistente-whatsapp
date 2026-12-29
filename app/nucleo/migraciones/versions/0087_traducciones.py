"""Traducciones de la web y de las reservas (inglés y francés), corregibles desde Marketing

Revision ID: 0087
Revises: 0086
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = '0087'
down_revision = '0086'
branch_labels = None
depends_on = None


def upgrade() -> None:
    if 'traducciones' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'traducciones',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('ambito', sa.String(16), nullable=False),
        sa.Column('idioma', sa.String(4), nullable=False),
        sa.Column('clave_hash', sa.String(40), nullable=False),
        sa.Column('clave', sa.Text, nullable=False),
        sa.Column('texto', sa.Text, nullable=False, server_default=''),
        sa.Column('editado', sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column('actualizada', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('ambito', 'idioma', 'clave_hash'),
    )
    op.create_index('ix_traducciones_ambito', 'traducciones', ['ambito'])


def downgrade() -> None:
    op.drop_index('ix_traducciones_ambito', 'traducciones')
    op.drop_table('traducciones')
