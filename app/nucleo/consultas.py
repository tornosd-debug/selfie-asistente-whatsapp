"""Consultas con IA en Estadísticas (solo administración): se pide en lenguaje normal («ventas por empleada de
marzo», «qué servicios dieron más en 2023»), la IA pregunta lo que falte (fechas, agrupación, con o sin IVA…),
lo calcula con herramientas que solo LEEN la base de datos y deja el resultado como tabla que se descarga en Excel.

Fuentes: ventas de Koibox (copia + JSON), histórico de Flowww (2022-2023) y citas copiadas.
Reglas de david:
- UVA nunca cuenta en informes por trabajadora (ni como venta ni como producción): se excluye al agrupar o filtrar
  por empleada.
- En las ventas de la copia JSON de Koibox solo el total del ticket es exacto; el importe de cada línea es un
  reparto estimado. La IA debe avisarlo y el Excel lo lleva en una hoja de notas.
- A la IA no llegan móvil, email, DNI, información clínica ni notas; el móvil sí va en la tabla que se descarga
  (listas de clientes perdidos y cumpleaños), que genera el servidor sin pasar por la IA.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from .api import Quien, sesion, solo_admin, permiso
from .buscador import MAX_VUELTAS, ZONA, _limitar, cliente_claude
from .estadisticas import YA_NO, _importe, _local, _rango, clientas_perdidas, cumpleanos, es_uva
from .modelos import Cita, FlowwwLinea, LineaVenta, Profesional, Venta
from .nuevas import es_de_olivia

log = logging.getLogger("selfie.nucleo.consultas")
router = APIRouter(prefix="/api/v1", tags=["consultas"])

MAX_FILAS = 20000          # filas de una tabla (las que caben en un Excel cómodo)
FILAS_PARA_IA = 40         # lo que la IA ve de cada tabla; el resto va al Excel sin pasar por ella
ORIGEN_ESTIMADO = ("koibox_json", "koibox_api")
_RE_UVA_TEXTO = re.compile(r"\buva\b", re.IGNORECASE)
_RE_EXCEL = re.compile(r"excel|xlsx?\b|hoja de c[aá]lculo|descarg|exporta", re.IGNORECASE)

DIM_VENTAS = {"mes", "dia", "anio", "empleada", "familia", "servicio", "tipo", "forma_pago", "cliente"}
DIM_FLOWWW = {"mes", "dia", "anio", "familia", "producto", "tipo", "vendedor", "profesional"}
DIM_CITAS = {"mes", "dia", "anio", "empleada", "estado", "servicio"}
ETIQUETAS = {"mes": "Mes", "dia": "Día", "anio": "Año", "empleada": "Empleada", "familia": "Familia",
             "servicio": "Servicio", "tipo": "Tipo", "forma_pago": "Forma de pago", "cliente": "Cliente",
             "producto": "Producto", "vendedor": "Vendedor", "profesional": "Profesional", "estado": "Estado"}

INSTRUCCIONES = """\
Eres el analista de datos de OlivIA, el programa de gestión del centro de estética Selfie Beauty (Sevilla). Te escribe
la administración desde la pantalla Estadísticas. Contesta en español, corto y directo, sin saludos, y deja el
resultado en una tabla que se pueda pasar a Excel.

Cómo trabajar:
- Si falta algo para poder hacerlo bien, PREGUNTA antes de consultar (una sola pregunta corta con las opciones, sin
  inventar): el periodo (fechas desde-hasta), cómo agrupar (por mes, empleada, familia, servicio…), si los importes
  son con o sin IVA, y de qué fuente (Koibox, Flowww 2022-2023 o las dos). Si el periodo ya está claro o el usuario lo
  da en su frase («marzo de 2026»), no lo repitas. La pantalla puede traer unas fechas seleccionadas: son una pista,
  no una respuesta; si la petición no menciona fechas, confírmalas.
- Las fechas relativas («el mes pasado», «este año») se calculan desde la fecha actual que va en cada mensaje.
- Todas las cifras salen de las herramientas; nunca te las inventes. Si una consulta sale vacía, dilo y comprueba la
  cobertura de datos (viene en cada resultado) antes de concluir que no hubo ventas.
- Cuando la persona quiera Excel, una hoja o descargar, llama a preparar_excel con la tabla (tabla_id) y un título.
  Puedes preparar varias tablas. Di en una línea qué lleva cada una; no repitas todas las filas en el texto (en el
  texto, como mucho las 5-10 principales o los totales).
- Es solo lectura: no puedes cambiar nada.

Reglas de datos (obligatorias):
- UVA nunca cuenta en informes por trabajadora: las herramientas ya lo excluyen al agrupar o filtrar por empleada;
  si la tabla lo ha excluido, dilo en una frase.
- En las ventas importadas de Koibox (copia JSON) solo el total del ticket es exacto; el importe de cada línea es un
  reparto estimado por precio de catálogo. Cuando el resultado traiga «aviso_estimado», díselo a la persona (las
  cifras por empleada, familia, servicio o tipo son aproximadas; el total del periodo y por mes o forma de pago es
  exacto).
- Con IVA es el total cobrado; sin IVA, la base imponible.
- El histórico de Flowww (2022-2023, el programa anterior) es otra fuente: no se suma a la de Koibox sin decirlo.
  Una persona puede aparecer con distinto nombre en cada programa.
- Las citas creadas dentro de OlivIA no se cuentan (igual que en Estadísticas), para no duplicar lo que está en Koibox."""

HERRAMIENTAS = [
    {"name": "ventas", "description": (
        "Ventas de Koibox (copia de cada 15 min y JSON importado) entre dos fechas, por líneas de ticket. Con "
        "agrupar_por devuelve una fila por grupo con importe, unidades y tickets; sin él, el detalle línea a línea. "
        "Dimensiones: " + ", ".join(sorted(DIM_VENTAS)) + ". Agrupar o filtrar por empleada excluye UVA."),
     "input_schema": {"type": "object", "properties": {
         "desde": {"type": "string", "description": "AAAA-MM-DD"}, "hasta": {"type": "string", "description": "AAAA-MM-DD"},
         "agrupar_por": {"type": "array", "items": {"type": "string"}, "description": "hasta 3 dimensiones"},
         "con_iva": {"type": "boolean", "description": "true = con IVA (por defecto)"},
         "empleada": {"type": "string", "description": "filtro: quien realizó el servicio"},
         "familia": {"type": "string"}, "texto": {"type": "string", "description": "filtro: parte del nombre del concepto"},
         "tipo": {"type": "string", "description": "servicio, producto, bono, pack, tarjeta_regalo…"},
         "forma_pago": {"type": "string"}}, "required": ["desde", "hasta"]}},
    {"name": "ventas_flowww", "description": (
        "Histórico de Flowww (programa anterior a Koibox, 2022-2023): líneas de ticket. Igual que «ventas», con "
        "dimensiones: " + ", ".join(sorted(DIM_FLOWWW)) + ". Agrupar o filtrar por vendedor/profesional excluye UVA."),
     "input_schema": {"type": "object", "properties": {
         "desde": {"type": "string"}, "hasta": {"type": "string"},
         "agrupar_por": {"type": "array", "items": {"type": "string"}},
         "con_iva": {"type": "boolean"}, "vendedor": {"type": "string"}, "profesional": {"type": "string"},
         "familia": {"type": "string"}, "texto": {"type": "string", "description": "parte del nombre del producto"}},
         "required": ["desde", "hasta"]}},
    {"name": "citas", "description": (
        "Número de citas en agenda entre dos fechas, agrupadas por: " + ", ".join(sorted(DIM_CITAS)) + "."),
     "input_schema": {"type": "object", "properties": {
         "desde": {"type": "string"}, "hasta": {"type": "string"},
         "agrupar_por": {"type": "array", "items": {"type": "string"}},
         "empleada": {"type": "string"}, "estado": {"type": "string"}}, "required": ["desde", "hasta"]}},
    {"name": "clientes_lista", "description": (
        "Lista de clientes: «perdidos» (llevan `meses` sin venir y tienen al menos `minimo_visitas` visitas, ordenados "
        "por lo gastado) o «cumpleanos» de un mes (1-12)."),
     "input_schema": {"type": "object", "properties": {
         "lista": {"type": "string", "enum": ["perdidos", "cumpleanos"]}, "meses": {"type": "integer"},
         "minimo_visitas": {"type": "integer"}, "mes": {"type": "integer"}}, "required": ["lista"]}},
    {"name": "preparar_excel", "description": (
        "Marca una tabla ya calculada para que la persona la descargue en Excel. Úsala cuando pida Excel, hoja de "
        "cálculo o descargar."),
     "input_schema": {"type": "object", "properties": {
         "tabla_id": {"type": "string"}, "titulo": {"type": "string", "description": "Título corto de la hoja"}},
         "required": ["tabla_id"]}},
]


class Turno(BaseModel):
    rol: str = Field(pattern="^(usuario|olivia)$")
    texto: str = Field(max_length=3000)


class Consulta(BaseModel):
    texto: str = Field(min_length=2, max_length=800)
    desde: str = Field(default="", max_length=10)   # fechas elegidas en la pantalla (solo una pista)
    hasta: str = Field(default="", max_length=10)
    historial: list[Turno] = Field(default_factory=list, max_length=12)


# --- Tablas ---------------------------------------------------------------------------

class Tabla:
    def __init__(self, id_: str, titulo: str, columnas: list[str], filas: list[list], notas: list[str],
                 ocultas: tuple[str, ...] = ()):
        self.id, self.titulo, self.columnas, self.filas, self.notas, self.ocultas = id_, titulo, columnas, filas, notas, ocultas

    def para_ia(self, extra: dict | None = None) -> dict:
        """Lo que ve la IA: sin columnas privadas y solo las primeras filas."""
        vistas = [i for i, c in enumerate(self.columnas) if c not in self.ocultas]
        return {"tabla_id": self.id, "columnas": [self.columnas[i] for i in vistas], "filas_totales": len(self.filas),
                "filas": [[f[i] for i in vistas] for f in self.filas[:FILAS_PARA_IA]],
                "recortado_para_ti": len(self.filas) > FILAS_PARA_IA, "notas": self.notas, **(extra or {})}

    def completa(self) -> dict:
        return {"id": self.id, "titulo": self.titulo, "columnas": self.columnas, "filas": self.filas,
                "notas": self.notas}


def _num(x) -> float:
    return round(float(x or 0), 2)


def _fecha(texto: str | None) -> date | None:
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _plano(t: str) -> str:
    from .buscador import _sin_tildes
    return _sin_tildes(t or "")


def _dimensiones(pedidas, validas: set[str]) -> list[str] | str:
    dims = []
    for d in (pedidas or [])[:3]:
        d = _plano(str(d)).replace(" ", "_")
        if d not in validas:
            return f"«{d}» no vale para agrupar; usa: {', '.join(sorted(validas))}"
        if d not in dims:
            dims.append(d)
    return dims


def _clave_fecha(d: date, dim: str) -> str:
    return {"mes": d.strftime("%Y-%m"), "dia": d.isoformat(), "anio": str(d.year)}[dim]


def _limitar_filas(filas: list[list], notas: list[str]) -> list[list]:
    if len(filas) > MAX_FILAS:
        notas.append(f"La tabla se ha recortado a {MAX_FILAS} filas de {len(filas)}; acota las fechas o agrupa más.")
        return filas[:MAX_FILAS]
    return filas


# --- Consultas -------------------------------------------------------------------------

def consulta_ventas(s: Session, e: dict, nuevo_id) -> tuple[Tabla | None, dict]:
    desde, hasta = _fecha(e.get("desde")), _fecha(e.get("hasta"))
    if desde is None or hasta is None:
        return None, {"error": "Fechas no válidas (AAAA-MM-DD)"}
    dims = _dimensiones(e.get("agrupar_por"), DIM_VENTAS)
    if isinstance(dims, str):
        return None, {"error": dims}
    try:
        ini, fin = _rango(desde, hasta)
    except HTTPException as ex:
        return None, {"error": ex.detail}
    con_iva = e.get("con_iva", True) is not False
    nombres = {pid: (n if (activa or n == "UVA") else YA_NO)
               for pid, n, activa in s.execute(select(Profesional.id, Profesional.nombre, Profesional.activa))}
    filtro_empleada = _plano(e["empleada"]) if e.get("empleada") else ""
    notas: list[str] = []
    por_empleada = "empleada" in dims or bool(filtro_empleada)

    q = (select(Venta.ticket, Venta.fecha, Venta.origen, Venta.forma_pago, Venta.nombre_clienta,
                LineaVenta.concepto, LineaVenta.categoria, LineaVenta.tipo, LineaVenta.realizada_por_id,
                LineaVenta.cantidad, LineaVenta.total, LineaVenta.subtotal, LineaVenta.cuota)
         .join(LineaVenta, LineaVenta.venta_id == Venta.id)
         .where(Venta.fecha >= ini, Venta.fecha < fin, es_de_olivia(Venta.origen)).order_by(Venta.fecha, Venta.id))
    filas_db = s.execute(q).all()
    cobertura = s.execute(select(func.min(Venta.fecha), func.max(Venta.fecha)).where(es_de_olivia(Venta.origen))).one()

    grupos: dict[tuple, dict] = {}
    detalle: list[list] = []
    estimado = False
    uva_fuera = 0
    for r in filas_db:
        linea = type("L", (), {"concepto": r.concepto, "categoria": r.categoria})
        uva = es_uva(linea)
        empleada = nombres.get(r.realizada_por_id, "Sin indicar")
        if por_empleada and uva:
            uva_fuera += 1
            continue
        if filtro_empleada and filtro_empleada not in _plano(empleada):
            continue
        if e.get("familia") and _plano(e["familia"]) not in _plano(r.categoria):
            continue
        if e.get("texto") and _plano(e["texto"]) not in _plano(r.concepto):
            continue
        if e.get("tipo") and _plano(e["tipo"]) != _plano(r.tipo):
            continue
        if e.get("forma_pago") and _plano(e["forma_pago"]) not in _plano(r.forma_pago):
            continue
        importe = _importe(r.total, r.subtotal, r.cuota, con_iva)
        local = _local(r.fecha).date()
        if r.origen in ORIGEN_ESTIMADO:
            estimado = True
        valores = {"mes": _clave_fecha(local, "mes"), "dia": _clave_fecha(local, "dia"),
                   "anio": _clave_fecha(local, "anio"), "empleada": empleada,
                   "familia": r.categoria or "Sin categoría", "servicio": r.concepto, "tipo": r.tipo or "Sin tipo",
                   "forma_pago": (r.forma_pago or "Sin indicar").strip() or "Sin indicar",
                   "cliente": r.nombre_clienta or "Sin nombre"}
        if dims:
            g = grupos.setdefault(tuple(valores[d] for d in dims),
                                  {"importe": 0.0, "unidades": 0.0, "tickets": set()})
            g["importe"] += importe
            g["unidades"] += float(r.cantidad or 1)
            g["tickets"].add(r.ticket)
        else:
            detalle.append([local.isoformat(), r.ticket, valores["cliente"], r.concepto, valores["familia"],
                            valores["tipo"], empleada, float(r.cantidad or 1), _num(importe)])

    if dims:
        columnas = [ETIQUETAS[d] for d in dims] + ["Importe (con IVA)" if con_iva else "Importe (sin IVA)",
                                                    "Unidades", "Tickets"]
        filas = [[*k, _num(g["importe"]), _num(g["unidades"]), len(g["tickets"])]
                 for k, g in sorted(grupos.items(), key=lambda kv: kv[0])]
        total_importe = sum(g["importe"] for g in grupos.values())
        tickets_distintos = len(set().union(*(g["tickets"] for g in grupos.values()))) if grupos else 0
    else:
        columnas = ["Fecha", "Ticket", "Cliente", "Concepto", "Familia", "Tipo", "Empleada", "Unidades",
                    "Importe (con IVA)" if con_iva else "Importe (sin IVA)"]
        filas = detalle
        total_importe = sum(f[-1] for f in detalle)
        tickets_distintos = len({f[1] for f in detalle})
    if uva_fuera:
        notas.append(f"UVA excluido: {uva_fuera} líneas, porque UVA no cuenta en informes por trabajadora.")
    aviso = None
    if estimado and (not dims or set(dims) & {"empleada", "familia", "servicio", "tipo"}):
        aviso = ("En las ventas importadas de Koibox (copia JSON) solo el total del ticket es exacto: el importe de "
                 "cada línea es un reparto estimado por precio de catálogo, así que las cifras por empleada, familia, "
                 "servicio o tipo son aproximadas.")
        notas.append(aviso)
    notas.append("Fuente: ventas de Koibox en OlivIA. Las devoluciones (tickets R) restan.")
    notas = notas[:]
    filas = _limitar_filas(filas, notas)
    t = Tabla(nuevo_id(), "Ventas", columnas, filas, notas)
    return t, t.para_ia({"periodo": [desde.isoformat(), hasta.isoformat()], "con_iva": con_iva,
                         "total_importe": _num(total_importe), "tickets_distintos": tickets_distintos,
                         "aviso_estimado": aviso,
                         "cobertura": [_local(cobertura[0]).date().isoformat() if cobertura[0] else None,
                                       _local(cobertura[1]).date().isoformat() if cobertura[1] else None]})


def consulta_flowww(s: Session, e: dict, nuevo_id) -> tuple[Tabla | None, dict]:
    desde, hasta = _fecha(e.get("desde")), _fecha(e.get("hasta"))
    if desde is None or hasta is None or hasta < desde:
        return None, {"error": "Fechas no válidas (AAAA-MM-DD)"}
    dims = _dimensiones(e.get("agrupar_por"), DIM_FLOWWW)
    if isinstance(dims, str):
        return None, {"error": dims}
    con_iva = e.get("con_iva", True) is not False
    por_persona = bool({"vendedor", "profesional"} & set(dims)) or bool(e.get("vendedor") or e.get("profesional"))
    notas: list[str] = []
    q = select(FlowwwLinea).where(FlowwwLinea.fecha >= desde, FlowwwLinea.fecha <= hasta).order_by(FlowwwLinea.fecha)
    cobertura = s.execute(select(func.min(FlowwwLinea.fecha), func.max(FlowwwLinea.fecha))).one()
    grupos: dict[tuple, dict] = {}
    detalle: list[list] = []
    uva_fuera = 0
    for r in s.scalars(q):
        if por_persona and _RE_UVA_TEXTO.search(f"{r.producto} {r.familia}"):
            uva_fuera += 1
            continue
        if e.get("vendedor") and _plano(e["vendedor"]) not in _plano(r.vendedor):
            continue
        if e.get("profesional") and _plano(e["profesional"]) not in _plano(r.profesional):
            continue
        if e.get("familia") and _plano(e["familia"]) not in _plano(r.familia):
            continue
        if e.get("texto") and _plano(e["texto"]) not in _plano(r.producto):
            continue
        importe = float(r.total or 0) if con_iva or r.base is None else float(r.base)
        valores = {"mes": _clave_fecha(r.fecha, "mes"), "dia": _clave_fecha(r.fecha, "dia"),
                   "anio": _clave_fecha(r.fecha, "anio"), "familia": r.familia or "Sin familia",
                   "producto": r.producto, "tipo": r.tipo or "Sin tipo", "vendedor": r.vendedor or "Sin indicar",
                   "profesional": r.profesional or "Sin indicar"}
        if dims:
            g = grupos.setdefault(tuple(valores[d] for d in dims), {"importe": 0.0, "unidades": 0.0, "tickets": set()})
            g["importe"] += importe
            g["unidades"] += float(r.unidades or 1)
            g["tickets"].add(r.ticket)
        else:
            detalle.append([r.fecha.isoformat(), r.ticket, r.producto, r.familia, r.tipo, r.vendedor, r.profesional,
                            float(r.unidades or 1), _num(importe)])
    etiqueta_importe = "Importe (con IVA)" if con_iva else "Importe (sin IVA)"
    if dims:
        columnas = [ETIQUETAS[d] for d in dims] + [etiqueta_importe, "Unidades", "Tickets"]
        filas = [[*k, _num(g["importe"]), _num(g["unidades"]), len(g["tickets"])] for k, g in sorted(grupos.items())]
        total_importe = sum(g["importe"] for g in grupos.values())
        tickets_distintos = len(set().union(*(g["tickets"] for g in grupos.values()))) if grupos else 0
    else:
        columnas = ["Fecha", "Ticket", "Producto", "Familia", "Tipo", "Vendedor", "Profesional", "Unidades",
                    etiqueta_importe]
        filas = detalle
        total_importe = sum(f[-1] for f in detalle)
        tickets_distintos = len({f[1] for f in detalle})
    if uva_fuera:
        notas.append(f"UVA excluido: {uva_fuera} líneas, porque UVA no cuenta en informes por trabajadora.")
    notas.append("Fuente: histórico de Flowww (programa anterior a Koibox). Los nombres del equipo son los de Flowww.")
    filas = _limitar_filas(filas, notas)
    t = Tabla(nuevo_id(), "Ventas Flowww", columnas, filas, notas)
    return t, t.para_ia({"periodo": [desde.isoformat(), hasta.isoformat()], "con_iva": con_iva,
                         "total_importe": _num(total_importe), "tickets_distintos": tickets_distintos,
                         "cobertura": [cobertura[0].isoformat() if cobertura[0] else None,
                                       cobertura[1].isoformat() if cobertura[1] else None]})


def consulta_citas(s: Session, e: dict, nuevo_id) -> tuple[Tabla | None, dict]:
    from sqlalchemy.orm import selectinload
    desde, hasta = _fecha(e.get("desde")), _fecha(e.get("hasta"))
    if desde is None or hasta is None or hasta < desde or (hasta - desde).days > 3 * 366:
        return None, {"error": "Fechas no válidas (AAAA-MM-DD, como mucho tres años)"}
    dims = _dimensiones(e.get("agrupar_por") or ["mes"], DIM_CITAS)
    if isinstance(dims, str):
        return None, {"error": dims}
    q = (select(Cita).options(selectinload(Cita.estado), selectinload(Cita.profesional), selectinload(Cita.servicios))
         .where(Cita.fecha >= desde, Cita.fecha <= hasta, Cita.borrada_en_koibox.is_(False), es_de_olivia(Cita.origen)))
    cuenta: dict[tuple, int] = defaultdict(int)
    for c in s.scalars(q):
        emp = c.profesional.nombre if c.profesional else "Sin indicar"
        est = c.estado.nombre if c.estado else "Sin estado"
        if e.get("empleada") and _plano(e["empleada"]) not in _plano(emp):
            continue
        if e.get("estado") and _plano(e["estado"]) not in _plano(est):
            continue
        servs = [x.nombre for x in c.servicios] or ["Sin servicio"] if "servicio" in dims else [None]
        for sv in servs:
            valores = {"mes": _clave_fecha(c.fecha, "mes"), "dia": _clave_fecha(c.fecha, "dia"),
                       "anio": _clave_fecha(c.fecha, "anio"), "empleada": emp, "estado": est, "servicio": sv}
            cuenta[tuple(valores[d] for d in dims)] += 1
    notas = ["Fuente: citas de la agenda copiadas de Koibox (sin las creadas dentro de OlivIA)."]
    if "servicio" in dims:
        notas.append("Una cita con varios servicios cuenta una vez en cada uno.")
    filas = _limitar_filas([[*k, n] for k, n in sorted(cuenta.items())], notas)
    t = Tabla(nuevo_id(), "Citas", [ETIQUETAS[d] for d in dims] + ["Citas"], filas, notas)
    return t, t.para_ia({"periodo": [desde.isoformat(), hasta.isoformat()], "total_citas": sum(cuenta.values())})


def consulta_clientes(s: Session, e: dict, nuevo_id) -> tuple[Tabla | None, dict]:
    if e.get("lista") == "cumpleanos":
        mes = int(e.get("mes") or date.today().month)
        if not 1 <= mes <= 12:
            return None, {"error": "El mes va de 1 a 12"}
        datos = cumpleanos(mes=mes, _=None, s=s)
        filas = [[c["dia"], c["nombre"], c["movil"] or "", "Sí" if c["acepta_publicidad"] else "No",
                  c["ultima_visita"] or ""] for c in datos]
        t = Tabla(nuevo_id(), f"Cumpleaños mes {mes}", ["Día", "Cliente", "Móvil", "Acepta publicidad", "Última visita"],
                  filas, ["OlivIA no escribe a nadie sola: una campaña la decide la administración."], ocultas=("Móvil",))
        return t, t.para_ia()
    meses = max(2, min(int(e.get("meses") or 6), 36))
    visitas = max(1, min(int(e.get("minimo_visitas") or 2), 50))
    datos = clientas_perdidas(meses=meses, minimo_visitas=visitas, limite=MAX_FILAS, _=None, s=s)
    filas = [[c["nombre"], c["movil"] or "", c["ultima_visita"], c["visitas"], c["gastado"],
              "Sí" if c["acepta_publicidad"] else "No"] for c in datos["clientas"]]
    t = Tabla(nuevo_id(), "Clientes perdidos", ["Cliente", "Móvil", "Última visita", "Visitas", "Gastado", "Acepta publicidad"],
              filas, [f"Llevan {meses} meses o más sin venir y tienen {visitas} visitas o más. OlivIA no les escribe."],
              ocultas=("Móvil",))
    return t, t.para_ia({"clientes_en_total": datos["total"]})


# --- Excel ---------------------------------------------------------------------------------

_RE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def construir_excel(titulo: str, columnas: list[str], filas: list[list], notas: list[str]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\\/*?:\[\]]", " ", titulo or "Consulta")[:31] or "Consulta"
    ws.append(columnas)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2B2B2B")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    dinero = {i for i, c in enumerate(columnas) if re.search(r"importe|gastado|€|total", c, re.IGNORECASE)}
    for fila in filas:
        celdas = []
        for v in fila:
            if isinstance(v, str) and _RE_ISO.match(v):
                try:
                    v = date.fromisoformat(v)
                except ValueError:
                    pass
            celdas.append(v)
        ws.append(celdas)
    for fila in ws.iter_rows(min_row=2):
        for i, c in enumerate(fila):
            if isinstance(c.value, str):
                c.data_type = "s"  # un texto que empiece por «=» no se convierte en fórmula
            elif isinstance(c.value, datetime | date):
                c.number_format = "dd/mm/yyyy"
            elif isinstance(c.value, (int, float, Decimal)) and i in dinero:
                c.number_format = '#,##0.00 "€"'
    for i, c in enumerate(columnas, start=1):
        ancho = max([len(str(c))] + [len(str(f[i - 1])) for f in filas[:300] if i - 1 < len(f)])
        ws.column_dimensions[get_column_letter(i)].width = min(max(ancho + 2, 10), 55)
    ws.freeze_panes = "A2"
    if filas:
        ws.auto_filter.ref = ws.dimensions
    if notas:
        hoja = wb.create_sheet("Notas")
        hoja.column_dimensions["A"].width = 120
        hoja.append([f"Generado por OlivIA el {datetime.now(ZONA):%d/%m/%Y %H:%M}"])
        for n in notas:
            hoja.append([n])
        for r in hoja.iter_rows():
            for c in r:
                c.data_type = "s"
                c.alignment = Alignment(wrap_text=True, vertical="top")
    sal = io.BytesIO()
    wb.save(sal)
    return sal.getvalue()


class ExcelPedido(BaseModel):
    titulo: str = Field(default="Consulta", max_length=80)
    columnas: list[str] = Field(min_length=1, max_length=30)
    filas: list[list] = Field(max_length=MAX_FILAS)
    notas: list[str] = Field(default_factory=list, max_length=10)


@router.post("/consultas/excel")
def excel(p: ExcelPedido, _: Quien = Depends(permiso("cifras"))) -> Response:
    """Pasa a .xlsx la tabla que la pantalla ya tiene (sin volver a consultar ni a gastar IA)."""
    for f in p.filas:
        if len(f) > len(p.columnas):
            raise HTTPException(422, "Una fila tiene más celdas que columnas")
        for v in f:
            if not (v is None or isinstance(v, (str, int, float, bool))) or (isinstance(v, str) and len(v) > 2000):
                raise HTTPException(422, "Dato no válido en la tabla")
    contenido = construir_excel(p.titulo, p.columnas, p.filas, [n[:1000] for n in p.notas])
    nombre = re.sub(r"[^A-Za-z0-9_-]+", "_", _plano(p.titulo)).strip("_") or "consulta"
    return Response(contenido, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nombre)}_{date.today():%Y-%m-%d}.xlsx"})


# --- Bucle con Claude -----------------------------------------------------------------------

CONSULTAS = {"ventas": consulta_ventas, "ventas_flowww": consulta_flowww, "citas": consulta_citas,
             "clientes_lista": consulta_clientes}


def responder(s: Session, q: Quien, c: Consulta, claude: anthropic.Anthropic, modelo: str) -> dict:
    system = [{"type": "text", "text": INSTRUCCIONES, "cache_control": {"type": "ephemeral"}}]
    ahora = datetime.now(ZONA)
    pista = f" · fechas elegidas en pantalla: {c.desde} a {c.hasta}" if _fecha(c.desde) and _fecha(c.hasta) else ""
    contexto = f"[{ahora:%A %Y-%m-%d %H:%M}{pista}]"
    mensajes: list[dict] = []
    for t in c.historial[-10:]:
        rol = "user" if t.rol == "usuario" else "assistant"
        if mensajes and mensajes[-1]["role"] == rol:
            mensajes[-1]["content"] += "\n" + t.texto
        elif mensajes or rol == "user":
            mensajes.append({"role": rol, "content": t.texto})
    if mensajes and mensajes[-1]["role"] == "user":
        mensajes.pop()
    mensajes.append({"role": "user", "content": f"{contexto}\n{c.texto}"})

    tablas: dict[str, Tabla] = {}
    marcadas: dict[str, str] = {}

    def nuevo_id() -> str:
        return f"t{len(tablas) + 1}"

    def respuesta(texto: str) -> dict:
        ids = list(marcadas)
        if not ids and tablas and _RE_EXCEL.search(c.texto):
            ids = [list(tablas)[-1]]  # pidió Excel y la IA no lo marcó: la última tabla
        salida = []
        for i in ids:
            t = tablas[i]
            d = t.completa()
            d["titulo"] = marcadas.get(i) or t.titulo
            salida.append(d)
        return {"texto": texto, "tablas": salida}

    for _ in range(MAX_VUELTAS + 3):
        try:
            resp = claude.messages.create(model=modelo, max_tokens=1500, system=system, tools=HERRAMIENTAS,
                                          messages=mensajes)
        except anthropic.APIError as e:
            log.exception("Error de Claude en consultas: %s", e)
            raise HTTPException(502, "La IA no responde ahora mismo; prueba en un rato") from e
        usos = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not usos:
            texto = "".join(b.text for b in resp.content if b.type == "text").strip()
            return respuesta(texto or "No he podido sacar nada con eso; ¿puedes concretar el periodo y qué quieres ver?")
        mensajes.append({"role": "assistant", "content": [b.model_dump(mode="json", exclude_none=True)
                                                           for b in resp.content]})
        resultados = []
        for u in usos:
            entrada = dict(u.input or {})
            try:
                if u.name in CONSULTAS:
                    tabla, salida = CONSULTAS[u.name](s, entrada, nuevo_id)
                    if tabla is not None:
                        tablas[tabla.id] = tabla
                elif u.name == "preparar_excel":
                    i = str(entrada.get("tabla_id", ""))
                    if i not in tablas:
                        salida = {"error": "Esa tabla no existe; usa el tabla_id que devolvió la consulta"}
                    else:
                        marcadas[i] = str(entrada.get("titulo") or tablas[i].titulo)[:80]
                        salida = {"ok": True, "mensaje": "La persona verá el botón para descargar el Excel"}
                else:
                    salida = {"error": "Herramienta desconocida"}
            except Exception:  # noqa: BLE001 - una consulta rota no tumba la conversación
                log.exception("Herramienta %s de consultas", u.name)
                s.rollback()
                salida = {"error": "No se pudo consultar"}
            resultados.append({"type": "tool_result", "tool_use_id": u.id,
                               "content": json.dumps(salida, ensure_ascii=False, default=str)})
        mensajes.append({"role": "user", "content": resultados})
    return respuesta("La consulta es demasiado larga de resolver; pídemela por partes.")


@router.post("/consultas")
def consultar(c: Consulta, q: Quien = Depends(permiso("cifras")), s: Session = Depends(sesion),
              claude: anthropic.Anthropic = Depends(cliente_claude)) -> dict:
    _limitar(f"consultas-{q.usuaria_id}")
    modelo = os.environ.get("CONSULTAS_MODEL") or os.environ.get("CLAUDE_MODEL", Settings.claude_model)
    return responder(s, q, c, claude, modelo)
