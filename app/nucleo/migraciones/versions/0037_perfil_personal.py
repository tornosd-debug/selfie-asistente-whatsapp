"""Perfil de cada trabajadora: días de vacaciones, datos cifrados, documentos cifrados y registro de accesos

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = '0037'
down_revision = '0036'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'perfiles_personal',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=False, unique=True),
        sa.Column('dias_vacaciones', sa.Integer(), nullable=False, server_default='30'),
        sa.Column('dias_asuntos', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('datos_cifrados', sa.Text()),
    )
    op.create_table(
        'documentos_personal',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False, server_default='otro'),
        sa.Column('titulo', sa.String(200), nullable=False, server_default=''),
        sa.Column('fecha', sa.Date()),
        sa.Column('ausencia_id', sa.Integer(), sa.ForeignKey('ausencias.id', ondelete='SET NULL')),
        sa.Column('nombre_archivo', sa.String(200), nullable=False, server_default=''),
        sa.Column('tipo_mime', sa.String(80), nullable=False, server_default=''),
        sa.Column('bytes_originales', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('datos_cifrados', sa.LargeBinary(), nullable=False),
        sa.Column('subido_por', sa.String(80), nullable=False, server_default=''),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_documentos_personal_profesional_id', 'documentos_personal', ['profesional_id'])
    op.create_table(
        'accesos_personal',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('usuaria', sa.String(80), nullable=False),
        sa.Column('profesional_id', sa.Integer(), sa.ForeignKey('profesionales.id'), nullable=False),
        sa.Column('que', sa.String(120), nullable=False),
        sa.Column('cuando', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_accesos_personal_profesional_id', 'accesos_personal', ['profesional_id'])
    op.create_index('ix_accesos_personal_cuando', 'accesos_personal', ['cuando'])


def downgrade() -> None:
    op.drop_table('accesos_personal')
    op.drop_table('documentos_personal')
    op.drop_table('perfiles_personal')
