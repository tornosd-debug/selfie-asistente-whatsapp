"""Firma de consentimientos por enlace: se guarda el móvil y la hora de la verificación por SMS

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0071'
down_revision = '0070'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('firmas_consentimiento')}
    if 'sms_movil' not in cols:
        op.add_column('firmas_consentimiento', sa.Column('sms_movil', sa.String(20), nullable=False, server_default=''))
    if 'sms_verificado_en' not in cols:
        op.add_column('firmas_consentimiento', sa.Column('sms_verificado_en', sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column('firmas_consentimiento', 'sms_verificado_en')
    op.drop_column('firmas_consentimiento', 'sms_movil')
