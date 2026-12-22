"""UVA (bronceado): ventas del centro, no de ninguna empleada (decisión de david, 2026-12-22).

Los servicios y bonos de UVA, los cobre quien los cobre, se apuntan a «UVA»: el antiguo «Mostrador» de Koibox,
renombrado. UVA es una profesional interna e inactiva, así que nunca sale como columna de la agenda, ni en
los filtros de empleadas, ni en los informes de producción o comisiones de ninguna trabajadora.
"""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .modelos import LineaVenta, Profesional, Venta

UVA = "UVA"
_RE_UVA = re.compile(r"\buva\b", re.IGNORECASE)


def es_uva(linea) -> bool:
    """Línea de UVA (servicio, bono o sesión de bono). Koibox la deja unas veces en la empleada y otras
    en Mostrador, así que se reconoce por su nombre/categoría."""
    return bool(_RE_UVA.search(f"{getattr(linea, 'concepto', '') or ''} {getattr(linea, 'categoria', '') or ''}"))


def _plano(nombre: str) -> str:
    return unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().strip().lower()


def es_mostrador(nombre: str) -> bool:
    return _plano(nombre) in ("mostrador", "uva")


def nombre_interno(nombre: str) -> str:
    """«Mostrador» (o «UVA») se llama siempre UVA; cualquier otro nombre se queda como viene."""
    return UVA if es_mostrador(nombre) else nombre


def profesional_uva(s: Session, crear: bool = True) -> Profesional | None:
    """La profesional interna UVA (la que era «Mostrador»). La crea si no existe; siempre inactiva."""
    filas = [p for p in s.scalars(select(Profesional).order_by(Profesional.id)) if es_mostrador(p.nombre)]
    if not filas and not crear:
        return None
    if filas:
        p = next((x for x in filas if _plano(x.nombre) == "uva"), filas[0])
    else:
        p = Profesional(nombre=UVA, activa=False)
        s.add(p)
    p.nombre, p.activa = UVA, False
    s.flush()
    return p


def aplicar_uva(s: Session, venta: Venta) -> bool:
    """Apunta a UVA las líneas de UVA de esta venta; si todas lo son, también quien la cobra."""
    uva_lineas = [l for l in venta.lineas if es_uva(l)]
    if not uva_lineas:
        return False
    p = profesional_uva(s)
    cambio = False
    for l in uva_lineas:
        if l.realizada_por_id != p.id:
            l.realizada_por_id, cambio = p.id, True
    if len(uva_lineas) == len(venta.lineas) and venta.cobrada_por_id != p.id:
        venta.cobrada_por_id, cambio = p.id, True
    return cambio


def reasignar_uva(s: Session) -> int:
    """Pasa a UVA lo que ya estaba guardado (idempotente). Devuelve cuántas ventas cambió."""
    profesional_uva(s, crear=False)  # si ya existe «Mostrador», pasa a llamarse UVA
    ids = set(s.scalars(select(LineaVenta.venta_id).where(
        or_(LineaVenta.concepto.ilike("%uva%"), LineaVenta.categoria.ilike("%uva%")))))
    n = 0
    if not ids:
        return 0
    for i in range(0, len(ids), 500):
        lote = list(ids)[i:i + 500]
        for v in s.scalars(select(Venta).options(selectinload(Venta.lineas)).where(Venta.id.in_(lote))):
            n += aplicar_uva(s, v)
    return n
