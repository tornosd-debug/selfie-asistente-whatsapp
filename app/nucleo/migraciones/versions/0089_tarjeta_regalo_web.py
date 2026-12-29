"""Tarjeta regalo pedida por la web: servicios, pagador, pago, asignación y vídeo

Revision ID: 0089
Revises: 0088
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = '0089'
down_revision = '0088'
branch_labels = None
depends_on = None


def upgrade() -> None:
    columnas = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('tarjetas_regalo')}
    texto = lambda n, largo: sa.Column(n, sa.String(largo), nullable=False, server_default='')  # noqa: E731
    nuevas = [
        sa.Column('servicios', sa.Text, nullable=False, server_default=''),
        texto('pagador_nombre', 200), texto('pagador_movil', 30), texto('pagador_email', 200),
        texto('pago_token', 40), texto('estado_pago', 12),
        sa.Column('asignada_clienta_id', sa.Integer, nullable=True),
        sa.Column('video', sa.LargeBinary, nullable=True),
        sa.Column('video_enviado_en', sa.DateTime(timezone=True), nullable=True),
    ]
    for c in nuevas:
        if c.name not in columnas:
            op.add_column('tarjetas_regalo', c)


def downgrade() -> None:
    for n in ('video_enviado_en', 'video', 'asignada_clienta_id', 'estado_pago', 'pago_token', 'pagador_email',
              'pagador_movil', 'pagador_nombre', 'servicios'):
        op.drop_column('tarjetas_regalo', n)
