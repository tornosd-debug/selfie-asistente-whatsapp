"""Casillas obligatorias en los consentimientos y carga de los 18 textos revisados

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-18

Los consentimientos se cargan SIN servicios asignados: así no aparece ningún aviso en la agenda
hasta que administración los asigne (Configuración > Consentimientos). Si ya hay un consentimiento
con el mismo nombre, no se toca.
"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('versiones_consentimiento', sa.Column('casillas', sa.JSON(), nullable=True))
    op.add_column('firmas_consentimiento', sa.Column('casillas_marcadas', sa.JSON(), nullable=True))

    from app.nucleo.semilla_consentimientos import CONSENTIMIENTOS

    bind = op.get_bind()
    plantillas = sa.table('plantillas_consentimiento', sa.column('id', sa.Integer), sa.column('nombre', sa.String),
                          sa.column('activa', sa.Boolean), sa.column('pide_cuestionario', sa.Boolean),
                          sa.column('creada', sa.DateTime(timezone=True)))
    versiones = sa.table('versiones_consentimiento', sa.column('plantilla_id', sa.Integer), sa.column('numero', sa.Integer),
                         sa.column('texto', sa.Text), sa.column('casillas', sa.JSON), sa.column('creada_por', sa.String),
                         sa.column('creada', sa.DateTime(timezone=True)))
    ahora = datetime.now(timezone.utc)
    for c in CONSENTIMIENTOS:
        if bind.execute(sa.select(plantillas.c.id).where(plantillas.c.nombre == c['nombre'])).first():
            continue
        bind.execute(plantillas.insert().values(nombre=c['nombre'], activa=True, pide_cuestionario=False, creada=ahora))
        pid = bind.execute(sa.select(plantillas.c.id).where(plantillas.c.nombre == c['nombre'])).scalar_one()
        bind.execute(versiones.insert().values(plantilla_id=pid, numero=1, texto=c['texto'], casillas=c['casillas'],
                                               creada_por='Carga inicial', creada=ahora))


def downgrade() -> None:
    op.drop_column('firmas_consentimiento', 'casillas_marcadas')
    op.drop_column('versiones_consentimiento', 'casillas')
