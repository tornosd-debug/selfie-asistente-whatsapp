"""Beneficio real en Caja (solo administración): de lo cobrado a lo que queda de verdad, por día, semana o mes,
y la marcha del mes (lo vendido, el mes normal, la previsión «si sigues así» y cuántas citas faltan).

Es una estimación operativa, no contabilidad: el IVA sale de cada ticket, el producto y las comisiones de un
porcentaje sobre lo cobrado sin IVA, y los gastos del mes (fijos, personal, marketing) se reparten entre los días
que abre el centro. Las ventas de OlivIA («No es ticket») no cuentan, igual que en el resto de la caja.
"""
from __future__ import annotations

import calendar
import math
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, sesion, solo_admin
from .caja import CERO, ZONA, _e, _inicio
from .modelos import AjustesBeneficio, Cita, EstadoCita, GastoNegocio, MovimientoCaja, Venta

router = APIRouter(prefix="/api/v1", tags=["caja"])
TIPOS_GASTO = {"fijo": "Gastos fijos", "personal": "Personal (nóminas + S.S.)", "marketing": "Marketing",
               "producto": "Producto"}
# Categorías de gasto: las mismas que usará la fase de gastos (facturas con foto y extracto del banco), para que
# los gastos reales sustituyan después a estas cifras mensuales sin rehacer nada. Clave: (nombre, tipo).
CATEGORIAS = {
    "alquiler": ("Alquiler y comunidad", "fijo"),
    "suministros": ("Luz, agua, teléfono e internet", "fijo"),
    "personal": ("Nóminas y Seguridad Social", "personal"),
    "producto": ("Productos y consumibles", "producto"),
    "marketing": ("Marketing y publicidad", "marketing"),
    "software": ("Programas e IA", "fijo"),
    "gestoria": ("Gestoría y asesoría", "fijo"),
    "seguros": ("Seguros", "fijo"),
    "banco": ("Banco y comisiones de TPV", "fijo"),
    "equipos": ("Renting, mantenimiento y reparaciones", "fijo"),
    "impuestos": ("Tasas e impuestos (no IVA)", "fijo"),
    "otros": ("Otros gastos", "fijo"),
}
IVA_GENERAL = Decimal("21")
CIEN = Decimal("100")


def _ajustes(s: Session) -> AjustesBeneficio:
    a = s.get(AjustesBeneficio, 1)
    if a is None:
        a = AjustesBeneficio(id=1)
        s.add(a)
        s.flush()
    return a


def _dias_abiertos(a: AjustesBeneficio) -> set[int]:
    return {int(d) for d in (a.dias_abiertos or [0, 1, 2, 3, 4, 5]) if 0 <= int(d) <= 6}


def _abiertos_entre(desde: date, hasta: date, abiertos: set[int]) -> list[date]:
    return [desde + timedelta(days=i) for i in range((hasta - desde).days + 1)
            if (desde + timedelta(days=i)).weekday() in abiertos]


def _mes(d: date) -> tuple[date, date]:
    return d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _iva(v: Venta) -> Decimal:
    """IVA del ticket: el que trae; si no lo trae, el general (21 %) incluido en el total."""
    if v.impuestos:
        return v.impuestos
    return (v.total or CERO) * IVA_GENERAL / (CIEN + IVA_GENERAL)


def _ventas(s: Session, desde: date, hasta: date) -> list[Venta]:
    return list(s.scalars(select(Venta).where(Venta.fecha >= _inicio(desde), Venta.fecha < _inicio(hasta + timedelta(days=1)),
                                              func.coalesce(Venta.origen, "") != "olivia")))


def _gastos_mes(s: Session) -> dict[str, Decimal]:
    total = {t: CERO for t in TIPOS_GASTO}
    for g in s.scalars(select(GastoNegocio)):
        if g.tipo in total:
            total[g.tipo] += g.importe_mensual or CERO
    return total


def _gastos_entre(s: Session, desde: date, hasta: date, abiertos: set[int]) -> dict[str, Decimal]:
    """Gastos del mes repartidos entre los días que se abre: cada día abierto del tramo suma su parte."""
    mensual = _gastos_mes(s)
    total = {t: CERO for t in TIPOS_GASTO}
    for d in _abiertos_entre(desde, hasta, abiertos):
        n = len(_abiertos_entre(*_mes(d), abiertos)) or 1
        for t in total:
            total[t] += mensual[t] / n
    return total


def _r(x: Decimal) -> float:
    return float(Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# --- Gastos del negocio ---------------------------------------------------------------

class Gasto(BaseModel):
    concepto: str = Field("", max_length=120)
    categoria: str = Field(pattern="^(" + "|".join(CATEGORIAS) + ")$")
    importe_mensual: Decimal = Field(ge=0, le=1000000)


class GastosDatos(BaseModel):
    gastos: list[Gasto] = Field(default_factory=list, max_length=100)
    pct_producto: Decimal = Field(ge=0, le=100)
    pct_comisiones: Decimal = Field(ge=0, le=100)
    dias_abiertos: list[int] = Field(min_length=1, max_length=7)
    mes_normal: Decimal | None = Field(None, ge=0, le=10000000)


def _datos_gastos(s: Session) -> dict:
    a = _ajustes(s)
    gastos = list(s.scalars(select(GastoNegocio).order_by(GastoNegocio.orden, GastoNegocio.id)))
    return {"gastos": [{"concepto": g.concepto, "categoria": g.categoria, "tipo": g.tipo,
                        "importe_mensual": _e(g.importe_mensual)} for g in gastos],
            "pct_producto": _e(a.pct_producto), "pct_comisiones": _e(a.pct_comisiones),
            "dias_abiertos": sorted(_dias_abiertos(a)),
            "mes_normal": _e(a.mes_normal) if a.mes_normal is not None else None,
            "tipos": TIPOS_GASTO, "categorias": {k: {"nombre": n, "tipo": tp} for k, (n, tp) in CATEGORIAS.items()},
            "fuente": "a mano"}


@router.get("/caja/gastos")
def ver_gastos(s: Session = Depends(sesion), _: Quien = Depends(solo_admin)) -> dict:
    datos = _datos_gastos(s)
    s.commit()
    return datos


@router.put("/caja/gastos")
def guardar_gastos(datos: GastosDatos, s: Session = Depends(sesion), _: Quien = Depends(solo_admin)) -> dict:
    if any(not 0 <= d <= 6 for d in datos.dias_abiertos):
        raise HTTPException(422, "Días de la semana del 0 (lunes) al 6 (domingo)")
    a = _ajustes(s)
    a.pct_producto, a.pct_comisiones = datos.pct_producto, datos.pct_comisiones
    a.dias_abiertos = sorted(set(datos.dias_abiertos))
    a.mes_normal = datos.mes_normal
    for g in s.scalars(select(GastoNegocio)):
        s.delete(g)
    s.flush()
    for i, g in enumerate(datos.gastos):
        nombre, tipo = CATEGORIAS[g.categoria]
        s.add(GastoNegocio(concepto=g.concepto.strip() or nombre, categoria=g.categoria, tipo=tipo,
                           importe_mensual=g.importe_mensual, orden=i))
    s.commit()
    return _datos_gastos(s)


# --- Beneficio real -------------------------------------------------------------------

def _gastos_por_categoria(s: Session, desde: date, hasta: date, abiertos: set[int]) -> dict[str, Decimal]:
    """Lo que toca a estas fechas de cada categoría de gasto (mensual ÷ días abiertos del mes × días del tramo)."""
    por_cat: dict[str, Decimal] = {}
    dias = _abiertos_entre(desde, hasta, abiertos)
    for g in s.scalars(select(GastoNegocio).order_by(GastoNegocio.orden, GastoNegocio.id)):
        parte = sum(((g.importe_mensual or CERO) / (len(_abiertos_entre(*_mes(d), abiertos)) or 1) for d in dias), CERO)
        clave = f"{g.categoria}:{g.concepto}"
        por_cat[clave] = por_cat.get(clave, CERO) + parte
    return por_cat


def _es_bono(texto: str) -> bool:
    return "bono" in (texto or "").lower()


def _bonos(s: Session, ventas: list[Venta], desde: date, hasta: date) -> tuple[Decimal, Decimal, int]:
    """Bonos vendidos en estas fechas (aún por servir) y sesiones de bono hechas en ellas, sin IVA. Lo vendido
    sale de las líneas de bono de los tickets (en las de Koibox el importe de línea es un reparto estimado); lo
    servido, de las citas «Bonificada» con su precio (o el de sus servicios)."""
    vendido = CERO
    for v in ventas:
        for l in v.lineas:
            if l.tipo == "bono" or (not l.tipo and (_es_bono(l.categoria) or _es_bono(l.concepto))):
                vendido += (l.total or CERO) * CIEN / (CIEN + (l.impuesto_pct if l.impuesto_pct is not None else IVA_GENERAL))
    servido, n = CERO, 0
    citas = s.scalars(select(Cita).join(EstadoCita, Cita.estado_id == EstadoCita.id)
                      .where(Cita.fecha.between(desde, hasta), func.lower(EstadoCita.nombre).like("%bonificad%"),
                             Cita.borrada_en_koibox.is_(False)))
    for c in citas:
        precio = c.precio if c.precio else sum((x.precio or CERO for x in c.servicios), CERO)
        servido += (precio or CERO) * CIEN / (CIEN + IVA_GENERAL)
        n += 1
    return vendido, servido, n


def _beneficio(s: Session, desde: date, hasta: date, a: AjustesBeneficio) -> dict:
    """El camino del dinero, paso a paso y en este orden: lo facturado, el IVA, los bonos (lo vendido aún por
    servir sale y lo servido de bonos anteriores entra), las ventas sin IVA y, de ahí, material, comisiones,
    equipo, gastos fijos, marketing y otros gastos en efectivo, hasta lo que queda antes de impuestos."""
    abiertos = _dias_abiertos(a)
    ventas = list(s.scalars(select(Venta).options(selectinload(Venta.lineas))
                            .where(Venta.fecha >= _inicio(desde), Venta.fecha < _inicio(hasta + timedelta(days=1)),
                                   func.coalesce(Venta.origen, "") != "olivia")))
    cobrado = sum((v.total or CERO for v in ventas), CERO)
    iva = sum((_iva(v) for v in ventas), CERO)
    por_servir, servido, sesiones = _bonos(s, ventas, desde, hasta)
    base = cobrado - iva - por_servir + servido
    gastos = _gastos_entre(s, desde, hasta, abiertos)
    por_cat = _gastos_por_categoria(s, desde, hasta, abiertos)
    configurado = bool(por_cat) or bool(a.pct_producto) or bool(a.pct_comisiones)

    def detalle(tipo: str) -> list[list]:
        return [[c.split(":", 1)[1] or CATEGORIAS.get(c.split(":", 1)[0], ("", ""))[0], _r(x)]
                for c, x in por_cat.items() if CATEGORIAS.get(c.split(":", 1)[0], ("", "fijo"))[1] == tipo]

    if gastos["producto"]:
        material, material_nota = gastos["producto"], "«Productos y consumibles» del mes, repartido por días abiertos"
    elif a.pct_producto:
        material, material_nota = base * a.pct_producto / CIEN, f"{_e(a.pct_producto):g} % de las ventas sin IVA"
    else:
        material, material_nota = None, "Pon el % de producto o el gasto de «Productos y consumibles»"
    comisiones = base * a.pct_comisiones / CIEN if a.pct_comisiones else None
    extracciones = sum((abs(m.importe or CERO) for m in s.scalars(
        select(MovimientoCaja).where(MovimientoCaja.tipo == "extraccion", MovimientoCaja.fecha >= _inicio(desde),
                                     MovimientoCaja.fecha < _inicio(hasta + timedelta(days=1))))), CERO)

    def paso(clave, nombre, importe, signo=-1, estimado=False, nota="", detalle_=None, total=False):
        sin = importe is None
        return {"clave": clave, "nombre": nombre, "importe": None if sin else _r(signo * importe), "sin_contar": sin,
                "estimado": estimado, "nota": nota, "detalle": detalle_ or [], "total": total}

    nada = {"fijo": not gastos["fijo"], "personal": not gastos["personal"], "marketing": not gastos["marketing"]}
    camino = [
        paso("facturado", "Facturado", cobrado, 1, nota=f"{len(ventas)} tickets, con IVA"),
        paso("iva", "IVA (es de Hacienda)", iva, nota="El de cada ticket; si no lo trae, el 21 %"),
        paso("bonos_por_servir", "Bonos vendidos aún por servir", por_servir, estimado=True,
             nota="Cobrado, pero las sesiones están por hacer"),
        paso("bonos_servidos", "Sesiones de bono hechas", servido, 1, estimado=True,
             nota=f"{sesiones} citas «Bonificada», a precio de catálogo sin IVA"),
        paso("ventas_sin_iva", "Ventas sin IVA", base, 1, total=True),
        paso("material", "Material y producto", material, estimado=True, nota=material_nota),
        paso("comisiones", "Comisiones", comisiones, estimado=True,
             nota=f"{_e(a.pct_comisiones):g} % de las ventas sin IVA (los tramos reales, en el informe mensual)"
             if comisiones is not None else "Pon el % de comisiones"),
        paso("equipo", "Equipo (sueldos y Seguridad Social)", None if nada["personal"] else gastos["personal"],
             estimado=True, detalle_=detalle("personal")),
        paso("fijos", "Gastos fijos", None if nada["fijo"] else gastos["fijo"], detalle_=detalle("fijo")),
        paso("marketing", "Marketing", None if nada["marketing"] else gastos["marketing"], detalle_=detalle("marketing")),
        paso("otros_efectivo", "Otros gastos (extracciones de caja)", extracciones,
             nota="Lo que salió de la caja en efectivo"),
    ]
    queda = sum((Decimal(str(x["importe"])) for x in camino[4:] if x["importe"] is not None and not x["total"]), CERO) \
        + base
    hay_sin_contar = any(x["sin_contar"] for x in camino)
    camino.append(paso("queda", "Te queda (antes de impuestos)", queda, 1, total=True,
                       nota="Como mucho: aún hay partidas sin contar" if hay_sin_contar else ""))
    dias = len(_abiertos_entre(desde, hasta, abiertos))
    coste_abrir = gastos["personal"] + gastos["fijo"] + gastos["marketing"] + gastos["producto"]
    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "tickets": len(ventas),
            "cobrado": _r(cobrado), "iva": _r(iva), "base": _r(base),
            "producto": _r(material or CERO), "comisiones": _r(comisiones or CERO),
            "personal": _r(gastos["personal"]), "fijos": _r(gastos["fijo"]), "marketing": _r(gastos["marketing"]),
            "queda": _r(queda), "como_mucho": hay_sin_contar, "configurado": configurado,
            "de_cada_100": _r(queda / cobrado * CIEN) if cobrado else None,
            "coste_abrir": {"total": _r(coste_abrir), "equipo": _r(gastos["personal"]), "fijos": _r(gastos["fijo"]),
                            "marketing": _r(gastos["marketing"]), "dias": dias,
                            "dias_mes": len(_abiertos_entre(*_mes(hasta), abiertos))},
            "camino": camino}


def _punto_equilibrio(s: Session, fecha: date, a: AjustesBeneficio) -> float | None:
    """Lo que hay que cobrar (con IVA) en un día abierto para cubrir sus gastos."""
    abiertos = _dias_abiertos(a)
    if fecha.weekday() not in abiertos:
        return None
    reparto = _gastos_entre(s, fecha, fecha, abiertos)
    gastos = sum(reparto.values(), CERO)
    pct_producto = CERO if reparto["producto"] else (a.pct_producto or CERO)
    margen = 1 - (pct_producto + (a.pct_comisiones or CERO)) / CIEN
    if margen <= 0:
        return None
    return _r(gastos / margen * (CIEN + IVA_GENERAL) / CIEN)


def _marcha_mes(s: Session, fecha: date, a: AjustesBeneficio) -> dict:
    abiertos = _dias_abiertos(a)
    inicio, fin = _mes(fecha)
    vendido = sum((v.total or CERO for v in _ventas(s, inicio, fecha)), CERO)
    total_dias = len(_abiertos_entre(inicio, fin, abiertos))
    transcurridos = len(_abiertos_entre(inicio, fecha, abiertos))
    prevision = vendido / transcurridos * total_dias if transcurridos else None
    # Mes normal: el escrito a mano o la media de los 3 meses completos anteriores que tienen ventas
    origen, normal = "a mano", a.mes_normal
    if normal is None:
        meses, d = [], inicio
        for _ in range(3):
            d = (d - timedelta(days=1)).replace(day=1)
            suma = sum((v.total or CERO for v in _ventas(s, *_mes(d))), CERO)
            if suma:
                meses.append(suma)
        normal = sum(meses, CERO) / len(meses) if meses else None
        origen = f"media de {len(meses)} {'mes' if len(meses) == 1 else 'meses'}" if meses else "sin datos"
    noventa = _ventas(s, fecha - timedelta(days=90), fecha)
    ticket = sum((v.total or CERO for v in noventa), CERO) / len(noventa) if noventa else None
    falta = (normal - prevision) if normal is not None and prevision is not None else None
    restantes = total_dias - transcurridos
    citas = math.ceil(falta / ticket) if falta and falta > 0 and ticket else 0
    return {"mes": inicio.isoformat(), "vendido": _r(vendido), "dias_abiertos": total_dias,
            "dia_abierto": transcurridos, "dias_restantes": restantes,
            "mes_normal": _r(normal) if normal is not None else None, "mes_normal_origen": origen,
            "prevision": _r(prevision) if prevision is not None else None,
            "diferencia": _r(-falta) if falta is not None else None,
            "ticket_medio": _r(ticket) if ticket else None, "citas_que_faltan": citas,
            "citas_al_dia": round(citas / restantes, 1) if citas and restantes else None}


@router.get("/caja/beneficio")
def beneficio(fecha: date | None = None, vista: str = "dia", s: Session = Depends(sesion),
              _: Quien = Depends(solo_admin)) -> dict:
    """Beneficio real de un día, de su semana (lunes..ese día) o de su mes (día 1..ese día), y la marcha del mes."""
    fecha = fecha or datetime.now(ZONA).date()
    desde = {"dia": fecha, "semana": fecha - timedelta(days=fecha.weekday()), "mes": fecha.replace(day=1)}.get(vista)
    if desde is None:
        raise HTTPException(422, "vista: dia, semana o mes")
    a = _ajustes(s)
    datos = {"fecha": fecha.isoformat(), "vista": vista, **_beneficio(s, desde, fecha, a),
             "punto_equilibrio_dia": _punto_equilibrio(s, fecha, a),
             "mes_en_curso": _marcha_mes(s, fecha, a)}
    s.commit()
    return datos
