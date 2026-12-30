"""Panel de Caja: solo lo que pasa en la caja, sin gastos ni beneficio (eso vive en Configuración › Control).

Un día de caja de un vistazo: lo cobrado, tickets y ticket medio, por forma de pago, ingresos y extracciones, el
efectivo que debería haber y el arqueo, y cómo va frente a la semana pasada, los mismos días de las últimas semanas y
el mes anterior. Las ventas internas de OlivIA («No es ticket») no cuentan, igual que en el resto de Caja.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import Quien, quien, sesion, permiso
from .caja import CERO, ZONA, _caja_propia, _cierres_hasta, _cuentas, _dia, _e, _inicial, _inicio, _movimientos, _olivia, _pagos_proveedor
from .modelos import CierreCaja, Venta

router = APIRouter(prefix="/api/v1", tags=["caja"])
DIAS_SERIE = 14


def _por_dia(s: Session, desde: date, hasta: date) -> dict[date, dict]:
    """Por día: lo cobrado (suma de tickets), tickets de venta (sin devoluciones), devoluciones y deuda generada."""
    dias: dict[date, dict] = defaultdict(lambda: {"caja": CERO, "tickets": 0, "devoluciones": 0, "deuda": CERO})
    for fecha, total, deuda, ticket in s.execute(select(Venta.fecha, Venta.total, Venta.deuda, Venta.ticket).where(
            Venta.fecha >= _inicio(desde), Venta.fecha < _inicio(hasta + timedelta(days=1)),
            func.coalesce(Venta.origen, "") != "olivia")):
        d = dias[_dia(fecha)]
        d["caja"] += total or CERO
        d["deuda"] += deuda or CERO
        if (total or CERO) < 0 or str(ticket).startswith("R-"):
            d["devoluciones"] += 1
        else:
            d["tickets"] += 1
    return dias


def _dif(actual: Decimal, antes: Decimal) -> float | None:
    return round(float((actual - antes) / antes * 100), 1) if antes else None


def _suma(dias: dict, desde: date, hasta: date) -> tuple[Decimal, int]:
    caja, tickets, d = CERO, 0, desde
    while d <= hasta:
        if d in dias:
            caja, tickets = caja + dias[d]["caja"], tickets + dias[d]["tickets"]
        d += timedelta(days=1)
    return caja, tickets


@router.get("/caja/panel", dependencies=[Depends(permiso("caja_ver"))])
def panel(fecha: date | None = None, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    hoy = datetime.now(ZONA).date()
    fecha = fecha or hoy
    primero_mes_ant = (fecha.replace(day=1) - timedelta(days=1)).replace(day=1)
    dias = _por_dia(s, min(primero_mes_ant, fecha - timedelta(days=35)), fecha)
    dia = dias.get(fecha, {"caja": CERO, "tickets": 0, "devoluciones": 0, "deuda": CERO})
    tickets = dia["tickets"]

    movs = _movimientos(s, fecha, fecha)
    cierres = _cierres_hasta(s, fecha)
    c = _cuentas(movs, _inicial(fecha, cierres), _pagos_proveedor(s, fecha, fecha).get(fecha, CERO), _caja_propia(s))
    formas: dict[str, Decimal] = defaultdict(lambda: CERO)
    for f, v in c["ventas_por_forma"].items():
        formas[f] += v
    for f, v in c["abonos_por_forma"].items():
        formas[f] += v
    total_formas = sum((v for v in formas.values() if v > 0), CERO)
    lista_formas = [{"forma": f, "importe": _e(v), "pct": round(float(v / total_formas * 100)) if total_formas and v > 0 else 0}
                    for f, v in sorted(formas.items(), key=lambda x: -x[1]) if v]
    cierre = next((x for x in cierres if x.fecha == fecha), None)

    # Comparaciones
    pasada = fecha - timedelta(days=7)
    mismos = [fecha - timedelta(days=7 * i) for i in range(1, 9)]
    con_ventas = [(d, dias[d]) for d in mismos if d in dias and dias[d]["caja"] > 0][:4]
    media = sum((x["caja"] for _, x in con_ventas), CERO) / len(con_ventas) if con_ventas else None
    ini_sem = fecha - timedelta(days=fecha.weekday())
    sem, sem_t = _suma(dias, ini_sem, fecha)
    sem_ant, sem_ant_t = _suma(dias, ini_sem - timedelta(days=7), fecha - timedelta(days=7))
    ini_mes = fecha.replace(day=1)
    mes, mes_t = _suma(dias, ini_mes, fecha)
    corte = primero_mes_ant.replace(day=min(fecha.day, calendar.monthrange(primero_mes_ant.year, primero_mes_ant.month)[1]))
    mes_ant, mes_ant_t = _suma(dias, primero_mes_ant, corte)

    serie = [{"fecha": (fecha - timedelta(days=i)).isoformat(),
              "caja": _e(dias[fecha - timedelta(days=i)]["caja"]) if (fecha - timedelta(days=i)) in dias else 0.0,
              "tickets": dias[fecha - timedelta(days=i)]["tickets"] if (fecha - timedelta(days=i)) in dias else 0}
             for i in reversed(range(DIAS_SERIE))]

    desde30 = fecha - timedelta(days=29)
    recientes = [x for x in cierres if x.fecha >= desde30]
    con_desc = [x for x in recientes if x.descuadre]
    return {
        "fecha": fecha.isoformat(), "caja": _e(dia["caja"]), "tickets": tickets,
        "ticket_medio": _e(dia["caja"] / tickets) if tickets else None, "devoluciones": dia["devoluciones"],
        "deuda_generada": _e(dia["deuda"]), "formas": lista_formas,
        "abonos_total": _e(c["abonos"]), "ingresos": _e(c["ingresos"]), "extracciones": _e(c["extracciones"]),
        "olivia": _olivia(movs), "pagos_proveedor": _e(c["pagos_proveedor"]), "caja_inicial": _e(c["apertura"]), "efectivo_en_caja": _e(c["efectivo_en_caja"]),
        "arqueo": {"cerrado": cierre is not None, "descuadre": _e(cierre.descuadre) if cierre else None,
                   "efectivo_real": _e(cierre.efectivo_real) if cierre else None,
                   "retirada": _e(cierre.retirada or 0) if cierre else None},
        "comparacion": {
            "semana_pasada": {"fecha": pasada.isoformat(), "caja": _e(dias[pasada]["caja"]) if pasada in dias else 0.0,
                              "dif_pct": _dif(dia["caja"], dias[pasada]["caja"]) if pasada in dias else None},
            "media_mismos_dias": {"caja": _e(media) if media is not None else None, "semanas": len(con_ventas),
                                  "dif_pct": _dif(dia["caja"], media) if media else None},
            "semana": {"caja": _e(sem), "tickets": sem_t, "anterior": _e(sem_ant), "dif_pct": _dif(sem, sem_ant)},
            "mes": {"caja": _e(mes), "tickets": mes_t, "anterior": _e(mes_ant), "dif_pct": _dif(mes, mes_ant),
                    "ticket_medio": _e(mes / mes_t) if mes_t else None,
                    "ticket_medio_anterior": _e(mes_ant / mes_ant_t) if mes_ant_t else None}},
        "serie": serie,
        "descuadres_30d": {"cierres": len(recientes), "con_descuadre": len(con_desc),
                           "suma": _e(sum((x.descuadre for x in con_desc), CERO))},
    }
