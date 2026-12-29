"""Buscador con IA de la app del equipo: una barra fija arriba donde se pregunta en lenguaje normal
(«citas de Maite mañana», «cómo hago un arqueo», «abre la ficha de Rosario»).

Claude (modelo barato, el de CLAUDE_MODEL) contesta con herramientas que solo LEEN la base de datos
de OlivIA, y puede proponer botones para ir a una pantalla (abrir una ficha, ir a un día de la agenda…).

Privacidad: a la IA nunca llegan el DNI, la información clínica ni las notas de la ficha o de la cita
(pueden llevar datos de salud). Permisos: las cifras económicas solo se dan a administración, igual
que en la pantalla de Estadísticas.
"""

from __future__ import annotations

import json
import logging
import os
import time
import unicodedata
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..config import Settings
from .api import Quien, _consulta_citas, quien, sesion
from .permisos import puede
from .modelos import Cita, Clienta, Profesional, Servicio
from .sync import normalizar_movil

log = logging.getLogger("selfie.nucleo.buscador")
router = APIRouter(prefix="/api/v1", tags=["buscador"])
ZONA = ZoneInfo("Europe/Madrid")
MAX_VUELTAS = 5
POR_MINUTO = 20  # preguntas por persona y minuto (para que un fallo no dispare el gasto)

MANUAL = """\
Pantallas de OlivIA (menú de arriba) y cómo se usan:
- Chat: conversaciones de WhatsApp (y otros canales). A la izquierda la lista; en el centro el chat; a la derecha la ficha
  del cliente. Asterisco azul = chat unido a una ficha; rojo = sin ficha (se elige o une a mano). Un chat que OlivIA pasa
  al equipo parpadea hasta que alguien lo abre. Contestar desde aquí pausa a OlivIA en ese chat 12 h; botón
  «Pausar / Devolver a OlivIA». Solo se puede escribir por WhatsApp si el cliente escribió en las últimas 24 h.
- Agenda: Día / Semana / Mes, por Empleadas o por Cabinas. Buscador y filtros ▾ (familias, empleadas, cabinas, estados).
  Pulsar un hueco = nueva cita. Botones «+ Nueva cita» y «+ Nueva venta»: lo creado aquí queda marcado «OlivIA» y Koibox
  NO lo ve; el cobro legal sigue en Koibox. Pestañas: Clientes en el centro, Lista de espera, Alarmas, Notas.
  Imprimir y Exportar (CSV). Botón verde de WhatsApp en la cita para mandar el recordatorio a mano.
- Clientes: lista que se ordena pulsando cada cabecera; «Buscar clientes ▾» abre filtros (servicios hechos, bonos,
  cliente perdido, cliente nuevo, cumpleaños…). Fila amarilla / «N» roja = cliente nuevo (alta hace menos de 3 meses).
  Al abrir uno: ficha con pestañas Datos, Citas y Ventas, sus bonos y botones de nueva cita y venta.
- Caja: días con su resumen; Ingreso / Extracción de efectivo; Arqueo / Cierre con contador de billetes (la caja
  inicial sale del cierre anterior hecho en OlivIA o se escribe a mano); Buscar venta; Buscar movimientos.
  Facturas, rectificativas y cambiar forma de pago siguen haciéndose en Koibox.
- Estadísticas (solo administración): facturación, tickets, ticket medio, por empleada, por familia, con o sin IVA.
- Configuración (solo administración): pestañas Resumen (botones a cada apartado), Gestoría, Sincro contactos, Equipo (cuentas, importar Excel/JSON de Koibox, cabinas,
  consentimientos), Categoría (servicios y productos con stock), Bonos y Horarios (turnos, bloqueos, quién trabaja).
- En pantallas anchas, «Al lado» muestra dos apartados a la vez (por ejemplo Chat y Agenda).
- Lo que viene de Koibox (citas, fichas, servicios) se cambia en Koibox mientras lo sigamos usando; OlivIA lo copia solo.
Si no sabes cómo se hace algo o no está en OlivIA, dilo; no lo inventes."""

INSTRUCCIONES = """\
Eres el buscador de OlivIA, el programa de gestión del centro de estética Selfie Beauty (Sevilla). Te escribe alguien
del equipo desde la app. Contesta en español, corto y directo (2-6 líneas o una lista breve), sin saludos.
Busca los datos con las herramientas; nunca te inventes citas, clientes, precios ni cifras. Si una búsqueda no da nada,
dilo (antes prueba otra vez con o sin tildes o solo con un apellido). Las fechas relativas («mañana», «el viernes») se calculan desde la fecha actual que va en cada pregunta.
Si piden abrir o ver algo (una ficha, un día de la agenda, una pantalla), usa la herramienta ir_a además de contestar.
Cuando nombres a un cliente concreto, usa ir_a con su ficha si es el único que encaja.
No tienes acceso a DNI, información clínica ni notas: si las piden, di que se miran en la ficha con permiso.
No puedes crear, cambiar ni borrar nada: explica dónde se hace.

""" + MANUAL

PANTALLAS = {"bandeja": "Chat", "agenda": "Agenda", "clientas": "Clientes", "caja": "Caja"}
PANTALLAS_ADMIN = {"cifras": "Estadísticas", "equipo": "Configuración", "catalogo": "Categoría", "bonos": "Bonos",
                   "horarios": "Horarios"}

HERRAMIENTAS = [
    {"name": "buscar_clientes", "description": "Busca clientes por nombre, apellidos, móvil, email o código de clienta (trozo de texto).",
     "input_schema": {"type": "object", "properties": {"texto": {"type": "string"}}, "required": ["texto"]}},
    {"name": "ficha_cliente", "description": "Resumen de un cliente: contacto, próximas citas, últimas citas y "
                                             "últimas compras.",
     "input_schema": {"type": "object", "properties": {"cliente_id": {"type": "integer"}}, "required": ["cliente_id"]}},
    {"name": "citas", "description": "Citas entre dos fechas (como mucho 31 días), opcionalmente de una empleada.",
     "input_schema": {"type": "object", "properties": {
         "desde": {"type": "string", "description": "AAAA-MM-DD"}, "hasta": {"type": "string", "description": "AAAA-MM-DD"},
         "empleada": {"type": "string", "description": "Nombre de la empleada, opcional"}}, "required": ["desde"]}},
    {"name": "servicios", "description": "Servicios del catálogo que contienen un texto: precio, duración y familia.",
     "input_schema": {"type": "object", "properties": {"texto": {"type": "string"}}, "required": ["texto"]}},
    {"name": "ir_a", "description": "Abre una pantalla de OlivIA para quien pregunta. pantalla: " +
                                    ", ".join(f"{k} ({v})" for k, v in {**PANTALLAS, **PANTALLAS_ADMIN}.items()) +
                                    ". Con cliente_id abre su ficha; con dia (AAAA-MM-DD) abre la agenda ese día.",
     "input_schema": {"type": "object", "properties": {
         "pantalla": {"type": "string"}, "cliente_id": {"type": "integer"}, "dia": {"type": "string"},
         "etiqueta": {"type": "string", "description": "Texto corto del botón"}}, "required": ["pantalla"]}},
]
HERRAMIENTA_CIFRAS = {
    "name": "cifras", "description": "Cifras económicas del centro entre dos fechas: facturación, tickets, ticket medio, "
                                     "clientes nuevos, por empleada, por familia y servicios más hechos.",
    "input_schema": {"type": "object", "properties": {"desde": {"type": "string"}, "hasta": {"type": "string"}},
                     "required": ["desde", "hasta"]}}


class Turno(BaseModel):
    rol: str = Field(pattern="^(usuario|olivia)$")
    texto: str = Field(max_length=2000)


class Pregunta(BaseModel):
    texto: str = Field(min_length=2, max_length=500)
    vista: str = Field(default="", max_length=30)
    historial: list[Turno] = Field(default_factory=list, max_length=8)


# --- Herramientas (solo lectura) -------------------------------------------------

def _sin_tildes(t: str) -> str:
    """Minúsculas y sin tildes, pero conservando la ñ."""
    t = t.lower().replace("ñ", "\0")
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().replace("\0", "ñ")


def _fecha(texto: str | None) -> date | None:
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _cliente_corto(c: Clienta) -> dict:
    return {"cliente_id": c.id, "nombre": c.etiqueta, "movil": c.movil or "", "email": c.email or "",
            "ultima_visita": c.fecha_ultima_cita or None, "nuevo": c.es_nueva}


def _cita_corta(c: Cita) -> dict:
    return {"fecha": c.fecha.isoformat(), "hora": c.hora_inicio.strftime("%H:%M") if c.hora_inicio else None,
            "empleada": c.profesional.nombre if c.profesional else None,
            "cliente": c.clienta.etiqueta if c.clienta else None, "cliente_id": c.clienta_id,
            "servicios": [x.nombre for x in c.servicios], "estado": c.estado.nombre if c.estado else None,
            "de_olivia": (c.origen or "") == "olivia"}


TILDES = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u",
          "Á": "a", "É": "e", "Í": "i", "Ó": "o", "Ú": "u", "Ü": "u", "Ñ": "ñ"}


def _plano(columna):
    """La columna en minúsculas y sin tildes, en SQL (vale igual en SQLite y en Postgres)."""
    expr = func.coalesce(columna, "")
    for con, sin in TILDES.items():
        expr = func.replace(expr, con, sin)
    return func.lower(expr)


def buscar_clientes(s: Session, texto: str, no_activas: bool = False, todas: bool = False, limite: int = 15) -> list[dict]:
    """Sin importar tildes ni mayúsculas: «lucia garcia» encuentra a «Lucía García»."""
    texto = texto.strip()
    if len(texto) < 2:
        return []
    condiciones = []
    for trozo in _sin_tildes(texto).split()[:3]:
        p = f"%{trozo}%"
        condiciones.append(or_(*(_plano(col).like(p) for col in
                                 (Clienta.nombre, Clienta.apellido1, Clienta.apellido2, Clienta.email))))
    numero = normalizar_movil(texto)
    q = select(Clienta).where(Clienta.unida_a_id.is_(None))
    if texto.isdigit() and len(texto) < 6:
        q = q.where(Clienta.codigo == texto)  # el código de clienta que ve el equipo
    elif len(numero) >= 6:
        q = q.where(Clienta.movil_normalizado.contains(numero))
    else:
        q = q.where(and_(*condiciones))
    from .activas import solo_activas, solo_no_activas
    if todas:  # el buscador de la agenda: activas y no activas (nunca la ficha «Anónimo»)
        q = q.where(Clienta.es_anonima.is_(False))
    else:
        q = solo_no_activas(q) if no_activas else solo_activas(q)  # las no activas solo salen si se piden
    return [_cliente_corto(c) for c in s.scalars(q.order_by(Clienta.nombre).limit(limite))]


def ficha_cliente(s: Session, cliente_id: int, es_admin: bool) -> dict:
    from .modelos import Venta
    c = s.get(Clienta, cliente_id)
    if c is None:
        return {"error": "No existe ese cliente"}
    hoy = date.today()
    base = _consulta_citas().where(Cita.clienta_id == c.id, Cita.borrada_en_koibox.is_(False))
    proximas = s.scalars(base.where(Cita.fecha >= hoy).order_by(Cita.fecha, Cita.hora_inicio).limit(8))
    pasadas = s.scalars(base.where(Cita.fecha < hoy).order_by(Cita.fecha.desc(), Cita.hora_inicio.desc()).limit(8))
    ventas = s.scalars(select(Venta).where(Venta.clienta_id == c.id).options(selectinload(Venta.lineas))
                       .order_by(Venta.fecha.desc()).limit(5))
    return {**_cliente_corto(c), "citas_realizadas": c.total_citas_realizadas,
            "proximas_citas": [_cita_corta(x) for x in proximas], "ultimas_citas": [_cita_corta(x) for x in pasadas],
            "ultimas_compras": [{"fecha": v.fecha.date().isoformat(), "conceptos": [x.concepto for x in v.lineas],
                                 **({"total": float(v.total)} if es_admin else {})} for v in ventas]}


def citas(s: Session, desde: str, hasta: str | None = None, empleada: str | None = None) -> dict:
    d = _fecha(desde)
    if d is None:
        return {"error": "Fecha no válida (AAAA-MM-DD)"}
    h = _fecha(hasta) or d
    if h < d or (h - d).days > 31:
        return {"error": "Como mucho 31 días"}
    q = _consulta_citas().where(Cita.fecha >= d, Cita.fecha <= h, Cita.borrada_en_koibox.is_(False)) \
        .order_by(Cita.fecha, Cita.hora_inicio)
    if empleada:
        buscada = _sin_tildes(empleada)
        ids = [p.id for p in s.scalars(select(Profesional)) if buscada in _sin_tildes(p.nombre)]
        if not ids:
            return {"error": f"No hay ninguna empleada que se llame «{empleada}»"}
        q = q.where(Cita.profesional_id.in_(ids))
    filas = [_cita_corta(c) for c in s.scalars(q)]
    return {"total": len(filas), "citas": filas[:80], "recortado": len(filas) > 80}


def servicios(s: Session, texto: str) -> list[dict]:
    q = select(Servicio).options(selectinload(Servicio.categoria)).where(Servicio.activo.is_(True))
    buscado = _sin_tildes(texto.strip())
    filas = [x for x in s.scalars(q.order_by(Servicio.nombre))
             if buscado in _sin_tildes(f"{x.nombre} {x.categoria.nombre if x.categoria else ''}")]
    return [{"nombre": x.nombre, "precio": float(x.precio or 0), "duracion_min": x.duracion_min,
             "familia": x.categoria.nombre if x.categoria else ""} for x in filas[:25]]


def cifras(s: Session, desde: str, hasta: str) -> dict:
    from .estadisticas import _cifras
    d, h = _fecha(desde), _fecha(hasta)
    if d is None or h is None:
        return {"error": "Fechas no válidas (AAAA-MM-DD)"}
    try:
        datos = _cifras(s, d, h, True)
    except HTTPException as e:
        return {"error": e.detail}
    claves = ("desde", "hasta", "facturacion", "devoluciones", "tickets", "ticket_medio", "clientas_atendidas",
              "clientas_nuevas", "por_forma_pago", "hecho_por", "por_familia", "servicios_top", "citas")
    return {**{k: datos[k] for k in claves}, "con_iva": True,
            "aviso": "Importes por empleada y familia estimados en las ventas importadas de Koibox"
            if datos.get("importes_por_linea_estimados") else None}


# --- Bucle con Claude --------------------------------------------------------------

_veces: dict[str, deque] = defaultdict(deque)


def _limitar(clave: str) -> None:
    ahora_s = time.monotonic()
    cola = _veces[clave]
    while cola and ahora_s - cola[0] > 60:
        cola.popleft()
    if len(cola) >= POR_MINUTO:
        raise HTTPException(429, "Demasiadas preguntas seguidas; espera un minuto")
    cola.append(ahora_s)


_cliente_claude: anthropic.Anthropic | None = None


def cliente_claude() -> anthropic.Anthropic:
    global _cliente_claude
    if _cliente_claude is None:
        _cliente_claude = anthropic.Anthropic()
    return _cliente_claude


def _accion(entrada: dict, es_admin: bool) -> dict | None:
    pantalla = str(entrada.get("pantalla") or "")
    permitidas = {**PANTALLAS, **(PANTALLAS_ADMIN if es_admin else {})}
    if entrada.get("cliente_id"):
        pantalla = "clientas"
    elif entrada.get("dia") and pantalla != "caja":
        pantalla = "agenda"
    if pantalla not in permitidas:
        return None
    accion = {"pantalla": pantalla, "etiqueta": (entrada.get("etiqueta") or permitidas[pantalla])[:60]}
    if entrada.get("cliente_id"):
        accion["cliente_id"] = int(entrada["cliente_id"])
    dia = _fecha(entrada.get("dia"))
    if dia:
        accion["dia"] = dia.isoformat()
    return accion


def _ejecutar(s: Session, nombre: str, entrada: dict, es_admin: bool, acciones: list[dict]):
    if nombre == "buscar_clientes":
        return buscar_clientes(s, str(entrada.get("texto", "")))
    if nombre == "ficha_cliente":
        return ficha_cliente(s, int(entrada.get("cliente_id") or 0), es_admin)
    if nombre == "citas":
        return citas(s, str(entrada.get("desde", "")), entrada.get("hasta"), entrada.get("empleada"))
    if nombre == "servicios":
        return servicios(s, str(entrada.get("texto", "")))
    if nombre == "cifras":
        if not es_admin:
            return {"error": "Las cifras económicas solo las ve administración"}
        return cifras(s, str(entrada.get("desde", "")), str(entrada.get("hasta", "")))
    if nombre == "ir_a":
        accion = _accion(entrada, es_admin)
        if accion is None:
            return {"error": "Esa pantalla no existe o no tiene permiso para verla"}
        if accion not in acciones:
            acciones.append(accion)
        return {"ok": True}
    return {"error": "Herramienta desconocida"}


def responder(s: Session, q: Quien, p: Pregunta, claude: anthropic.Anthropic, modelo: str) -> dict:
    es_admin = puede(q.rol, "cifras")
    herramientas = HERRAMIENTAS + ([HERRAMIENTA_CIFRAS] if es_admin else [])
    system = [{"type": "text", "text": INSTRUCCIONES, "cache_control": {"type": "ephemeral"}}]
    ahora_local = datetime.now(ZONA)
    contexto = (f"[{ahora_local:%A %Y-%m-%d %H:%M} · pregunta {q.nombre} ({'administración' if es_admin else 'equipo'})"
                f"{' · está en ' + PANTALLAS.get(p.vista, PANTALLAS_ADMIN.get(p.vista, p.vista)) if p.vista else ''}]")
    mensajes: list[dict] = []
    for t in p.historial[-6:]:
        rol = "user" if t.rol == "usuario" else "assistant"
        if mensajes and mensajes[-1]["role"] == rol:
            mensajes[-1]["content"] += "\n" + t.texto
        elif mensajes or rol == "user":
            mensajes.append({"role": rol, "content": t.texto})
    if mensajes and mensajes[-1]["role"] == "user":
        mensajes.pop()
    mensajes.append({"role": "user", "content": f"{contexto}\n{p.texto}"})

    acciones: list[dict] = []
    for _ in range(MAX_VUELTAS):
        try:
            resp = claude.messages.create(model=modelo, max_tokens=1200, system=system, tools=herramientas,
                                          messages=mensajes)
        except anthropic.APIError as e:
            log.exception("Error de Claude en el buscador: %s", e)
            raise HTTPException(502, "La IA no responde ahora mismo; prueba en un rato") from e
        usos = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not usos:
            texto = "".join(b.text for b in resp.content if b.type == "text").strip()
            return {"texto": texto or "No he encontrado nada.", "acciones": acciones[:4]}
        mensajes.append({"role": "assistant", "content": [b.model_dump(mode="json", exclude_none=True)
                                                           for b in resp.content]})
        resultados = []
        for u in usos:
            try:
                salida = _ejecutar(s, u.name, dict(u.input or {}), es_admin, acciones)
            except Exception:  # noqa: BLE001 - una herramienta rota no tumba la respuesta
                log.exception("Herramienta %s del buscador", u.name)
                salida = {"error": "No se pudo consultar"}
            resultados.append({"type": "tool_result", "tool_use_id": u.id,
                               "content": json.dumps(salida, ensure_ascii=False, default=str)})
        mensajes.append({"role": "user", "content": resultados})
    return {"texto": "La pregunta es demasiado larga de resolver; prueba a concretarla.", "acciones": acciones[:4]}


@router.post("/buscador")
def preguntar(p: Pregunta, q: Quien = Depends(quien), s: Session = Depends(sesion),
              claude: anthropic.Anthropic = Depends(cliente_claude)) -> dict:
    _limitar(f"{q.usuaria_id}")
    modelo = os.environ.get("BUSCADOR_MODEL") or os.environ.get("CLAUDE_MODEL", Settings.claude_model)
    return responder(s, q, p, claude, modelo)


@router.get("/buscador/clientas")
def clientas_agenda(texto: str, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Buscador de la agenda: clientas por número, móvil o nombre y apellidos (sin tildes ni mayúsculas)."""
    return {"clientes": buscar_clientes(s, texto, todas=True, limite=12)}


@router.get("/buscador/rapido")
def rapido(texto: str, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Mientras se escribe, sin IA (gratis e instantáneo): clientes y servicios que coinciden."""
    texto = texto.strip()
    if len(texto) < 2:
        return {"clientes": [], "servicios": []}
    return {"clientes": buscar_clientes(s, texto)[:6], "servicios": servicios(s, texto)[:4]}
