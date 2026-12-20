"""Enciende la emisión de tickets propios con los datos fiscales del centro (orden de david, 2026-12-20)

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0049'
down_revision = '0048'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    fila = bind.execute(sa.text("SELECT id, activo, nif FROM ajustes_tickets WHERE id = 1")).fetchone()
    datos = {"nif": "B90429291", "rs": "Espacios Nervión S.L.", "dom": "C/ Luis Montoto 24, 41018 Sevilla"}
    if fila is None:
        bind.execute(sa.text(
            "INSERT INTO ajustes_tickets (id, activo, nif, razon_social, nombre_comercial, domicilio, serie_ticket, "
            "serie_rectificativa, pie, con_qr, activado_en) VALUES (1, :a, :nif, :rs, 'Selfie Beauty', :dom, 'T', 'R', "
            "'Gracias por tu visita', :qr, CURRENT_TIMESTAMP)"), {**datos, "a": True, "qr": False})
        return
    if fila.activo:
        return
    # Solo rellena lo que david no haya puesto ya; no toca series ni NIF si ya hay uno.
    bind.execute(sa.text(
        "UPDATE ajustes_tickets SET activo = :a, activado_en = CURRENT_TIMESTAMP, "
        "nif = CASE WHEN nif = '' OR nif IS NULL THEN :nif ELSE nif END, "
        "razon_social = CASE WHEN razon_social = '' OR razon_social IS NULL THEN :rs ELSE razon_social END, "
        "domicilio = CASE WHEN domicilio = '' OR domicilio IS NULL THEN :dom ELSE domicilio END WHERE id = 1"),
        {**datos, "a": True})


def downgrade() -> None:
    pass
