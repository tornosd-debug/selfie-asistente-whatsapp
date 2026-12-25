"""Estadísticas como las de Koibox, con los datos que ya tiene OlivIA (ventas importadas y citas copiadas):
facturación por mes, por forma de pago, por profesional y por familia; servicios más hechos; citas por
estado; clientas nuevas. Y dos listas de marketing de Koibox: clientas perdidas y cumpleaños.

Solo para administración (cifras económicas del centro). El informe mensual por trabajadora, con las
reglas de comisiones de david (venta frente a producción, sesiones de bono…), va aparte en la fase 3b.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .activas import ids_no_activas, solo_activas
from .api import Quien, sesion, solo_admin, permiso
from .modelos import Cita, Clienta, FacturacionMensual, Profesional, Venta
from .nuevas import es_de_olivia
from .uva import UVA, es_uva  # noqa: F401  (se reexportan)

YA_NO = "Ya no trabajan"

router = APIRouter(prefix="/api/v1", tags=["estadisticas"])
ZONA = ZoneInfo("Europe/Madrid")


def _rango(desde: date, hasta: date) -> tuple[datetime, datetime]:
    if hasta < desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    if (hasta - desde).days > 3 * 366:
        raise HTTPException(400, "Como mucho tres años de una vez")
    return datetime.combine(desde, time.min, ZONA), datetime.combine(hasta + timedelta(days=1), time.min, ZONA)


def _local(m: datetime) -> datetime:
    return (m if m.tzinfo else m.replace(tzinfo=ZoneInfo("UTC"))).astimezone(ZONA)


def _r(x: float) -> float:
    return round(x, 2)


def _importe(total, base, impuestos, con_iva: bool) -> float:
    """Con IVA, el total. Sin IVA, la base imponible (o total − IVA si la base no vino en la importación)."""
    total = float(total or 0)
    if con_iva:
        return total
    if base:
        return float(base)
    return total - float(impuestos or 0)


def _cifras(s: Session, desde: date, hasta: date, con_iva: bool = True) -> dict:
    ini, fin = _rango(desde, hasta)
    imp = lambda v: _importe(v.total, v.subtotal, v.impuestos, con_iva)  # noqa: E731
    imp_linea = lambda x: _importe(x.total, x.subtotal, x.cuota, con_iva)  # noqa: E731
    ventas = list(s.scalars(select(Venta).options(selectinload(Venta.lineas), selectinload(Venta.cobrada_por))
                            .where(Venta.fecha >= ini, Venta.fecha < fin, es_de_olivia(Venta.origen))))
    total = sum(imp(v) for v in ventas)
    tickets = [v for v in ventas if not v.ticket.upper().startswith("R")]
    devoluciones = sum(imp(v) for v in ventas if v.ticket.upper().startswith("R"))
    por_mes: dict[str, float] = defaultdict(float)
    por_pago: dict[str, float] = defaultdict(float)
    cobradas: dict[str, dict] = defaultdict(lambda: {"tickets": 0, "importe": 0.0})
    for v in ventas:
        por_mes[_local(v.fecha).strftime("%Y-%m")] += imp(v)
        por_pago[(v.forma_pago or "Sin indicar").strip() or "Sin indicar"] += imp(v)
        quien = (v.cobrada_por.nombre if (v.cobrada_por.activa or v.cobrada_por.nombre == UVA) else YA_NO) if v.cobrada_por else "Sin indicar"
        cobradas[quien]["tickets"] += 1
        cobradas[quien]["importe"] += imp(v)

    # Quien ya no trabaja en el centro va junta en «Ya no trabajan», para que los totales sigan cuadrando
    profesionales = {pid: (nombre if (activa or nombre == UVA) else YA_NO)
                     for pid, nombre, activa in s.execute(select(Profesional.id, Profesional.nombre, Profesional.activa))}
    hechas: dict[str, dict] = defaultdict(lambda: {"importe": 0.0, "servicios": 0})
    familias: dict[str, float] = defaultdict(float)
    servicios = Counter()
    importe_servicio: dict[str, float] = defaultdict(float)
    for v in ventas:
        for linea in v.lineas:
            quien = UVA if es_uva(linea) else profesionales.get(linea.realizada_por_id, "Sin indicar")
            hechas[quien]["importe"] += imp_linea(linea)
            familias[linea.categoria or "Sin categoría"] += imp_linea(linea)
            if linea.servicio_id:
                hechas[quien]["servicios"] += int(linea.cantidad or 1)
                servicios[linea.concepto] += int(linea.cantidad or 1)
                importe_servicio[linea.concepto] += imp_linea(linea)

    citas = list(s.scalars(select(Cita).options(selectinload(Cita.estado))
                           .where(Cita.fecha >= desde, Cita.fecha <= hasta, Cita.borrada_en_koibox.is_(False),
                                  es_de_olivia(Cita.origen))))
    por_estado = Counter((c.estado.nombre if c.estado else "Sin estado") for c in citas)

    # Clientas nuevas: su primera venta (de todo lo importado) cae en el periodo
    primeras = s.execute(select(Venta.clienta_id, func.min(Venta.fecha))
                         .where(Venta.clienta_id.is_not(None), es_de_olivia(Venta.origen))
                         .group_by(Venta.clienta_id)).all()
    nuevas = sum(1 for _, primera in primeras if primera is not None and ini <= _local(primera) < fin)
    atendidas = len({v.clienta_id for v in tickets if v.clienta_id})

    def importes(d: dict[str, float]) -> list[dict]:
        return [{"nombre": k, "importe": _r(x)} for k, x in sorted(d.items(), key=lambda kv: -kv[1])]

    def detalle(d: dict[str, dict]) -> list[dict]:
        return [{"nombre": k, **{c: (_r(x) if isinstance(x, float) else x) for c, x in v.items()}}
                for k, v in sorted(d.items(), key=lambda kv: -kv[1]["importe"])]

    return {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(), "con_iva": con_iva,
        # Ventas de la copia JSON: el importe de cada línea es un reparto del ticket por precio de catálogo
        "importes_por_linea_estimados": any(v.origen in ("koibox_json", "koibox_api") for v in ventas),
        "facturacion": _r(total), "devoluciones": _r(devoluciones), "tickets": len(tickets),
        "ticket_medio": _r(total / len(tickets)) if tickets else 0, "clientas_atendidas": atendidas,
        "clientas_nuevas": nuevas,
        "por_mes": [{"mes": k, "importe": _r(por_mes[k])} for k in sorted(por_mes)],
        "por_forma_pago": importes(por_pago), "cobrado_por": detalle(cobradas),
        "hecho_por": detalle(hechas), "por_familia": importes(familias),
        "servicios_top": [{"nombre": k, "veces": n, "importe": _r(importe_servicio[k])}
                          for k, n in servicios.most_common(15)],
        "citas": {"total": len(citas), "por_estado": [{"estado": k, "citas": n} for k, n in por_estado.most_common()]},
    }


@router.get("/estadisticas")
def estadisticas(desde: date | None = None, hasta: date | None = None, comparar: bool = True, con_iva: bool = True,
                 _: Quien = Depends(permiso("cifras")), s: Session = Depends(sesion)) -> dict:
    """Por defecto, el mes en curso. Con `comparar`, el mismo periodo del año anterior al lado."""
    hoy = date.today()
    desde = desde or hoy.replace(day=1)
    hasta = hasta or hoy
    datos = _cifras(s, desde, hasta, con_iva)
    if comparar:
        def un_anio_antes(d: date) -> date:
            try:
                return d.replace(year=d.year - 1)
            except ValueError:  # 29 de febrero
                return d.replace(year=d.year - 1, day=28)
        a = _cifras(s, un_anio_antes(desde), un_anio_antes(hasta), con_iva)
        datos["anio_anterior"] = {k: a[k] for k in ("desde", "hasta", "facturacion", "tickets", "ticket_medio",
                                                    "clientas_atendidas", "clientas_nuevas")}
    return datos


# Facturación mensual de todo el histórico: serie de Flowww/«Facturaciones anuales» hasta dic-2023 y, desde ene-2024,
# las ventas de OlivIA/Koibox. IVA incluido. Ajustes pedidos por david (2026-12-25), por bonos metidos a mano que
# duplicaban ventas: jun-2023 sin los bonos vendidos (8.634,50 €) y ene-2024 sin 215 tickets de bonos creados entre el
# 30-dic-2023 y el 2-ene-2024 (25.460,25 €).
AJUSTES_HISTORICO = {"2023-06": -8634.50, "2024-01": -25460.25}
PRIMER_MES_VENTAS = "2024-01"


@router.get("/estadisticas/mensual")
def facturacion_mensual(_: Quien = Depends(permiso("cifras")), s: Session = Depends(sesion)) -> dict:
    serie: dict[str, float] = {}
    for f in s.scalars(select(FacturacionMensual).order_by(FacturacionMensual.fiscal)):  # la fiscal solo rellena huecos
        if f.importe is not None and f.importe != 0:
            serie.setdefault(f"{f.anio}-{f.mes:02d}", float(f.importe))
    ventas: dict[str, float] = defaultdict(float)
    for fecha, total in s.execute(select(Venta.fecha, Venta.total).where(es_de_olivia(Venta.origen))):
        ventas[_local(fecha).strftime("%Y-%m")] += float(total or 0)
    meses = {m: v for m, v in serie.items() if m < PRIMER_MES_VENTAS}
    meses.update({m: v for m, v in ventas.items() if m >= PRIMER_MES_VENTAS})
    ajustados = []
    for m, ajuste in AJUSTES_HISTORICO.items():
        if m in meses:
            meses[m] += ajuste
            ajustados.append({"mes": m, "ajuste": ajuste})
    anios: dict[str, list] = {}
    for m, v in sorted(meses.items()):
        a, n = m.split("-")
        anios.setdefault(a, [None] * 12)[int(n) - 1] = _r(v)
    hoy = date.today().strftime("%Y-%m")
    return {"anios": [{"anio": int(a), "meses": v, "total": _r(sum(x or 0 for x in v))} for a, v in anios.items()],
            "mes_en_curso": hoy, "ajustados": ajustados}


@router.get("/marketing/clientas-perdidas")
def clientas_perdidas(meses: int = Query(default=6, ge=2, le=36), minimo_visitas: int = Query(default=2, ge=1, le=50),
                      limite: int = Query(default=300, ge=1, le=2000), _: Quien = Depends(permiso("marketing")),
                      s: Session = Depends(sesion)) -> dict:
    """Clientas que venían (al menos `minimo_visitas` tickets) y llevan `meses` sin volver. Solo la lista:
    OlivIA no les escribe; una campaña la aprueba david (fase 6)."""
    limite_fecha = datetime.combine(date.today() - timedelta(days=round(meses * 30.4)), time.min, ZONA)
    filas = s.execute(select(Venta.clienta_id, func.max(Venta.fecha), func.count(Venta.id), func.sum(Venta.total))
                      .where(Venta.clienta_id.is_not(None), es_de_olivia(Venta.origen)).group_by(Venta.clienta_id)
                      .having(func.count(Venta.id) >= minimo_visitas)).all()
    apartadas = ids_no_activas(s)  # las no activas no se cuentan ni salen
    perdidas = [(cid, _local(ultima), n, float(t or 0)) for cid, ultima, n, t in filas
                if ultima is not None and _local(ultima) < limite_fecha and cid not in apartadas]
    perdidas.sort(key=lambda f: -f[3])
    ids = [f[0] for f in perdidas[:limite]]
    clientas = {c.id: c for c in s.scalars(select(Clienta).where(Clienta.id.in_(ids)))} if ids else {}
    return {"total": len(perdidas), "clientas": [
        {"id": cid, "nombre": clientas[cid].etiqueta, "movil": clientas[cid].movil,
         "acepta_publicidad": bool(clientas[cid].acepta_sms or clientas[cid].acepta_email),
         "ultima_visita": ultima.date().isoformat(), "visitas": n, "gastado": _r(t)}
        for cid, ultima, n, t in perdidas[:limite] if cid in clientas]}


@router.get("/marketing/cumpleanos")
def cumpleanos(mes: int | None = Query(default=None, ge=1, le=12), _: Quien = Depends(permiso("marketing")),
               s: Session = Depends(sesion)) -> list[dict]:
    mes = mes or date.today().month
    lista = [c for c in s.scalars(solo_activas(select(Clienta).where(Clienta.fecha_nacimiento.is_not(None),
                                                                      Clienta.unida_a_id.is_(None))))
             if c.fecha_nacimiento.month == mes]
    lista.sort(key=lambda c: c.fecha_nacimiento.day)
    return [{"id": c.id, "nombre": c.etiqueta, "dia": c.fecha_nacimiento.day, "movil": c.movil,
             "acepta_publicidad": bool(c.acepta_sms or c.acepta_email),
             "ultima_visita": c.fecha_ultima_cita or None} for c in lista]
