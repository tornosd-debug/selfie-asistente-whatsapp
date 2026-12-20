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

from .api import Quien, sesion, solo_admin, permiso
from .caja import CERO, ZONA, _e, _inicio
from .modelos import AjustesBeneficio, Cita, DiaEspecial, EstadoCita, FacturaProveedor, GastoNegocio, MovimientoCaja, Venta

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


class Calendario:
    """Qué días abre el centro: los días de la semana de los ajustes, sin festivos; y cuáles son de media jornada."""

    def __init__(self, s: Session, a: AjustesBeneficio):
        self.semana = _dias_abiertos(a)
        self.festivos: dict = {}
        self.medias: dict = {}
        for d in s.scalars(select(DiaEspecial)):
            destino = self.festivos if d.tipo == "festivo" else self.medias
            destino[d.fecha or d.mes_dia] = d.nombre

    def _en(self, tabla: dict, d: date) -> str | None:
        return tabla.get(d) or tabla.get(d.strftime("%m-%d"))

    def festivo(self, d: date) -> str | None:
        return self._en(self.festivos, d)

    def media(self, d: date) -> str | None:
        return self._en(self.medias, d)

    def abre(self, d: date) -> bool:
        return d.weekday() in self.semana and not self.festivo(d)


def _abiertos_entre(desde: date, hasta: date, abiertos: Calendario) -> list[date]:
    return [desde + timedelta(days=i) for i in range((hasta - desde).days + 1) if abiertos.abre(desde + timedelta(days=i))]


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


def _gastos_mes(s: Session, reales: dict[str, Decimal] | None = None) -> dict[str, Decimal]:
    """Gasto mensual por tipo. Si el mes tiene facturas confirmadas de una categoría (`reales`), su base sustituye
    a la cifra puesta a mano de esa categoría."""
    reales = reales or {}
    total = {t: CERO for t in TIPOS_GASTO}
    for g in s.scalars(select(GastoNegocio)):
        if g.tipo in total and g.categoria not in reales:
            total[g.tipo] += g.importe_mensual or CERO
    for categoria, importe in reales.items():
        tipo = CATEGORIAS.get(categoria, (None, "fijo"))[1]
        total[tipo] += importe
    return total


def _gastos_entre(s: Session, desde: date, hasta: date, abiertos: set[int]) -> dict[str, Decimal]:
    """Gastos del mes repartidos entre los días que se abre: cada día abierto del tramo suma su parte."""
    from .facturas import gastos_reales_del_mes  # aquí para no cargar la IA al arrancar Caja
    total = {t: CERO for t in TIPOS_GASTO}
    por_mes: dict[tuple[int, int], dict[str, Decimal]] = {}
    for d in _abiertos_entre(desde, hasta, abiertos):
        n = len(_abiertos_entre(*_mes(d), abiertos)) or 1
        if (d.year, d.month) not in por_mes:
            por_mes[(d.year, d.month)] = _gastos_mes(s, gastos_reales_del_mes(s, *_mes(d)))
        mensual = por_mes[(d.year, d.month)]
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
def ver_gastos(s: Session = Depends(sesion), _: Quien = Depends(permiso("cifras"))) -> dict:
    datos = _datos_gastos(s)
    s.commit()
    return datos


@router.put("/caja/gastos")
def guardar_gastos(datos: GastosDatos, s: Session = Depends(sesion), _: Quien = Depends(permiso("cifras_editar"))) -> dict:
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
    abiertos = Calendario(s, a)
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
                                     # las que pagan una factura de proveedor ya cuentan como gasto por su factura
                                     MovimientoCaja.id.not_in(select(FacturaProveedor.pago_caja_id).where(FacturaProveedor.pago_caja_id.is_not(None))),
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
    abiertos = Calendario(s, a)
    if not abiertos.abre(fecha):
        return None
    reparto = _gastos_entre(s, fecha, fecha, abiertos)
    gastos = sum(reparto.values(), CERO)
    pct_producto = CERO if reparto["producto"] else (a.pct_producto or CERO)
    margen = 1 - (pct_producto + (a.pct_comisiones or CERO)) / CIEN
    if margen <= 0:
        return None
    return _r(gastos / margen * (CIEN + IVA_GENERAL) / CIEN)


def _pesos(s: Session, fecha: date, cal: Calendario) -> dict[int, Decimal]:
    """Lo que factura de media cada día de la semana (últimos 6 meses, solo días normales abiertos con ventas):
    así un sábado no cuenta como un martes. Sin historia, todos pesan 1."""
    desde = fecha - timedelta(days=182)
    por_dia: dict[date, Decimal] = {}
    for v in _ventas(s, desde, fecha - timedelta(days=1)):
        d = v.fecha.astimezone(ZONA).date() if v.fecha.tzinfo else v.fecha.date()
        por_dia[d] = por_dia.get(d, CERO) + (v.total or CERO)
    sumas: dict[int, list[Decimal]] = {}
    for d, total in por_dia.items():
        if cal.abre(d) and not cal.media(d) and total > 0:
            sumas.setdefault(d.weekday(), []).append(total)
    medias = {w: sum(x, CERO) / len(x) for w, x in sumas.items() if len(x) >= 3}
    if not medias:
        return {w: Decimal(1) for w in range(7)}
    base = sum(medias.values(), CERO) / len(medias)
    return {w: (medias.get(w, base) / base) for w in range(7)}


def _peso_dia(d: date, cal: Calendario, pesos: dict[int, Decimal]) -> Decimal:
    if not cal.abre(d):
        return CERO
    return pesos[d.weekday()] * (Decimal("0.5") if cal.media(d) else 1)


def _peso_entre(desde: date, hasta: date, cal: Calendario, pesos: dict[int, Decimal]) -> Decimal:
    return sum((_peso_dia(desde + timedelta(days=i), cal, pesos) for i in range((hasta - desde).days + 1)), CERO)


def _marcha_mes(s: Session, fecha: date, a: AjustesBeneficio) -> dict:
    """Si sigues así: lo vendido hasta hoy entre lo que «suele» venderse hasta hoy (por día de la semana, con
    festivos y medias jornadas), aplicado al mes entero. El mes normal se escala igual, para que los meses
    anteriores sean comparables aunque tengan otros días."""
    cal = Calendario(s, a)
    pesos = _pesos(s, fecha, cal)
    inicio, fin = _mes(fecha)
    vendido = sum((v.total or CERO for v in _ventas(s, inicio, fecha)), CERO)
    peso_mes, peso_hecho = _peso_entre(inicio, fin, cal, pesos), _peso_entre(inicio, fecha, cal, pesos)
    total_dias = len(_abiertos_entre(inicio, fin, cal))
    transcurridos = len(_abiertos_entre(inicio, fecha, cal))
    prevision = vendido / peso_hecho * peso_mes if peso_hecho else None
    origen, normal = "a mano", a.mes_normal
    if normal is None:
        suma, peso, n, d = CERO, CERO, 0, inicio
        for _ in range(3):
            d = (d - timedelta(days=1)).replace(day=1)
            ventas_mes = sum((v.total or CERO for v in _ventas(s, *_mes(d))), CERO)
            if ventas_mes:
                suma, peso, n = suma + ventas_mes, peso + _peso_entre(*_mes(d), cal, pesos), n + 1
        normal = suma / peso * peso_mes if peso else None
        origen = (f"media de {n} {'mes' if n == 1 else 'meses'}, ajustada a los días de este mes" if n else "sin datos")
    noventa = _ventas(s, fecha - timedelta(days=90), fecha)
    ticket = sum((v.total or CERO for v in noventa), CERO) / len(noventa) if noventa else None
    falta = (normal - prevision) if normal is not None and prevision is not None else None
    quedan = [x for x in _abiertos_entre(fecha + timedelta(days=1), fin, cal)] if fecha < fin else []
    restantes = len(quedan)
    citas = math.ceil(falta / ticket) if falta and falta > 0 and ticket else 0
    especiales = []
    for i in range((fin - inicio).days + 1):
        d = inicio + timedelta(days=i)
        if cal.festivo(d) and d.weekday() in cal.semana:
            especiales.append({"fecha": d.isoformat(), "tipo": "festivo", "nombre": cal.festivo(d)})
        elif cal.media(d) and cal.abre(d):
            especiales.append({"fecha": d.isoformat(), "tipo": "media", "nombre": cal.media(d)})
    nombres = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    return {"mes": inicio.isoformat(), "vendido": _r(vendido), "dias_abiertos": total_dias,
            "dia_abierto": transcurridos, "dias_restantes": restantes,
            "medias_restantes": sum(1 for x in quedan if cal.media(x)), "dias_especiales": especiales,
            "pesos": {nombres[w]: round(float(p), 2) for w, p in pesos.items() if w in cal.semana},
            "mes_normal": _r(normal) if normal is not None else None, "mes_normal_origen": origen,
            "prevision": _r(prevision) if prevision is not None else None,
            "diferencia": _r(-falta) if falta is not None else None,
            "ticket_medio": _r(ticket) if ticket else None, "citas_que_faltan": citas,
            "citas_al_dia": round(citas / restantes, 1) if citas and restantes else None}


# --- Calendario del centro (festivos y medias jornadas) ---------------------------------

HORA_RE = r"^(|([01][0-9]|2[0-3]):[0-5][0-9])$"


class DiaEspecialDatos(BaseModel):
    fecha: date | None = None
    mes_dia: str = Field("", pattern=r"^(|(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01]))$")
    tipo: str = Field(pattern="^(festivo|media)$")
    nombre: str = Field("", max_length=120)
    hora_apertura: str = Field("", pattern=HORA_RE)
    hora_cierre: str = Field("", pattern=HORA_RE)


class CalendarioDatos(BaseModel):
    dias: list[DiaEspecialDatos] = Field(default_factory=list, max_length=300)


def _lista_calendario(s: Session) -> dict:
    dias = sorted(s.scalars(select(DiaEspecial)), key=lambda d: (d.fecha is not None, d.fecha or date.min, d.mes_dia))
    return {"dias": [{"fecha": d.fecha.isoformat() if d.fecha else None, "mes_dia": d.mes_dia, "tipo": d.tipo,
                      "nombre": d.nombre,
                      "hora_apertura": d.hora_apertura or "", "hora_cierre": d.hora_cierre or ""} for d in dias]}


@router.get("/caja/calendario")
def ver_calendario(s: Session = Depends(sesion), _: Quien = Depends(permiso("cifras"))) -> dict:
    return _lista_calendario(s)


@router.put("/caja/calendario")
def guardar_calendario(datos: CalendarioDatos, s: Session = Depends(sesion), _: Quien = Depends(permiso("cifras_editar"))) -> dict:
    if any(bool(d.fecha) == bool(d.mes_dia) for d in datos.dias):
        raise HTTPException(422, "Cada día lleva una fecha o un día del año («12-24»), no las dos cosas")
    for d in s.scalars(select(DiaEspecial)):
        s.delete(d)
    s.flush()
    for d in datos.dias:
        if d.hora_apertura and d.hora_cierre and d.hora_apertura >= d.hora_cierre:
            raise HTTPException(422, "La hora de cierre tiene que ser posterior a la de apertura")
        s.add(DiaEspecial(fecha=d.fecha, mes_dia=d.mes_dia, tipo=d.tipo, nombre=d.nombre.strip(),
                          hora_apertura=d.hora_apertura if d.tipo == "media" else "",
                          hora_cierre=d.hora_cierre if d.tipo == "media" else ""))
    s.commit()
    return _lista_calendario(s)


@router.get("/caja/beneficio")
def beneficio(fecha: date | None = None, vista: str = "dia", s: Session = Depends(sesion),
              _: Quien = Depends(permiso("cifras"))) -> dict:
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
