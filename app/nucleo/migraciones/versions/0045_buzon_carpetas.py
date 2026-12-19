"""Buzón: carpetas del archivo reducidas a Gastos, Productos, Laboral y Otros

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-20
"""
from alembic import op


revision = '0045'
down_revision = '0044'
branch_labels = None
depends_on = None

CAMBIOS = [("/Facturas de proveedores", "/Productos"), ("/Personal/Nóminas", "/Laboral"),
           ("/Personal/Bajas y altas", "/Laboral"), ("/Personal/Otros", "/Laboral"), ("/Sin clasificar", "/Otros")]


def upgrade() -> None:
    for antes, despues in CAMBIOS:
        op.execute(f"UPDATE buzon_documentos SET ruta = REPLACE(ruta, '{antes}', '{despues}') WHERE ruta LIKE '%{antes}'")


def downgrade() -> None:
    pass  # las carpetas nuevas agrupan a las antiguas: no se puede volver a separar
