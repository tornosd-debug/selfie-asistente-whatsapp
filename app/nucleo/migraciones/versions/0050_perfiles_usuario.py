"""Perfiles de usuario: las empleadas que ya tenían cuenta pasan a «recepción» para no perder lo que usan hoy

Antes la empleada podía usar el chat, cobrar y la caja. Con los perfiles nuevos eso es de recepción y encargada; las
cuentas existentes se pasan a recepción para que mañana el salón siga funcionando igual. david las ajusta en
Configuración > Equipo (las que solo hacen tratamientos vuelven a «Empleada»).

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0050'
down_revision = '0049'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().execute(sa.text("UPDATE usuarias SET rol = 'recepcion' WHERE rol = 'empleada'"))


def downgrade() -> None:
    op.get_bind().execute(sa.text("UPDATE usuarias SET rol = 'empleada' WHERE rol = 'recepcion'"))
