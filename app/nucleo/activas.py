"""Quién cuenta como clienta activa (regla de david, 18-dic-2026) y cómo apartar a las que no.

No activa = Koibox la tiene de baja, alguien la marcó a mano, no tiene fecha de última visita, o su última
visita es de 2023 o antes con menos de 100 € gastados en total. Las no activas no salen en búsquedas, ni en
duplicados o familias, ni en las cifras; solo se ven en Clientes con el filtro «No activas». La ficha «Anónimo» (cita sin ficha) tampoco cuenta nunca
como clienta ni sale como no activa.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from .modelos import Cita, Clienta, Venta, ahora
from .nuevas import es_de_olivia

ZONA = ZoneInfo("Europe/Madrid")
ULTIMO_ANIO_VIEJO = 2023
GASTO_MINIMO = 100


def inicio_dia(d: date) -> datetime:
    return datetime.combine(d, time.min, ZONA)


def gastado():
    """Por clienta: total gastado, tickets, deuda y primera y última venta."""
    return (select(Venta.clienta_id.label("cid"), func.sum(Venta.total).label("total"),
                   func.count(Venta.id).label("tickets"), func.sum(Venta.deuda).label("deuda"),
                   func.min(Venta.fecha).label("primera"),
                   func.max(Venta.fecha).label("ultima"))
            .where(Venta.clienta_id.is_not(None), es_de_olivia(Venta.origen)).group_by(Venta.clienta_id).subquery())


def expresion_no_activa(g, proteger_nuevas: bool = False):
    """Condición SQL de «no activa»; `g` es la subconsulta de `gastado()` ya unida (outer join) a Clienta.
    `proteger_nuevas`: para buscar y contar, quien aún no ha venido pero es de hace menos de 90 días o tiene una
    cita pendiente no se aparta (si no, una clienta recién creada no se podría encontrar para darle cita)."""
    ingresos = func.coalesce(g.c.total, Clienta.importe_ventas, 0)
    ultima_texto = func.coalesce(func.nullif(Clienta.fecha_ultima_cita, ""), "")
    sin_fecha = g.c.ultima.is_(None) & (ultima_texto == "")
    if proteger_nuevas:
        pendiente = exists().where(Cita.clienta_id == Clienta.id, Cita.borrada_en_koibox.is_(False),
                                   Cita.fecha >= date.today())
        sin_fecha = sin_fecha & ~pendiente & (Clienta.creado < ahora() - timedelta(days=90))
    vieja = func.coalesce(g.c.ultima < inicio_dia(date(ULTIMO_ANIO_VIEJO + 1, 1, 1)), False) | \
        (g.c.ultima.is_(None) & (ultima_texto != "") & (ultima_texto < f"{ULTIMO_ANIO_VIEJO + 1}-01-01"))
    return Clienta.activa.is_(False) | Clienta.baja_manual.is_(True) | Clienta.es_anonima.is_(True) | sin_fecha | (vieja & (ingresos < GASTO_MINIMO))


def ids_no_activas_sql():
    """SELECT de los ids de las no activas, para `Clienta.id.not_in(...)` en cualquier consulta."""
    g = gastado()
    return select(Clienta.id).outerjoin(g, g.c.cid == Clienta.id).where(expresion_no_activa(g, proteger_nuevas=True))


def solo_activas(consulta):
    """Quita las no activas de una consulta sobre Clienta."""
    return consulta.where(Clienta.id.not_in(ids_no_activas_sql()))


def solo_no_activas(consulta):
    return consulta.where(Clienta.id.in_(ids_no_activas_sql()), Clienta.es_anonima.is_(False))


def ids_no_activas(s: Session) -> set[int]:
    return set(s.scalars(ids_no_activas_sql()))


def ultima_visita(s: Session, c: Clienta) -> str | None:
    """Día de la última vez que vino (última venta; si no hay, la última cita que guarda la ficha)."""
    v = s.scalar(select(func.max(Venta.fecha)).where(Venta.clienta_id == c.id, es_de_olivia(Venta.origen)))
    if v is not None:
        return v.astimezone(ZONA).date().isoformat()
    return (c.fecha_ultima_cita or "")[:10] or None


def obtener_anonima(s: Session) -> Clienta:
    """La ficha genérica «Anónimo» (para citas y ventas de quien no quiere crear ficha); se crea la primera vez."""
    c = s.scalar(select(Clienta).where(Clienta.es_anonima.is_(True), Clienta.unida_a_id.is_(None)).order_by(Clienta.id))
    if c is None:
        c = Clienta(nombre="Anónimo", es_anonima=True, activa=True, acepta_email=False, acepta_sms=False)
        s.add(c)
        s.commit()
    return c
