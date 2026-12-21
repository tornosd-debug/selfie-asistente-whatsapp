"""Segunda pasada: quitar el correo de Rita Delgado Fralie de fichas ajenas, aunque Rita tenga varias fichas

La 0069 solo actuaba con una única ficha de Rita con correo; si estaba repetida (o el apellido venía distinto)
no hizo nada. Aquí vale cualquier ficha que empiece por «Rita Delgado» (nombre y apellidos en cualquier campo).

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0070'
down_revision = '0069'
branch_labels = None
depends_on = None

MOTIVO = "Correo de Rita Delgado Fralie puesto en fichas de otras personas (a petición de david)"
NOMBRE = "lower(trim(coalesce(nombre,'') || ' ' || coalesce(apellido1,'') || ' ' || coalesce(apellido2,'')))"


def upgrade() -> None:
    bind = op.get_bind()
    esrita = f"({NOMBRE} LIKE 'rita delgado%')"
    correos = {r[0] for r in bind.execute(sa.text(
        f"SELECT lower(trim(email)) FROM clientas WHERE unida_a_id IS NULL AND email <> '' AND {esrita}")).fetchall()}
    for correo in correos:
        otras = bind.execute(sa.text(
            f"SELECT id, email FROM clientas WHERE lower(trim(email)) = :c AND NOT {esrita}"), {"c": correo}).fetchall()
        for cid, email in otras:
            bind.execute(sa.text("INSERT INTO correos_quitados (clienta_id, email, motivo) VALUES (:i, :e, :m)"),
                         {"i": cid, "e": email, "m": MOTIVO})
            bind.execute(sa.text("UPDATE clientas SET email = '' WHERE id = :i"), {"i": cid})


def downgrade() -> None:
    pass  # los originales siguen en correos_quitados; los devuelve el downgrade de la 0069
