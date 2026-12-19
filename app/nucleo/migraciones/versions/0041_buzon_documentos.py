"""Buzón de documentos: archivo por trimestre con clasificación automática

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'buzon_documentos',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nombre_original', sa.String(200), nullable=False, server_default=''),
        sa.Column('nombre_final', sa.String(200), nullable=False, server_default=''),
        sa.Column('ruta', sa.String(160), nullable=False, server_default=''),
        sa.Column('huella', sa.String(64), nullable=False),
        sa.Column('tipo_mime', sa.String(80), nullable=False, server_default=''),
        sa.Column('bytes_originales', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('datos', sa.LargeBinary(), nullable=False),
        sa.Column('cifrado', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('tipo', sa.String(20), nullable=False, server_default='otro'),
        sa.Column('estado', sa.String(12), nullable=False, server_default='revisar'),
        sa.Column('nota', sa.String(500), nullable=False, server_default=''),
        sa.Column('fecha_doc', sa.Date()),
        sa.Column('emisor', sa.String(160), nullable=False, server_default=''),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id', ondelete='SET NULL')),
        sa.Column('extra', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('ref_tipo', sa.String(20), nullable=False, server_default=''),
        sa.Column('ref_id', sa.Integer()),
        sa.Column('subido_por', sa.String(80), nullable=False, server_default=''),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_buzon_documentos_ruta', 'buzon_documentos', ['ruta'])
    op.create_index('ix_buzon_documentos_huella', 'buzon_documentos', ['huella'])
    op.create_index('ix_buzon_documentos_tipo', 'buzon_documentos', ['tipo'])
    op.create_index('ix_buzon_documentos_estado', 'buzon_documentos', ['estado'])


def downgrade() -> None:
    op.drop_table('buzon_documentos')
