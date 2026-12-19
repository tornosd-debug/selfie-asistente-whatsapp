"""Consentimiento del láser LEAXER, asignado al equipo LEAXER si ya existe

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-19

Si ya hay un consentimiento con ese nombre no se toca. Si no existe ningún equipo con «leaxer» en el
nombre, se carga sin asignar y se asigna luego en Configuración > Consentimientos.
"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.nucleo.semilla_leaxer import CASILLAS, NOMBRE, TEXTO

    bind = op.get_bind()
    plantillas = sa.table('plantillas_consentimiento', sa.column('id', sa.Integer), sa.column('nombre', sa.String),
                          sa.column('activa', sa.Boolean), sa.column('pide_cuestionario', sa.Boolean),
                          sa.column('creada', sa.DateTime(timezone=True)))
    versiones = sa.table('versiones_consentimiento', sa.column('plantilla_id', sa.Integer), sa.column('numero', sa.Integer),
                         sa.column('texto', sa.Text), sa.column('casillas', sa.JSON), sa.column('creada_por', sa.String),
                         sa.column('creada', sa.DateTime(timezone=True)))
    recursos = sa.table('recursos', sa.column('id', sa.Integer), sa.column('nombre', sa.String), sa.column('eliminado', sa.Boolean))
    enlaces = sa.table('plantilla_recursos', sa.column('recurso_id', sa.Integer), sa.column('plantilla_id', sa.Integer))
    if bind.execute(sa.select(plantillas.c.id).where(plantillas.c.nombre == NOMBRE)).first():
        return
    ahora = datetime.now(timezone.utc)
    bind.execute(plantillas.insert().values(nombre=NOMBRE, activa=True, pide_cuestionario=False, creada=ahora))
    pid = bind.execute(sa.select(plantillas.c.id).where(plantillas.c.nombre == NOMBRE)).scalar_one()
    bind.execute(versiones.insert().values(plantilla_id=pid, numero=1, texto=TEXTO, casillas=CASILLAS,
                                           creada_por='Carga inicial', creada=ahora))
    for rid in bind.execute(sa.select(recursos.c.id).where(sa.func.lower(recursos.c.nombre).like('%leaxer%'),
                                                           recursos.c.eliminado.is_(False))).scalars().all():
        bind.execute(enlaces.insert().values(recurso_id=rid, plantilla_id=pid))


def downgrade() -> None:
    pass
