"""Solo el equipo actual en activo: Maite, Carmen, Marga, Laura y Lucía (decisión de david, 18-dic-2026)

Las demás profesionales se ocultan (activa = false), no se borran: sus citas y ventas pasadas se quedan.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-18
"""
import unicodedata

from alembic import op
import sqlalchemy as sa


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None

EQUIPO = {'maite', 'carmen', 'marga', 'laura', 'lucia'}


def _clave(nombre: str) -> str:
    sin_tildes = unicodedata.normalize('NFKD', nombre or '').encode('ascii', 'ignore').decode()
    partes = sin_tildes.strip().lower().split()
    return partes[0] if partes else ''


def upgrade() -> None:
    tabla = sa.table('profesionales', sa.column('id', sa.Integer), sa.column('nombre', sa.String),
                     sa.column('activa', sa.Boolean))
    conexion = op.get_bind()
    for pid, nombre in conexion.execute(sa.select(tabla.c.id, tabla.c.nombre)).fetchall():
        conexion.execute(tabla.update().where(tabla.c.id == pid).values(activa=_clave(nombre) in EQUIPO))


def downgrade() -> None:
    pass
