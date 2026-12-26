"""Quitar la plataforma vibradora: servicio, equipo y consentimiento pasan a inactivos (sin borrar nada)

El histórico (citas, ventas, firmas) se conserva. Los servicios quedan en gestión local para que la
copia de Koibox no los vuelva a activar.

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa


revision = '0075'
down_revision = '0074'
branch_labels = None
depends_on = None

PATRON = '%vibrad%'


def upgrade() -> None:
    bind = op.get_bind()
    tablas = set(sa.inspect(bind).get_table_names())
    if 'servicios' in tablas:
        bind.execute(sa.text(
            "UPDATE servicios SET activo = :no, online = :no, gestion_local = :si WHERE lower(nombre) LIKE :p"),
            {'no': False, 'si': True, 'p': PATRON})
    if 'recursos' in tablas:
        bind.execute(sa.text(
            "UPDATE recursos SET activo = :no, gestion_local = :si WHERE lower(nombre) LIKE :p"),
            {'no': False, 'si': True, 'p': PATRON})
    if 'plantillas_consentimiento' in tablas:
        bind.execute(sa.text("UPDATE plantillas_consentimiento SET activa = :no WHERE lower(nombre) LIKE :p"),
                     {'no': False, 'p': PATRON})


def downgrade() -> None:
    pass  # no se vuelve a activar nada solo: se haría a mano desde la app
