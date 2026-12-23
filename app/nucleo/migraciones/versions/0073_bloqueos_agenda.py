"""Bloqueos de la agenda (comida, médico…) como citas marcadas, con repetición en serie

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa


revision = '0073'
down_revision = '0072'
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('citas')}
    if 'bloqueo' not in cols:
        op.add_column('citas', sa.Column('bloqueo', sa.Boolean, nullable=False, server_default=sa.false()))
    if 'serie' not in cols:
        op.add_column('citas', sa.Column('serie', sa.String(40), nullable=True))
    # Los bloqueos que ya se hicieron con «Bloquear franja»: sin clienta ni servicios y de OlivIA
    op.execute(sa.text(
        "UPDATE citas SET bloqueo = :v WHERE origen = 'olivia' AND koibox_id IS NULL AND clienta_id IS NULL "
        "AND titulo = 'Bloqueo' AND id NOT IN (SELECT cita_id FROM cita_servicios)").bindparams(v=True))


def downgrade() -> None:
    op.drop_column('citas', 'serie')
    op.drop_column('citas', 'bloqueo')
