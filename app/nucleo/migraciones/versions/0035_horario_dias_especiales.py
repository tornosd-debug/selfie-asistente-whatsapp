"""Días especiales con horario del centro (24-dic cierra a las 15:00) y festivos 2027 trasladados (BOJA)

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-19
"""
from datetime import date

from alembic import op
import sqlalchemy as sa


revision = '0035'
down_revision = '0034'
branch_labels = None
depends_on = None

# Decreto 84/2026, de 29 de abril (BOJA nº 84, 05-05-2026): en 2027 el 28 de febrero y el 15 de agosto caen en
# domingo y se trasladan al lunes. Los festivos locales de Sevilla de 2027 no se cargan hasta verlos en el
# BOJA o el BOP (la prensa dice 14 de abril y 27 de mayo, sin confirmar en fuente oficial).
TRASLADADOS_2027 = [(date(2027, 3, 1), "Día de Andalucía (trasladado)"), (date(2027, 8, 16), "Asunción (trasladado)")]


def upgrade() -> None:
    op.add_column('dias_especiales', sa.Column('hora_apertura', sa.String(5), nullable=False, server_default=''))
    op.add_column('dias_especiales', sa.Column('hora_cierre', sa.String(5), nullable=False, server_default=''))
    tabla = sa.table('dias_especiales', sa.column('fecha', sa.Date), sa.column('mes_dia', sa.String),
                     sa.column('tipo', sa.String), sa.column('nombre', sa.String),
                     sa.column('hora_cierre', sa.String))
    op.execute(tabla.update().where(sa.and_(tabla.c.mes_dia == '12-24', tabla.c.tipo == 'media'))
               .values(hora_cierre='15:00'))
    for f, n in TRASLADADOS_2027:
        existe = op.get_bind().execute(sa.select(sa.func.count()).select_from(tabla).where(tabla.c.fecha == f)).scalar()
        if not existe:
            op.bulk_insert(tabla, [{"fecha": f, "mes_dia": "", "tipo": "festivo", "nombre": n, "hora_cierre": ""}])


def downgrade() -> None:
    op.drop_column('dias_especiales', 'hora_cierre')
    op.drop_column('dias_especiales', 'hora_apertura')
