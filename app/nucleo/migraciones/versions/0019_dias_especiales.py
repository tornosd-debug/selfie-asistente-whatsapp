"""Calendario del centro: festivos y medias jornadas, con los festivos de Koibox y el 24 y 31 de diciembre

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-18
"""
from datetime import date

from alembic import op
import sqlalchemy as sa


revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None

# Copia de Configuración › Festivos de Koibox (vista el 18-12-2026). Los fijos valen para todos los años; los que
# cambian de fecha (Semana Santa, Feria, Corpus) son los de 2026. Jueves y Viernes Santo de 2027 salen de la
# fecha de la Pascua; la Feria y el Corpus de 2027 los pone el centro cuando se publiquen.
FIJOS = [("01-01", "Año nuevo"), ("01-06", "Reyes"), ("02-28", "Andalucía"), ("05-01", "Trabajo"),
         ("08-15", "Virgen de los Reyes"), ("10-12", "El Pilar"), ("11-01", "Todos los Santos"),
         ("12-06", "Constitución"), ("12-08", "Inmaculada"), ("12-25", "Navidad")]
CONCRETOS = [(date(2026, 4, 2), "Jueves Santo"), (date(2026, 4, 3), "Viernes Santo"), (date(2026, 4, 4), "Sábado Santo"),
             (date(2026, 4, 22), "Miércoles de Feria"), (date(2026, 4, 25), "Sábado de Feria"),
             (date(2026, 6, 4), "Corpus Christi"), (date(2027, 3, 25), "Jueves Santo"), (date(2027, 3, 26), "Viernes Santo")]
MEDIAS = [("12-24", "Nochebuena"), ("12-31", "Nochevieja")]


def upgrade() -> None:
    tabla = op.create_table(
        'dias_especiales',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('fecha', sa.Date(), nullable=True, index=True),
        sa.Column('mes_dia', sa.String(5), nullable=False, server_default=''),
        sa.Column('tipo', sa.String(10), nullable=False, server_default='festivo'),
        sa.Column('nombre', sa.String(120), nullable=False, server_default=''),
    )
    op.bulk_insert(tabla, [{"fecha": None, "mes_dia": md, "tipo": "festivo", "nombre": n} for md, n in FIJOS]
                   + [{"fecha": f, "mes_dia": "", "tipo": "festivo", "nombre": n} for f, n in CONCRETOS]
                   + [{"fecha": None, "mes_dia": md, "tipo": "media", "nombre": n} for md, n in MEDIAS])


def downgrade() -> None:
    op.drop_table('dias_especiales')
