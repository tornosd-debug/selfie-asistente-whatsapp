"""Buzón: carpetas del archivo: Gastos y Productos por trimestre, Laboral y Otros por año

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-20
"""
from alembic import op


revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None

CAMBIOS = [("/Facturas de proveedores", "/Productos"), ("/Personal/Nóminas", "/Laboral"),
           ("/Personal/Bajas y altas", "/Laboral"), ("/Personal/Otros", "/Laboral"), ("/Sin clasificar", "/Otros")]


def upgrade() -> None:
    for antes, despues in CAMBIOS:
        op.execute(f"UPDATE buzon_documentos SET ruta = REPLACE(ruta, '{antes}', '{despues}') WHERE ruta LIKE '%{antes}'")
    for carpeta in ("Laboral", "Otros"):  # «2026/T4/Laboral» → «2026/Laboral»
        op.execute(f"UPDATE buzon_documentos SET ruta = SUBSTR(ruta, 1, 4) || '/' || SUBSTR(ruta, 9) WHERE ruta LIKE '____/T_/{carpeta}'")


def downgrade() -> None:
    pass  # las carpetas nuevas agrupan a las antiguas: no se puede volver a separar
