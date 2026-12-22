"""Informe mensual de cada trabajadora (estilo dashboard) y su nómina del mes.

Producción = servicios + productos que ha hecho ella (líneas de ticket «realizada por») + sesiones de bono
(citas bonificadas con su precio). Ventas = servicios + productos + bonos vendidos. Sin IVA: se divide por 1,21,
como en los informes de Koibox. El coste sale de la nómina (bruto, SS de empresa, su parte de gastos y comisión),
que se apunta a mano cada mes. Las ventas de OlivIA («No es ticket») no cuentan.
"""

from __future__ import annotations

import calendar
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .caja import ZONA, _inicio
from .modelos import Cita, EstadoCita, NominaMes, Profesional, Venta
from .uva import es_uva

CERO = Decimal(0)
IVA = Decimal("1.21")
NO_PRODUCCION = {"bono", "pack", "tarjeta_regalo", "tarjeta regalo"}


def _r(x) -> float:
    return float(Decimal(x or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rango(mes: str) -> tuple[date, date]:
    m = re.fullmatch(r"(\d{4})-(\d{2})", mes or "")
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError("Mes no válido (usa AAAA-MM)")
    a, me = int(m.group(1)), int(m.group(2))
    return date(a, me, 1), date(a, me, calendar.monthrange(a, me)[1])


def mes_anterior(mes: str, n: int = 1) -> str:
    d, _ = rango(mes)
    for _i in range(n):
        d = (d - timedelta(days=1)).replace(day=1)
    return f"{d.year}-{d.month:02d}"


def _es_bono(l) -> bool:
    if l.tipo:
        return l.tipo in NO_PRODUCCION
    t = f"{l.categoria} {l.concepto}".lower()
    return "bono" in t


def _es_producto(l) -> bool:
    return l.tipo == "producto"


def resumen_mes(s: Session, mes: str) -> dict[int, dict]:
    """Por profesional: familias de servicios, productos, bonos vendidos y sesiones de bono del mes (con IVA)."""
    desde, hasta = rango(mes)
    return resumen_rango(s, desde, hasta)


def resumen_rango(s: Session, desde: date, hasta: date) -> dict[int, dict]:
    """Lo mismo que resumen_mes para cualquier tramo de fechas (por ejemplo, un día)."""
    por: dict[int, dict] = defaultdict(lambda: {"familias": defaultdict(lambda: [Decimal(0), CERO]),
                                                "productos": defaultdict(lambda: [Decimal(0), CERO]),
                                                "bonos": defaultdict(lambda: [Decimal(0), CERO]),
                                                "sesiones": defaultdict(lambda: [Decimal(0), CERO])})
    ventas = s.scalars(select(Venta).options(selectinload(Venta.lineas))
                       .where(Venta.fecha >= _inicio(desde), Venta.fecha < _inicio(hasta + timedelta(days=1)),
                              func.coalesce(Venta.origen, "") != "olivia"))
    for v in ventas:
        for l in v.lineas:
            if es_uva(l):
                continue  # UVA es del centro: no cuenta como venta ni producción de ninguna trabajadora
            if _es_bono(l):
                pid = v.cobrada_por_id or l.realizada_por_id
                if pid:
                    x = por[pid]["bonos"][l.concepto or "Bono"]
                    x[0] += 1
                    x[1] += l.total or CERO
                continue
            pid = l.realizada_por_id or v.cobrada_por_id
            if not pid:
                continue
            clave = por[pid]["productos" if _es_producto(l) else "familias"]
            x = clave[l.concepto if _es_producto(l) else (l.categoria or "Sin familia")]
            x[0] += l.cantidad or 1
            x[1] += l.total or CERO
    citas = s.scalars(select(Cita).options(selectinload(Cita.servicios)).join(EstadoCita, Cita.estado_id == EstadoCita.id)
                      .where(Cita.fecha.between(desde, hasta), func.lower(EstadoCita.nombre).like("%bonificad%"),
                             Cita.borrada_en_koibox.is_(False), Cita.profesional_id.is_not(None)))
    for c in citas:
        precio = c.precio if c.precio else sum((x.precio or CERO for x in c.servicios), CERO)
        nombre = c.servicios[0].nombre if c.servicios else "Sesión de bono"
        x = por[c.profesional_id]["sesiones"][nombre]
        x[0] += 1
        x[1] += precio or CERO
    return por


def _suma(d: dict) -> Decimal:
    return sum((v[1] for v in d.values()), CERO)


def produccion(d: dict | None) -> Decimal:
    return _suma(d["familias"]) + _suma(d["productos"]) + _suma(d["sesiones"]) if d else CERO


def ventas(d: dict | None) -> Decimal:
    return _suma(d["familias"]) + _suma(d["productos"]) + _suma(d["bonos"]) if d else CERO


def _lista(d: dict) -> list[dict]:
    return [{"uds": float(v[0]), "concepto": k, "importe": _r(v[1])}
            for k, v in sorted(d.items(), key=lambda kv: kv[1][1], reverse=True)]


# Tramos sobre lo vendido por la trabajadora (servicios + productos + bonos, con IVA) frente a su objetivo.
# Solo se aplica el más alto, y solo si el centro ha llegado a su gatillo del mes. Reglas pendientes de confirmar.
TRAMOS = ((Decimal("1.30"), Decimal("0.03")), (Decimal("1.20"), Decimal("0.02")),
          (Decimal("1.10"), Decimal("0.015")), (Decimal("1.05"), Decimal("0.01")))


def comision(ventas_ella: Decimal, ventas_centro: Decimal, n) -> dict | None:
    if not n or not n.objetivo_individual or not n.objetivo_centro:
        return None
    base, centro = n.objetivo_individual, n.objetivo_centro
    umbrales = [_r(base * m) for m, _p in reversed(TRAMOS)]
    r = {"objetivo_centro": _r(centro), "centro_vendio": _r(ventas_centro), "centro_llega": ventas_centro >= centro,
         "falta_centro": _r(max(centro - ventas_centro, CERO)), "objetivo": _r(base), "umbrales": umbrales,
         "vendio": _r(ventas_ella), "pct": 0, "importe": 0.0, "falta_umbral": None}
    tramo = next((p for m, p in TRAMOS if ventas_ella >= base * m), None)
    if tramo and r["centro_llega"]:
        r["pct"] = float(tramo * 100)
        r["importe"] = _r(ventas_ella * tramo)
    elif not tramo:
        r["falta_umbral"] = _r(base * TRAMOS[-1][0] - ventas_ella)
    return r


def informe(s: Session, prof: Profesional, mes: str) -> dict:
    cuerpo = resumen_mes(s, mes)
    d = cuerpo.get(prof.id)
    prod = produccion(d)
    centro = sum((produccion(x) for x in cuerpo.values()), CERO)
    activas = sum(1 for x in cuerpo.values() if produccion(x) > 0)
    anterior = produccion(resumen_mes(s, mes_anterior(mes)).get(prof.id))
    previos = [produccion(resumen_mes(s, mes_anterior(mes, i)).get(prof.id)) for i in range(1, 7)]
    media = sum(previos, CERO) / 6
    n = s.scalar(select(NominaMes).where(NominaMes.profesional_id == prof.id, NominaMes.mes == mes))
    sin_iva = prod / IVA
    coste = (n.bruto + n.ss_empresa + n.gastos_centro + n.comision) if n else CERO
    prod_productos = _suma(d["productos"]) if d else CERO
    vts = ventas(d)
    vcentro = sum((ventas(x) for x in cuerpo.values()), CERO)
    pct = lambda a, b: round(float((a - b) / b * 100), 1) if b else None
    return {
        "profesional": prof.nombre, "mes": mes,
        "produccion": _r(prod), "sin_iva": _r(sin_iva), "anterior": _r(anterior), "vs_anterior": pct(prod, anterior),
        "media_6m": _r(media), "vs_media": pct(prod, media),
        "centro": _r(centro), "peso_centro": round(float(prod / centro * 100), 1) if centro else None,
        "peso_equitativo": round(100 / activas, 1) if activas else None, "activas": activas,
        "rentabilidad": None if not n else {
            "bruto": _r(n.bruto), "ss_empresa": _r(n.ss_empresa), "gastos_centro": _r(n.gastos_centro), "comision": _r(n.comision),
            "coste": _r(coste), "margen": _r(sin_iva - coste), "roi": round(float(sin_iva / coste), 2) if coste else None,
            "jornada_horas": n.jornada_horas},
        "comision": comision(vts, vcentro, n), "ventas": _r(vts), "producto_pct": round(float(prod_productos / vts * 100), 1) if vts else None,
        "familias": _lista(d["familias"]) if d else [], "productos": _lista(d["productos"]) if d else [],
        "bonos": _lista(d["bonos"]) if d else [], "sesiones": _lista(d["sesiones"]) if d else [],
        "tot": {"familias": _r(_suma(d["familias"])) if d else 0, "productos": _r(prod_productos),
                "bonos": _r(_suma(d["bonos"])) if d else 0, "sesiones": _r(_suma(d["sesiones"])) if d else 0},
    }
