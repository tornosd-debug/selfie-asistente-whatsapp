"""Control (Configuración › Control): la contabilidad fácil de entender, solo para la propietaria (y la gestoría, que lee).

Junta en una pantalla lo que ya hay repartido por OlivIA: las ventas de Caja (sin IVA), los gastos por categoría
(facturas confirmadas; si una categoría no tiene facturas ese mes, la cifra mensual de «Gastos del negocio»), los
pagos en efectivo, el IVA y lo que falta por ordenar (facturas por revisar, cargos del banco sin factura…).

Es CONTROL INTERNO para decidir, no contabilidad oficial: no genera libros ni modelos y no sustituye a la gestoría.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, quien, sesion
from .beneficio import CATEGORIAS, IVA_GENERAL
from .caja import CERO, ZONA, _inicio
from .modelos import (AjustesBeneficio, DocumentoBuzon, FacturaProveedor, GastoNegocio, MovimientoBanco, MovimientoCaja, MovimientoReserva, NominaMes, DocumentoPersonal, Profesional, Venta)

router = APIRouter(prefix="/api/v1", tags=["control"])
CIEN = Decimal("100")
PERIODOS = {"mes": 1, "trimestre": 3, "año": 12}
MESES_GRAFICO = 12


def _solo_propietaria_o_gestoria(q: Quien = Depends(quien)) -> Quien:
    """La propietaria lo ve todo; la gestoría («fiscal») solo lo lee. El resto de perfiles, no."""
    if q.rol not in ("admin", "fiscal"):
        raise HTTPException(403, "Solo la propietaria (y la gestoría, en lectura) ven Control")
    return q


def _r(x) -> float:
    return float(Decimal(x or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _eur(x) -> str:
    return f"{_r(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def _mes(año: int, mes: int) -> tuple[date, date]:
    return date(año, mes, 1), date(año, mes, calendar.monthrange(año, mes)[1])


def _sumar_meses(año: int, mes: int, n: int) -> tuple[int, int]:
    i = año * 12 + (mes - 1) + n
    return i // 12, i % 12 + 1


def _rango(vista: str, hoy: date) -> tuple[date, date]:
    """El periodo que contiene `hoy`: el mes, su trimestre natural o su año."""
    if vista == "mes":
        return _mes(hoy.year, hoy.month)
    if vista == "trimestre":
        primero = (hoy.month - 1) // 3 * 3 + 1
        return date(hoy.year, primero, 1), _mes(hoy.year, primero + 2)[1]
    return date(hoy.year, 1, 1), date(hoy.year, 12, 31)


def _ventas_mes(s: Session, desde: date, hasta: date) -> tuple[Decimal, Decimal, int]:
    """Cobrado (con IVA), IVA y nº de tickets, sin las ventas internas de OlivIA («No es ticket»). Si el ticket no
    trae IVA se le supone el general (21 %) incluido en el total, igual que en Caja › Lo que te queda."""
    iva = case((Venta.impuestos > 0, Venta.impuestos), else_=Venta.total * IVA_GENERAL / (CIEN + IVA_GENERAL))
    fila = s.execute(select(func.coalesce(func.sum(Venta.total), 0), func.coalesce(func.sum(iva), 0), func.count(Venta.id))
                     .where(Venta.fecha >= _inicio(desde), Venta.fecha < _inicio(hasta + timedelta(days=1)),
                            func.coalesce(Venta.origen, "") != "olivia")).one()
    return Decimal(str(fila[0])), Decimal(str(fila[1])), int(fila[2])


def _facturas_mes(s: Session, desde: date, hasta: date) -> dict[str, dict]:
    """Facturas confirmadas del tramo por categoría: base, IVA soportado y cuántas."""
    salida: dict[str, dict] = {}
    for f in s.scalars(select(FacturaProveedor).where(FacturaProveedor.estado == "confirmada", FacturaProveedor.fecha >= desde,
                                                      FacturaProveedor.fecha <= hasta).options(selectinload(FacturaProveedor.lineas))):
        base = f.base if f.base is not None else sum((l.importe or CERO for l in f.lineas), CERO)
        iva = f.iva_importe if f.iva_importe is not None else ((f.total - base) if f.total is not None else CERO)
        c = salida.setdefault(f.categoria, {"base": CERO, "iva": CERO, "n": 0})
        c["base"] += base
        c["iva"] += iva or CERO
        c["n"] += 1
    return salida


def _efectivo_mes(s: Session, desde: date, hasta: date) -> Decimal:
    """Dinero que salió en efectivo y no es una factura: extracciones de caja (menos las que pagan una factura, que
    ya cuentan por la factura) y pagos varios desde los sobres de la caja 2. Los adelantos a trabajadoras no son
    gasto: se descuentan de su nómina."""
    pagadas = select(FacturaProveedor.pago_caja_id).where(FacturaProveedor.pago_caja_id.is_not(None))
    pagadas_sobre = select(FacturaProveedor.pago_reserva_id).where(FacturaProveedor.pago_reserva_id.is_not(None))
    caja = s.scalar(select(func.coalesce(func.sum(func.abs(MovimientoCaja.importe)), 0)).where(
        MovimientoCaja.tipo == "extraccion", MovimientoCaja.fecha >= _inicio(desde),
        MovimientoCaja.fecha < _inicio(hasta + timedelta(days=1)), MovimientoCaja.id.not_in(pagadas),
        func.coalesce(MovimientoCaja.origen, "") != "olivia"))
    sobres = s.scalar(select(func.coalesce(func.sum(MovimientoReserva.importe), 0)).where(
        MovimientoReserva.tipo == "extraccion", MovimientoReserva.motivo != "adelanto", MovimientoReserva.id.not_in(pagadas_sobre),
        MovimientoReserva.fecha >= desde, MovimientoReserva.fecha <= hasta))
    return Decimal(str(caja)) + Decimal(str(sobres))


def _mes_control(s: Session, año: int, mes: int, manuales: dict[str, Decimal], pct_producto: Decimal, pct_comisiones: Decimal) -> dict:
    """Todo un mes: ingresos, gastos por categoría (con su origen), IVA y resultado."""
    desde, hasta = _mes(año, mes)
    cobrado, iva_rep, tickets = _ventas_mes(s, desde, hasta)
    base = cobrado - iva_rep
    facturas = _facturas_mes(s, desde, hasta)
    gastos: dict[str, dict] = {}
    for cat, (nombre, tipo) in CATEGORIAS.items():
        f, m = facturas.get(cat), manuales.get(cat, CERO)
        if f:
            gastos[cat] = {"importe": f["base"], "origen": "facturas", "n": f["n"]}
        elif m:
            gastos[cat] = {"importe": m, "origen": "estimado", "n": 0}
    if "producto" not in gastos and pct_producto:
        gastos["producto"] = {"importe": base * pct_producto / CIEN, "origen": "porcentaje", "n": 0}
    if pct_comisiones:
        gastos["comisiones"] = {"importe": base * pct_comisiones / CIEN, "origen": "porcentaje", "n": 0}
    efectivo = _efectivo_mes(s, desde, hasta)
    if efectivo:
        gastos["efectivo"] = {"importe": efectivo, "origen": "caja", "n": 0}
    total = sum((g["importe"] for g in gastos.values()), CERO)
    iva_sop = sum((f["iva"] for f in facturas.values()), CERO)
    return {"año": año, "mes": mes, "cobrado": cobrado, "iva_repercutido": iva_rep, "ingresos": base, "tickets": tickets,
            "gastos": gastos, "gastos_total": total, "iva_soportado": iva_sop, "resultado": base - total}


NOMBRES_EXTRA = {"comisiones": ("Comisiones (estimadas)", "personal"),
                 "efectivo": ("Pagos en efectivo (caja y sobres)", "fijo")}


def _periodo(s: Session, desde: date, hasta: date) -> dict:
    a = s.get(AjustesBeneficio, 1) or AjustesBeneficio(id=1)  # sin crearlo aquí: Caja lo crea al primer uso
    manuales: dict[str, Decimal] = {}
    for g in s.scalars(select(GastoNegocio)):
        manuales[g.categoria] = manuales.get(g.categoria, CERO) + (g.importe_mensual or CERO)
    meses, (año, mes) = [], (desde.year, desde.month)
    while (año, mes) <= (hasta.year, hasta.month):
        meses.append(_mes_control(s, año, mes, manuales, a.pct_producto or CERO, a.pct_comisiones or CERO))
        año, mes = _sumar_meses(año, mes, 1)
    return {"meses": meses, "ajustes": a}


def _juntar(meses: list[dict]) -> dict:
    gastos: dict[str, dict] = {}
    for m in meses:
        for cat, g in m["gastos"].items():
            t = gastos.setdefault(cat, {"importe": CERO, "origen": g["origen"], "n": 0, "meses_estimados": 0})
            t["importe"] += g["importe"]
            t["n"] += g["n"]
            if g["origen"] != "facturas":
                t["meses_estimados"] += 1
            # una categoría mezcla meses con factura y meses estimados: manda «mixto»
            if t["origen"] != g["origen"]:
                t["origen"] = "mixto"
    return gastos


def _para_ordenar(s: Session, desde: date, hasta: date, gastos: dict[str, dict]) -> list[dict]:
    """Lo que falta para que las cifras sean de fiar, con a dónde ir a arreglarlo."""
    tareas: list[dict] = []
    borradores = s.scalar(select(func.count(FacturaProveedor.id)).where(FacturaProveedor.estado == "borrador")) or 0
    if borradores:
        tareas.append({"clave": "borradores", "texto": f"{borradores} {'factura' if borradores == 1 else 'facturas'} sin confirmar: "
                       "hasta que las confirmes no cuentan como gasto", "ir": "facturas", "cantidad": borradores})
    sin_factura = list(s.scalars(select(MovimientoBanco).where(
        MovimientoBanco.estado == "pendiente", MovimientoBanco.importe < 0, MovimientoBanco.fecha >= desde, MovimientoBanco.fecha <= hasta)))
    if sin_factura:
        tareas.append({"clave": "banco", "texto": f"{len(sin_factura)} {'cargo' if len(sin_factura) == 1 else 'cargos'} del banco "
                       f"({_eur(sum((-m.importe for m in sin_factura), CERO))}) sin factura en estas fechas", "ir": "banco",
                       "cantidad": len(sin_factura)})
    estimadas = [CATEGORIAS[c][0] for c, g in gastos.items() if c in CATEGORIAS and g["origen"] in ("estimado", "mixto") and g["meses_estimados"]]
    if estimadas:
        tareas.append({"clave": "estimadas", "texto": "Gastos que son una cifra mensual puesta a mano, sin facturas: "
                       + ", ".join(estimadas[:6]) + ("…" if len(estimadas) > 6 else ""), "ir": "buzon", "cantidad": len(estimadas)})
    adelantos = s.execute(select(func.count(MovimientoReserva.id), func.coalesce(func.sum(MovimientoReserva.importe), 0)).where(
        MovimientoReserva.tipo == "extraccion", MovimientoReserva.motivo == "adelanto", MovimientoReserva.descontado.is_(False))).one()
    if adelantos[0]:
        tareas.append({"clave": "adelantos", "texto": f"{adelantos[0]} {'adelanto' if adelantos[0] == 1 else 'adelantos'} a trabajadoras "
                       f"({_eur(adelantos[1])}) aún sin descontar de su nómina", "ir": "caja", "cantidad": adelantos[0]})
    sin_cif = s.scalar(select(func.count(FacturaProveedor.id)).where(
        FacturaProveedor.estado == "confirmada", FacturaProveedor.fecha >= desde, FacturaProveedor.fecha <= hasta,
        func.coalesce(FacturaProveedor.cif, "") == "")) or 0
    if sin_cif:
        tareas.append({"clave": "cif", "texto": f"{sin_cif} {'factura' if sin_cif == 1 else 'facturas'} sin CIF del proveedor "
                       "(la gestoría lo pide)", "ir": "facturas", "cantidad": sin_cif})
    return tareas


@router.get("/control")
def control(vista: str = "mes", fecha: date | None = None, s: Session = Depends(sesion),
            _: Quien = Depends(_solo_propietaria_o_gestoria)) -> dict:
    """Resumen del periodo (mes, trimestre natural o año) que contiene `fecha`, más los últimos 12 meses."""
    if vista not in PERIODOS:
        raise HTTPException(422, "vista: mes, trimestre o año")
    fecha = fecha or datetime.now(ZONA).date()
    desde, hasta = _rango(vista, fecha)
    p = _periodo(s, desde, hasta)
    meses = p["meses"]
    gastos = _juntar(meses)
    ingresos = sum((m["ingresos"] for m in meses), CERO)
    total = sum((g["importe"] for g in gastos.values()), CERO)
    iva_rep = sum((m["iva_repercutido"] for m in meses), CERO)
    iva_sop = sum((m["iva_soportado"] for m in meses), CERO)
    cobrado = sum((m["cobrado"] for m in meses), CERO)

    def linea(cat: str, g: dict) -> dict:
        nombre, tipo = CATEGORIAS.get(cat) or NOMBRES_EXTRA[cat]
        return {"clave": cat, "nombre": nombre, "tipo": tipo, "importe": _r(g["importe"]), "origen": g["origen"],
                "facturas": g["n"], "meses_estimados": g["meses_estimados"],
                "pct": _r(g["importe"] / total * CIEN) if total else 0}

    lineas = sorted((linea(c, g) for c, g in gastos.items()), key=lambda x: -x["importe"])
    hoy = datetime.now(ZONA).date()
    # La gráfica: siempre los 12 meses que acaban en el mes de `fecha`
    manuales: dict[str, Decimal] = {}
    for g in s.scalars(select(GastoNegocio)):
        manuales[g.categoria] = manuales.get(g.categoria, CERO) + (g.importe_mensual or CERO)
    a = p["ajustes"]
    serie = []
    año, mes = _sumar_meses(fecha.year, fecha.month, -(MESES_GRAFICO - 1))
    while (año, mes) <= (fecha.year, fecha.month):
        m = next((x for x in meses if (x["año"], x["mes"]) == (año, mes)), None) \
            or _mes_control(s, año, mes, manuales, a.pct_producto or CERO, a.pct_comisiones or CERO)
        serie.append({"mes": f"{año}-{mes:02d}", "ingresos": _r(m["ingresos"]), "gastos": _r(m["gastos_total"]),
                      "resultado": _r(m["resultado"])})
        año, mes = _sumar_meses(año, mes, 1)
    s.commit()
    return {"vista": vista, "fecha": fecha.isoformat(), "desde": desde.isoformat(), "hasta": hasta.isoformat(),
            "en_curso": desde <= hoy <= hasta,
            "ingresos": _r(ingresos), "cobrado": _r(cobrado), "tickets": sum(m["tickets"] for m in meses),
            "gastos_total": _r(total), "resultado": _r(ingresos - total),
            "margen": _r((ingresos - total) / ingresos * CIEN) if ingresos else None,
            "iva": {"repercutido": _r(iva_rep), "soportado": _r(iva_sop), "a_pagar": _r(iva_rep - iva_sop)},
            "gastos": lineas, "para_ordenar": _para_ordenar(s, desde, hasta, gastos), "serie": serie}


@router.get("/control/gastos")
def lista_gastos(vista: str = "mes", fecha: date | None = None, s: Session = Depends(sesion),
                 _: Quien = Depends(_solo_propietaria_o_gestoria)) -> dict:
    """Los gastos del periodo: todas las facturas de proveedores (las que llegan del Buzón y las escaneadas), con su
    categoría, su IVA y cómo se pagaron (cargo del banco, efectivo de caja o sin pago localizado)."""
    if vista not in PERIODOS:
        raise HTTPException(422, "vista: mes, trimestre o año")
    desde, hasta = _rango(vista, fecha or datetime.now(ZONA).date())
    facturas = list(s.scalars(select(FacturaProveedor).where(FacturaProveedor.fecha >= desde, FacturaProveedor.fecha <= hasta)
                              .options(selectinload(FacturaProveedor.lineas)).order_by(FacturaProveedor.fecha.desc(), FacturaProveedor.id.desc())))
    ids = [f.id for f in facturas]
    banco = {m.factura_id: m for m in s.scalars(select(MovimientoBanco).where(MovimientoBanco.factura_id.in_(ids)))} if ids else {}
    del_buzon = set(s.scalars(select(DocumentoBuzon.ref_id).where(DocumentoBuzon.ref_tipo == "factura", DocumentoBuzon.ref_id.in_(ids)))) if ids else set()
    filas, total_base, total_iva, total = [], CERO, CERO, CERO
    for f in facturas:
        base = f.base if f.base is not None else sum((l.importe or CERO for l in f.lineas), CERO)
        iva = f.iva_importe if f.iva_importe is not None else ((f.total - base) if f.total is not None else CERO)
        pago = "banco" if f.id in banco else "efectivo" if (f.pago_caja_id or f.pago_reserva_id) else "sin_cargo"
        if f.estado == "confirmada":
            total_base, total_iva, total = total_base + base, total_iva + (iva or CERO), total + (f.total or base)
        filas.append({"id": f.id, "fecha": f.fecha.isoformat() if f.fecha else None, "proveedor": f.proveedor, "numero": f.numero,
                      "categoria": f.categoria, "categoria_nombre": CATEGORIAS.get(f.categoria, (f.categoria, ""))[0],
                      "base": _r(base), "iva": _r(iva), "total": _r(f.total if f.total is not None else base), "estado": f.estado,
                      "pago": pago, "origen": "buzón" if f.id in del_buzon else "escáner"})
    return {"vista": vista, "desde": desde.isoformat(), "hasta": hasta.isoformat(), "facturas": filas,
            "nominas": _nominas(s, desde, hasta),
            "totales": {"base": _r(total_base), "iva": _r(total_iva), "total": _r(total),
                        "por_revisar": sum(1 for f in facturas if f.estado != "confirmada")}}


def _nominas(s: Session, desde: date, hasta: date) -> dict:
    """Personal aparte de las facturas: una fila por trabajadora y mes con su nómina (bruto + Seguridad Social de la empresa).
    No se suma a los totales de facturas. Una nómina escaneada sin importe puesto sale marcada «sin importe»."""
    d, h = f"{desde.year:04d}-{desde.month:02d}", f"{hasta.year:04d}-{hasta.month:02d}"
    nombres = {p.id: p.nombre for p in s.scalars(select(Profesional))}
    importes = {(n.profesional_id, n.mes): n for n in s.scalars(select(NominaMes).where(NominaMes.mes >= d, NominaMes.mes <= h))}
    docs = {(x.profesional_id, x.mes) for x in s.scalars(select(DocumentoPersonal).where(
        DocumentoPersonal.tipo == "nomina", DocumentoPersonal.mes >= d, DocumentoPersonal.mes <= h))}
    filas, total = [], CERO
    for (pid, mes) in sorted(set(importes) | docs, key=lambda k: (k[1], nombres.get(k[0], ""))):
        n = importes.get((pid, mes))
        coste = ((n.bruto or CERO) + (n.ss_empresa or CERO)) if n else None
        if coste:
            total += coste
        filas.append({"profesional_id": pid, "nombre": nombres.get(pid, "—"), "mes": mes, "bruto": _r(n.bruto) if n else None,
                      "ss_empresa": _r(n.ss_empresa) if n else None, "coste": _r(coste) if coste else None,
                      "tiene_documento": (pid, mes) in docs, "sin_importe": not coste})
    return {"filas": filas, "total": _r(total)}
