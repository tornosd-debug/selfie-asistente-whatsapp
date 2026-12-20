"""Dropbox: cada carpeta de salida recibe un tipo de documento (escaneadas, laboral u otras)

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0056'
down_revision = '0055'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if 'contenido' not in {c['name'] for c in insp.get_columns('dropbox_conexion')}:
        op.add_column('dropbox_conexion', sa.Column('contenido', sa.String(12), nullable=False, server_default='escaneadas'))


def downgrade() -> None:
    op.drop_column('dropbox_conexion', 'contenido')
