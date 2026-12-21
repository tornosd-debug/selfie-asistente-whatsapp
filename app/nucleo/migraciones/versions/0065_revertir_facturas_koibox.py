"""Revierte lo que las facturas confirmadas sumaron al stock de productos de Koibox

Decisión de david (2026-12-21): las cifras de Koibox son las reales y las facturas de OlivIA no las tocan.
Resta las entradas «Factura …» de los productos de Koibox, borra esos movimientos y, si el producto no tiene otros
movimientos, suelta `gestion_local` para que la copia nocturna le devuelva coste y precio de Koibox.

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0065'
down_revision = '0064'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    filas = bind.execute(sa.text(
        "SELECT m.id, m.producto_id, m.cantidad FROM movimientos_stock m JOIN productos p ON p.id = m.producto_id "
        "WHERE p.koibox_id IS NOT NULL AND m.tipo = 'entrada' AND m.nota LIKE 'Factura %'")).fetchall()
    if not filas:
        return
    por_producto: dict[int, int] = {}
    for _id, pid, cant in filas:
        por_producto[pid] = por_producto.get(pid, 0) + int(cant or 0)
    bind.execute(sa.text("DELETE FROM movimientos_stock WHERE id IN (" + ",".join(str(int(f[0])) for f in filas) + ")"))
    for pid, cant in por_producto.items():
        bind.execute(sa.text("UPDATE productos SET existencias = COALESCE(existencias, 0) - :c WHERE id = :p"), {"c": cant, "p": pid})
        otros = bind.execute(sa.text("SELECT COUNT(*) FROM movimientos_stock WHERE producto_id = :p"), {"p": pid}).scalar()
        if not otros:
            bind.execute(sa.text("UPDATE productos SET gestion_local = false WHERE id = :p"), {"p": pid})


def downgrade() -> None:
    pass
