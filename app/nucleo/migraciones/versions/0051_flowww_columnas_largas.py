"""Flowww: columnas de familia y producto más largas (hay líneas con varias familias juntas y productos de 293 letras)

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0051'
down_revision = '0050'
branch_labels = None
depends_on = None

AMPLIAR = (('flowww_lineas', 'familia', 80, 400), ('flowww_lineas', 'producto', 200, 500),
           ('flowww_equivalencias', 'familia', 80, 400), ('flowww_equivalencias', 'producto', 200, 500))


def upgrade() -> None:
    # Ampliar un VARCHAR es idempotente: repetirlo no cambia nada
    for tabla, columna, antes, despues in AMPLIAR:
        with op.batch_alter_table(tabla) as t:
            t.alter_column(columna, existing_type=sa.String(antes), type_=sa.String(despues), existing_nullable=False,
                           existing_server_default='')


def downgrade() -> None:
    pass  # no se acorta: se podría truncar texto
