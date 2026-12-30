"""Caja como en Koibox: días de caja, resumen del día, ingresos y extracciones, arqueo/cierre con contador de
billetes, buscar ventas y buscar movimientos.

Lo de Koibox llega con la copia de cada 15 min (solo lectura). Lo que se apunta aquí (ingresos, extracciones,
cierres) es un registro interno de OlivIA: no cambia nada en Koibox y sale marcado «OlivIA», aparte de los
totales de Koibox, igual que las ventas de OlivIA («No es ticket»). El ticket, la factura, el envío por email y
la venta rectificativa siguen en Koibox hasta que OlivIA cobre con Verifactu (fase 4).

En las ventas que vienen de Koibox (API o JSON) el importe de cada línea es un reparto estimado del total del
ticket: los filtros miran el total del ticket, el concepto o el servicio, nunca el importe de una línea.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, quien, sesion, solo_admin, permiso
from .estadisticas import UVA, es_uva
from .modelos import CierreCaja, Clienta, LineaVenta, MovimientoCaja, Venta

router = APIRouter(prefix="/api/v1", tags=["caja"])
ZONA = ZoneInfo("Europe/Madrid")
POR_PAGINA = 50
CERO = Decimal("0")
FORMAS = ("Efectivo", "Transferencia", "Financiera", "Tarjeta", "Paypal", "Vales", "Bizum", "Online")
BILLETES = ("0.01", "0.02", "0.05", "0.1", "0.2", "0.5", "1", "2", "5", "10", "20", "50", "100", "200", "500")
ESTIMADOS = ("koibox_json", "koibox_api")
# Ventas y movimientos de tickets propios de OlivIA (tickets.py): a diferencia de los «olivia» (registro interno),
# estos SÍ cuentan en Caja, Estadísticas e ingresos, porque son el cobro real.
ORIGEN_TICKET = "olivia-ticket"
ORIGEN_PROVEEDOR = "proveedor"  # pago en efectivo de una factura de proveedor desde la caja del día (se ve en Control)


def _inicio(d: date) -> datetime:
    return datetime.combine(d, time.min, ZONA)


def _dia(m: datetime) -> date:
    return m.astimezone(ZONA).date() if m.tzinfo else m.date()


def _forma(texto: str) -> str:
    """Nombre de la forma de pago como en el resumen de Koibox (Efectivo, Tarjeta, Bizum...)."""
    t = (texto or "").strip().lower()
    for f in FORMAS:
        if t.startswith(f.lower()):
            return f
    if "regalo" in t:
        return "Tarjeta Regalo"
    return texto.strip().capitalize() or "Sin forma de pago"


def _e(valor) -> float:
    return float(Decimal(valor or 0).quantize(Decimal("0.01")))


def _movimientos(s: Session, desde: date, hasta: date) -> list[MovimientoCaja]:
    """Los movimientos que se ven en Caja. Los pagos a proveedores (origen «proveedor») se ven en Control, no aquí."""
    return list(s.scalars(select(MovimientoCaja)
                          .where(MovimientoCaja.fecha >= _inicio(desde), MovimientoCaja.fecha < _inicio(hasta + timedelta(days=1)),
                                 MovimientoCaja.origen != ORIGEN_PROVEEDOR)
                          .order_by(MovimientoCaja.fecha, MovimientoCaja.id)))


def _pagos_proveedor(s: Session, desde: date, hasta: date) -> dict[date, Decimal]:
    """Efectivo pagado a proveedores desde la caja del día, por día: no sale como línea en Caja pero el efectivo que
    debería haber lo descuenta (si no, el arqueo saldría descuadrado)."""
    suma: dict[date, Decimal] = defaultdict(lambda: CERO)
    for m in s.scalars(select(MovimientoCaja).where(MovimientoCaja.origen == ORIGEN_PROVEEDOR, MovimientoCaja.tipo == "extraccion",
                                                    MovimientoCaja.fecha >= _inicio(desde),
                                                    MovimientoCaja.fecha < _inicio(hasta + timedelta(days=1)))):
        suma[_dia(m.fecha)] += abs(m.importe or CERO)
    return suma


def _caja_propia(s: Session) -> bool:
    """¿OlivIA lleva la caja de verdad (tickets propios encendidos)? Entonces sus ingresos y extracciones cuentan en el
    efectivo; mientras se cobre en Koibox son solo un apunte interno (Koibox ya trae los suyos)."""
    from .tickets import activo  # import tardío: tickets usa este módulo
    return activo(s)


def _cuentas(movs: list[MovimientoCaja], inicial: tuple[Decimal, str] | None = None, pagos_proveedor: Decimal = CERO,
             caja_propia: bool = False) -> dict:
    """Las cifras de un día a partir de sus movimientos de Koibox (los de OlivIA van aparte). Si Koibox no
    trae apertura (su API no la da), la caja inicial es `inicial`: la escrita a mano o la del cierre anterior."""
    c = {"apertura": CERO, "ventas": CERO, "ventas_por_forma": defaultdict(lambda: CERO),
         "abonos": CERO, "abonos_por_forma": defaultdict(lambda: CERO), "ingresos": CERO, "extracciones": CERO}
    for m in movs:
        propio = caja_propia and m.origen == "olivia" and m.tipo in ("ingreso", "extraccion")
        if m.origen not in ("koibox", ORIGEN_TICKET) and not propio:
            continue
        imp, forma = m.importe or CERO, _forma(m.forma_pago)
        if m.tipo == "apertura":
            c["apertura"] += imp
        elif m.tipo == "venta":
            c["ventas"] += imp
            c["ventas_por_forma"][forma] += imp
        elif m.tipo == "deuda":
            c["abonos"] += imp
            c["abonos_por_forma"][forma] += imp
        elif m.tipo == "ingreso":
            c["ingresos"] += abs(imp)
        elif m.tipo == "extraccion":
            c["extracciones"] += abs(imp)
    c["inicial_origen"] = "koibox" if c["apertura"] else "sin dato"
    if not c["apertura"] and inicial is not None:
        c["apertura"], c["inicial_origen"] = inicial
    c["pagos_proveedor"] = pagos_proveedor
    c["efectivo_en_caja"] = (c["apertura"] + c["ventas_por_forma"]["Efectivo"] + c["abonos_por_forma"]["Efectivo"]
                             + c["ingresos"] - c["extracciones"] - pagos_proveedor)
    c["tarjeta"] = c["ventas_por_forma"]["Tarjeta"] + c["abonos_por_forma"]["Tarjeta"]
    return c


def _olivia(movs: list[MovimientoCaja]) -> dict:
    ing = sum((abs(m.importe) for m in movs if m.origen == "olivia" and m.tipo == "ingreso"), CERO)
    ext = sum((abs(m.importe) for m in movs if m.origen == "olivia" and m.tipo == "extraccion"), CERO)
    return {"ingresos": _e(ing), "extracciones": _e(ext)}


def _inicial(fecha: date, cierres: list[CierreCaja]) -> tuple[Decimal, str] | None:
    """Caja inicial de un día sin apertura de Koibox: la escrita a mano en su arqueo o, si no, la «caja
    siguiente jornada» del último cierre anterior hecho en OlivIA. `cierres` va ordenado por fecha."""
    for c in cierres:
        if c.fecha == fecha and c.caja_inicial is not None:
            return c.caja_inicial, "a mano"
    anteriores = [c for c in cierres if c.fecha < fecha]
    if anteriores:
        return anteriores[-1].siguiente_jornada or CERO, "cierre anterior"
    return None


def _ventas_por_dia(s: Session, desde: date, hasta: date) -> dict[date, Decimal]:
    """Columna «Caja» de Koibox: la suma de los tickets del día (cobrados o no), sin las ventas de OlivIA."""
    suma: dict[date, Decimal] = defaultdict(lambda: CERO)
    for fecha, total in s.execute(select(Venta.fecha, Venta.total)
                                  .where(Venta.fecha >= _inicio(desde), Venta.fecha < _inicio(hasta + timedelta(days=1)),
                                         func.coalesce(Venta.origen, "") != "olivia")):
        suma[_dia(fecha)] += total or CERO
    return suma


def _cierres_hasta(s: Session, hasta: date) -> list[CierreCaja]:
    return list(s.scalars(select(CierreCaja).where(CierreCaja.fecha <= hasta).order_by(CierreCaja.fecha)))


# --- Días de caja ----------------------------------------------------------------------

@router.get("/caja/dias", dependencies=[Depends(permiso("caja_ver"))])
def dias(desde: date | None = None, hasta: date | None = None, s: Session = Depends(sesion),
         _: Quien = Depends(quien)) -> dict:
    hoy = datetime.now(ZONA).date()
    hasta = hasta or hoy
    desde = desde or hasta - timedelta(days=30)
    if (hasta - desde).days > 400:
        raise HTTPException(422, "Como mucho, un año de cajas cada vez")
    por_dia: dict[date, list[MovimientoCaja]] = defaultdict(list)
    for m in _movimientos(s, desde, hasta):
        por_dia[_dia(m.fecha)].append(m)
    todos = _cierres_hasta(s, hasta)
    cierres = {c.fecha: c for c in todos if c.fecha >= desde}
    tickets = _ventas_por_dia(s, desde, hasta)
    pagos = _pagos_proveedor(s, desde, hasta)
    propia = _caja_propia(s)
    filas = []
    for d in sorted(set(por_dia) | set(cierres) | set(tickets) | set(pagos), reverse=True):
        c = _cuentas(por_dia.get(d, []), _inicial(d, todos), pagos.get(d, CERO), propia)
        cierre = cierres.get(d)
        filas.append({
            "fecha": d.isoformat(), "apertura": _e(c["apertura"]), "apertura_origen": c["inicial_origen"], "caja": _e(tickets.get(d, CERO)),
            "abonos_efectivo": _e(c["abonos_por_forma"]["Efectivo"]), "abonos": _e(c["abonos"]),
            "ingresos": _e(c["ingresos"]), "extracciones": _e(c["extracciones"]),
            "efectivo": _e(c["ventas_por_forma"]["Efectivo"]), "tarjeta": _e(c["ventas_por_forma"]["Tarjeta"]),
            "efectivo_en_caja": _e(c["efectivo_en_caja"]),
            "descuadre": _e(cierre.descuadre) if cierre else None, "cerrada_en_olivia": cierre is not None,
            "olivia": _olivia(por_dia.get(d, [])),
        })
    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "dias": filas}


@router.get("/caja/dias/exportar")
def exportar_dias(desde: date | None = None, hasta: date | None = None, s: Session = Depends(sesion),
                  q: Quien = Depends(permiso("cifras"))) -> StreamingResponse:
    datos = dias(desde, hasta, s, q)
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";")
    w.writerow(["Fecha", "Caja inicial", "Caja (ventas)", "Efectivo", "Tarjeta", "Abonos efectivo", "Abonos",
                "Ingresos", "Extracciones", "Efectivo en caja", "Descuadre (cierre OlivIA)"])
    for f in datos["dias"]:
        w.writerow([f["fecha"]] + [str(f[k]).replace(".", ",") if f[k] is not None else "" for k in
                                   ("apertura", "caja", "efectivo", "tarjeta", "abonos_efectivo", "abonos", "ingresos",
                                    "extracciones", "efectivo_en_caja", "descuadre")])
    return StreamingResponse(iter(["\ufeff" + salida.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="cajas-{datos["hasta"]}.csv"'})


# --- Resumen de un día ------------------------------------------------------------------

def _mov(m: MovimientoCaja) -> dict:
    return {"id": m.id, "hora": m.fecha.astimezone(ZONA).strftime("%H:%M") if m.fecha.tzinfo else m.fecha.strftime("%H:%M"),
            "fecha": _dia(m.fecha).isoformat(), "tipo": m.tipo, "descripcion": m.descripcion, "importe": _e(m.importe),
            "forma_pago": m.forma_pago, "empleado": m.nombre_empleado, "venta_id": m.venta_id,
            "importe_venta": _e(m.venta.total) if m.venta else None,
            "impuestos_venta": _e(m.venta.impuestos) if m.venta else None,
            "de_olivia": m.origen == "olivia"}


@router.get("/caja/dia/{fecha}", dependencies=[Depends(permiso("caja_ver"))])
def resumen_dia(fecha: date, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    from .caja2 import traspaso_neto
    movs = _movimientos(s, fecha, fecha)
    c = _cuentas(movs, _inicial(fecha, _cierres_hasta(s, fecha)), _pagos_proveedor(s, fecha, fecha).get(fecha, CERO), _caja_propia(s))
    ventas = list(s.scalars(select(Venta).options(selectinload(Venta.lineas).selectinload(LineaVenta.realizada_por))
                            .where(Venta.fecha >= _inicio(fecha), Venta.fecha < _inicio(fecha + timedelta(days=1)),
                                   func.coalesce(Venta.origen, "") != "olivia")))
    empleados: dict[str, dict] = {}
    estimado = False
    for v in ventas:
        estimado = estimado or v.origen in ESTIMADOS
        for l in v.lineas:
            nombre = UVA if es_uva(l) else (l.realizada_por.nombre if l.realizada_por else "Sin empleado")
            e = empleados.setdefault(nombre, {"empleado": nombre, "ventas": CERO, "conceptos": 0})
            e["ventas"] += l.total or CERO
            e["conceptos"] += 1
    cierre = s.scalar(select(CierreCaja).where(CierreCaja.fecha == fecha))
    formas_ventas = {f: _e(c["ventas_por_forma"].get(f, CERO)) for f in FORMAS}
    formas_abonos = {f: _e(c["abonos_por_forma"].get(f, CERO)) for f in FORMAS + ("Tarjeta Regalo",)}
    for f, v in c["ventas_por_forma"].items():
        formas_ventas.setdefault(f, _e(v))
    return {
        "fecha": fecha.isoformat(), "caja_del_dia": _e(sum((v.total or CERO for v in ventas), CERO)), "efectivo_en_caja": _e(c["efectivo_en_caja"]),
        "movimientos": [_mov(m) for m in movs],
        "ventas_por_forma": formas_ventas, "deudas_generadas": _e(sum((v.deuda or CERO for v in ventas), CERO)),
        "abonos_por_forma": formas_abonos, "abonos_total": _e(c["abonos"]),
        "empleados": sorted(({**e, "ventas": _e(e["ventas"])} for e in empleados.values()),
                            key=lambda e: -e["ventas"]),
        "empleados_estimado": estimado,
        "arqueo": {"caja_inicial": _e(c["apertura"]), "caja_inicial_origen": c["inicial_origen"], "importe_tickets": _e(c["ventas_por_forma"]["Efectivo"]),
                   "importe_abonos": _e(c["abonos_por_forma"]["Efectivo"]), "ingresos": _e(c["ingresos"]),
                   "extracciones": _e(c["extracciones"]), "pagos_proveedor": _e(c["pagos_proveedor"]), "efectivo_teorico": _e(c["efectivo_en_caja"]),
                   "tarjeta_teorica": _e(c["tarjeta"]), "traspaso_caja2": _e(traspaso_neto(s, fecha))},
        "cierre": _cierre(cierre) if cierre else None,
        "olivia": _olivia(movs),
    }


# --- Ingresos y extracciones de OlivIA ----------------------------------------------------

class MovimientoNuevo(BaseModel):
    tipo: str = Field(pattern="^(ingreso|extraccion)$")
    fecha: date | None = None
    descripcion: str = Field("", max_length=300)
    importe: Decimal = Field(gt=0, le=100000)


@router.post("/caja/movimientos", status_code=201, dependencies=[Depends(permiso("caja"))])
def nuevo_movimiento(datos: MovimientoNuevo, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    hoy = datetime.now(ZONA)
    d = datos.fecha or hoy.date()
    cuando = datetime.combine(d, hoy.time(), ZONA) if d == hoy.date() else datetime.combine(d, time(12), ZONA)
    m = MovimientoCaja(fecha=cuando, tipo=datos.tipo, origen="olivia", importe=datos.importe.quantize(Decimal("0.01")),
                       descripcion=datos.descripcion.strip() or ("Ingreso en caja" if datos.tipo == "ingreso"
                                                                  else "Extracción en caja"),
                       forma_pago="Efectivo", nombre_empleado=q.nombre[:120])
    s.add(m)
    s.commit()
    s.refresh(m)
    return _mov(m)


@router.delete("/caja/movimientos/{mid}", status_code=204, dependencies=[Depends(permiso("caja"))])
def borrar_movimiento(mid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> None:
    m = s.get(MovimientoCaja, mid)
    if m is None:
        raise HTTPException(404, "No existe")
    if m.origen != "olivia":
        raise HTTPException(409, "Los movimientos de Koibox se cambian en Koibox")
    s.delete(m)
    s.commit()


# --- Arqueo / cierre ----------------------------------------------------------------------

def _cierre(c: CierreCaja) -> dict:
    return {"fecha": c.fecha.isoformat(), "efectivo_teorico": _e(c.efectivo_teorico), "efectivo_real": _e(c.efectivo_real),
            "retirada": _e(c.retirada or 0), "descuadre": _e(c.descuadre), "tarjeta_teorica": _e(c.tarjeta_teorica), "tarjeta_real": _e(c.tarjeta_real),
            "siguiente_jornada": _e(c.siguiente_jornada),
            "caja_inicial": _e(c.caja_inicial) if c.caja_inicial is not None else None, "recuento": c.recuento or {},
            "observaciones": c.observaciones, "hecho_por": c.hecho_por,
            "actualizado": c.actualizado.isoformat() if c.actualizado else None}


class CierreDatos(BaseModel):
    # El efectivo real ya no se escribe: es billetes + monedas (el recuento) + la retirada de caja
    retirada: Decimal = Field(0, ge=0, le=1000000)
    tarjeta_real: Decimal = Field(ge=0, le=1000000)
    siguiente_jornada: Decimal = Field(ge=0, le=1000000)
    caja_inicial: Decimal | None = Field(None, ge=0, le=1000000)  # solo si Koibox no trae la apertura
    recuento: dict[str, int] = Field(default_factory=dict)
    observaciones: str = Field("", max_length=2000)


@router.put("/caja/cierre/{fecha}", dependencies=[Depends(permiso("caja"))])
def guardar_cierre(fecha: date, datos: CierreDatos, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    if any(k not in BILLETES or not 0 <= v <= 100000 for k, v in datos.recuento.items()):
        raise HTTPException(422, "Recuento de billetes y monedas no válido")
    cierre = s.scalar(select(CierreCaja).where(CierreCaja.fecha == fecha)) or CierreCaja(fecha=fecha)
    cierre.caja_inicial = datos.caja_inicial
    anteriores = [x for x in _cierres_hasta(s, fecha) if x.fecha != fecha]
    c = _cuentas(_movimientos(s, fecha, fecha), _inicial(fecha, anteriores + [cierre]), _pagos_proveedor(s, fecha, fecha).get(fecha, CERO), _caja_propia(s))
    cierre.efectivo_teorico = c["efectivo_en_caja"]
    cierre.tarjeta_teorica = c["tarjeta"]
    cierre.retirada = datos.retirada
    from .caja2 import sincronizar_sobre, traspaso_neto  # caja 2: la retirada es un sobre y lo traspasado cuenta
    cierre.efectivo_real = datos.retirada + sum((Decimal(k) * v for k, v in datos.recuento.items()), CERO) + traspaso_neto(s, fecha)
    sincronizar_sobre(s, fecha, datos.retirada, q.nombre)
    cierre.tarjeta_real = datos.tarjeta_real
    cierre.siguiente_jornada = datos.siguiente_jornada
    cierre.recuento = {k: v for k, v in datos.recuento.items() if v}
    cierre.observaciones = datos.observaciones.strip()
    cierre.hecho_por = q.nombre[:120]
    s.add(cierre)
    from .tickets import evento_si_activo  # registro de eventos del sistema de facturación (solo si está encendido)
    evento_si_activo(s, "cierre_caja", f"Cierre del {fecha}: efectivo teórico {cierre.efectivo_teorico}, real {cierre.efectivo_real}, "
                                       f"descuadre {cierre.descuadre}", q.nombre)
    s.commit()
    return _cierre(cierre)


# --- Buscar movimientos ---------------------------------------------------------------------

@router.get("/caja/movimientos", dependencies=[Depends(permiso("caja_ver"))])
def buscar_movimientos(desde: date | None = None, hasta: date | None = None, tipo: list[str] = Query(default=[]),
                       importe_min: float | None = None, importe_max: float | None = None,
                       forma_pago: list[str] = Query(default=[]), pagina: int = Query(1, ge=1),
                       s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    hoy = datetime.now(ZONA).date()
    desde, hasta = desde or hoy, hasta or desde or hoy
    if (hasta - desde).days > 400:
        raise HTTPException(422, "Como mucho, un año cada vez")
    consulta = select(MovimientoCaja).options(selectinload(MovimientoCaja.venta)).where(
        MovimientoCaja.fecha >= _inicio(desde), MovimientoCaja.fecha < _inicio(hasta + timedelta(days=1)),
        MovimientoCaja.origen != ORIGEN_PROVEEDOR)
    if tipo:
        consulta = consulta.where(MovimientoCaja.tipo.in_(tipo))
    if importe_min is not None:
        consulta = consulta.where(MovimientoCaja.importe >= importe_min)
    if importe_max is not None:
        consulta = consulta.where(MovimientoCaja.importe <= importe_max)
    if forma_pago:
        consulta = consulta.where(or_(*[MovimientoCaja.forma_pago.ilike(f"{f}%") for f in forma_pago]))
    total = s.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    filas = s.scalars(consulta.order_by(MovimientoCaja.fecha.desc(), MovimientoCaja.id.desc())
                      .offset((pagina - 1) * POR_PAGINA).limit(POR_PAGINA)).all()
    return {"total": total, "pagina": pagina, "por_pagina": POR_PAGINA, "movimientos": [_mov(m) for m in filas]}


# --- Buscar ventas --------------------------------------------------------------------------

def _consulta_ventas(ticket, desde, hasta, importe_min, importe_max, empleado_ids, nombre, apellido1, apellido2,
                     categorias, servicio_ids, concepto, pagado, forma_pago, origen):
    consulta = select(Venta).options(selectinload(Venta.cobrada_por), selectinload(Venta.clienta))
    if ticket and ticket.strip():
        consulta = consulta.where(Venta.ticket.ilike(f"%{ticket.strip()}%"))
    if desde:
        consulta = consulta.where(Venta.fecha >= _inicio(desde))
    if hasta:
        consulta = consulta.where(Venta.fecha < _inicio(hasta + timedelta(days=1)))
    # Importe del TICKET (exacto), nunca el de una línea (estimado en las ventas de Koibox)
    if importe_min is not None:
        consulta = consulta.where(Venta.total >= importe_min)
    if importe_max is not None:
        consulta = consulta.where(Venta.total <= importe_max)
    if empleado_ids:
        consulta = consulta.where(or_(Venta.cobrada_por_id.in_(empleado_ids), exists().where(
            LineaVenta.venta_id == Venta.id, LineaVenta.realizada_por_id.in_(empleado_ids))))
    for campo, valor in (("nombre", nombre), ("apellido1", apellido1), ("apellido2", apellido2)):
        if valor and valor.strip():
            patron = f"%{valor.strip()}%"
            consulta = consulta.where(or_(
                exists().where(Clienta.id == Venta.clienta_id, getattr(Clienta, campo).ilike(patron)),
                Venta.nombre_clienta.ilike(patron)))
    if categorias:
        consulta = consulta.where(exists().where(LineaVenta.venta_id == Venta.id, LineaVenta.categoria.in_(categorias)))
    if servicio_ids:
        consulta = consulta.where(exists().where(LineaVenta.venta_id == Venta.id, LineaVenta.servicio_id.in_(servicio_ids)))
    if concepto and concepto.strip():
        consulta = consulta.where(exists().where(LineaVenta.venta_id == Venta.id,
                                                 LineaVenta.concepto.ilike(f"%{concepto.strip()}%")))
    if pagado == "si":
        consulta = consulta.where(func.coalesce(Venta.deuda, 0) == 0)
    elif pagado == "no":
        consulta = consulta.where(Venta.deuda > 0)
    if forma_pago:
        consulta = consulta.where(or_(*[Venta.forma_pago.ilike(f"{f}%") for f in forma_pago]))
    if origen == "koibox":
        consulta = consulta.where(func.coalesce(Venta.origen, "") != "olivia")
    elif origen == "olivia":
        consulta = consulta.where(Venta.origen == "olivia")
    return consulta


def _venta(v: Venta) -> dict:
    return {"id": v.id, "ticket": v.ticket, "fecha": v.fecha.isoformat(),
            "clienta_id": v.clienta_id, "cliente": (v.clienta.etiqueta if v.clienta else v.nombre_clienta) or "Anónimo",
            "empleado": v.cobrada_por.nombre if v.cobrada_por else "", "forma_pago": v.forma_pago,
            "pagado": not (v.deuda and v.deuda > 0), "descuento": _e(v.descuento), "total": _e(v.total),
            "devolucion": v.ticket.startswith("R") or (v.total or 0) < 0,
            "de_olivia": v.origen == "olivia", "ticket_propio": v.origen == ORIGEN_TICKET,
            "importes_estimados": v.origen in ESTIMADOS}


ORDENES = {"ticket": Venta.ticket, "fecha": Venta.fecha, "total": Venta.total, "descuento": Venta.descuento,
           "forma_pago": Venta.forma_pago}


@router.get("/caja/ventas", dependencies=[Depends(permiso("caja_ver"))])
def buscar_ventas(ticket: str | None = None, desde: date | None = None, hasta: date | None = None,
                  importe_min: float | None = None, importe_max: float | None = None,
                  empleado_id: list[int] = Query(default=[]), nombre: str | None = None, apellido1: str | None = None,
                  apellido2: str | None = None, categoria: list[str] = Query(default=[]),
                  servicio_id: list[int] = Query(default=[]), concepto: str | None = None, pagado: str | None = None,
                  forma_pago: list[str] = Query(default=[]), origen: str | None = None,
                  orden: str = "fecha", sentido: str = "desc", pagina: int = Query(1, ge=1),
                  s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    hoy = datetime.now(ZONA).date()
    if desde is None and hasta is None and not (ticket and ticket.strip()):
        desde, hasta = hoy - timedelta(days=90), hoy  # como Koibox: los últimos tres meses
    consulta = _consulta_ventas(ticket, desde, hasta, importe_min, importe_max, empleado_id, nombre, apellido1,
                                apellido2, categoria, servicio_id, concepto, pagado, forma_pago, origen)
    total = s.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    suma = s.scalar(select(func.coalesce(func.sum(Venta.total), 0)).where(
        Venta.id.in_(consulta.with_only_columns(Venta.id)))) if total else 0
    col = ORDENES.get(orden, Venta.fecha)
    col = col.asc() if sentido == "asc" else col.desc()
    filas = s.scalars(consulta.order_by(col, Venta.id.desc()).offset((pagina - 1) * POR_PAGINA).limit(POR_PAGINA)).all()
    return {"total": total, "importe": _e(suma), "pagina": pagina, "por_pagina": POR_PAGINA,
            "desde": desde.isoformat() if desde else None, "hasta": hasta.isoformat() if hasta else None,
            "ventas": [_venta(v) for v in filas]}


@router.get("/caja/ventas/exportar")
def exportar_ventas(ticket: str | None = None, desde: date | None = None, hasta: date | None = None,
                    importe_min: float | None = None, importe_max: float | None = None,
                    empleado_id: list[int] = Query(default=[]), nombre: str | None = None,
                    apellido1: str | None = None, apellido2: str | None = None,
                    categoria: list[str] = Query(default=[]), servicio_id: list[int] = Query(default=[]),
                    concepto: str | None = None, pagado: str | None = None, forma_pago: list[str] = Query(default=[]),
                    origen: str | None = None, s: Session = Depends(sesion),
                    _: Quien = Depends(permiso("cifras"))) -> StreamingResponse:
    hoy = datetime.now(ZONA).date()
    if desde is None and hasta is None:
        desde, hasta = hoy - timedelta(days=90), hoy
    consulta = _consulta_ventas(ticket, desde, hasta, importe_min, importe_max, empleado_id, nombre, apellido1,
                                apellido2, categoria, servicio_id, concepto, pagado, forma_pago, origen)
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";")
    w.writerow(["Ticket", "Fecha", "Cliente", "Empleado", "Forma de pago", "Pagado", "Descuento", "Total", "Origen"])
    for v in s.scalars(consulta.order_by(Venta.fecha.desc()).limit(20000)):
        d = _venta(v)
        w.writerow([d["ticket"], v.fecha.astimezone(ZONA).strftime("%d/%m/%Y %H:%M") if v.fecha.tzinfo else v.fecha,
                    d["cliente"], d["empleado"], d["forma_pago"], "Sí" if d["pagado"] else "No",
                    str(d["descuento"]).replace(".", ","), str(d["total"]).replace(".", ","),
                    "OlivIA (no es ticket)" if d["de_olivia"] else "Koibox"])
    return StreamingResponse(iter(["\ufeff" + salida.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="ventas.csv"'})


@router.get("/caja/ventas/{vid}", dependencies=[Depends(permiso("caja_ver"))])
def ver_venta(vid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    v = s.scalar(select(Venta).options(selectinload(Venta.lineas).selectinload(LineaVenta.realizada_por),
                                       selectinload(Venta.clienta), selectinload(Venta.cobrada_por))
                 .where(Venta.id == vid))
    if v is None:
        raise HTTPException(404, "No existe esa venta")
    pagos = s.scalars(select(MovimientoCaja).where(MovimientoCaja.venta_id == v.id)).all()
    return {**_venta(v), "subtotal": _e(v.subtotal), "impuestos": _e(v.impuestos), "observaciones": v.observaciones,
            "deuda": _e(v.deuda),
            "lineas": [{"concepto": l.concepto, "categoria": l.categoria, "cantidad": _e(l.cantidad),
                        "empleado": l.realizada_por.nombre if l.realizada_por else "", "iva": _e(l.impuesto_pct),
                        "total": _e(l.total)} for l in v.lineas],
            "pagos": [{"forma_pago": p.forma_pago, "importe": _e(p.importe)} for p in pagos]}


@router.get("/caja/opciones", dependencies=[Depends(permiso("caja_ver"))])
def opciones(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    """Listas para los filtros: formas de pago y categorías que existen en las ventas."""
    formas = sorted({_forma(f) for f in s.scalars(select(Venta.forma_pago).distinct()) if f} |
                    {_forma(f) for f in s.scalars(select(MovimientoCaja.forma_pago).distinct()) if f})
    categorias = sorted(c for c in s.scalars(select(LineaVenta.categoria).distinct()) if c)
    return {"formas_pago": formas, "categorias": categorias, "billetes": list(BILLETES)}
