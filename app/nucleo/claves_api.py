"""Clave API para que un programa externo se conecte a OlivIA, como hace Koibox (david, 2026-12-29).

Hay UNA sola clave activa. La propietaria la crea o la regenera en Configuración › Claves API (la anterior deja de valer
al instante) y se enseña una sola vez: en la base solo queda su huella SHA-256. Cada petición queda en un registro.

Se manda en la cabecera `X-Olivia-Key: olv_...` (o `Authorization: Bearer olv_...`) a `/api/externo/...`, con las mismas
rutas y nombres de campo que usa la API de Koibox:
  GET   servicios/                       servicios reservables
  GET   agenda/horas-disponibles/        ?fecha=AAAA-MM-DD&servicios=1&servicios=2[&user=5]
  GET   agenda/                          ?fecha__gte=&fecha__lte=[&cliente__id=] (máx. 62 días)
  POST  agenda/                          fecha, hora_inicio, servicios[], user, cliente, titulo, observaciones
  PATCH agenda/{id}/                     {"estado": "anulada"}: solo para anular
  GET   clientes/                        ?movil=
  POST  clientes/                        movil, nombre, apellido1, apellido2, email, fecha_nacimiento
  PATCH clientes/{id}/                   nombre, apellido1, apellido2, email, fecha_nacimiento
Nunca salen datos de salud, DNI, notas, consentimientos, documentos de las empleadas ni claves de Meta o Google.
Las citas se reservan con las mismas comprobaciones que la web de reservas (hueco libre, servicios, plazo de 60 días).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from collections import deque
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from ..koibox import KoiboxError
from ..reservas import get_asistente
from .api import Quien, nucleo_actual, sesion, solo_admin
from .modelos import Cita, ClaveApi, UsoClaveApi, ahora
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.claves_api")

PREFIJO = "olv_"
PREFIJO_TOTAL = "olt_"  # clave de acceso total (david 2026-12-31): entra como propietaria en /api/v1/, solo para Claude
AMBITOS = {"externo": PREFIJO, "total": PREFIJO_TOTAL}
LIMITE_MINUTO = 120
MAX_DIAS_AGENDA = 62
GUARDAR_USOS = 5000  # registros que se conservan

router = APIRouter(prefix="/api/v1/claves-api", tags=["claves-api"])


def _huella(clave: str) -> str:
    return hashlib.sha256(clave.encode()).hexdigest()


# --- Gestión (solo la propietaria) -------------------------------------------------------------------------

def _ambito(ambito: str) -> str:
    if ambito not in AMBITOS:
        raise HTTPException(400, "Ámbito desconocido")
    return ambito


def solo_persona(q: Quien = Depends(solo_admin)) -> Quien:
    """La gestión de claves es solo de una persona: una clave de acceso total no puede crearse otra ni leer el registro."""
    if q.por_clave:
        raise HTTPException(403, "Las claves solo se gestionan desde la app")
    return q


def _estado(s: Session, ambito: str = "externo") -> dict:
    activa = s.scalar(select(ClaveApi).where(ClaveApi.revocada_en.is_(None), ClaveApi.ambito == ambito).order_by(ClaveApi.id.desc()))
    if activa is None:
        return {"activa": False}
    return {"activa": True, "prefijo": activa.prefijo, "creada": activa.creada.isoformat(), "creada_por": activa.creada_por,
            "ultimo_uso": activa.ultimo_uso.isoformat() if activa.ultimo_uso else None, "usos": activa.usos}


@router.get("")
def ver(ambito: str = "externo", q: Quien = Depends(solo_persona), s: Session = Depends(sesion)) -> dict:
    return _estado(s, _ambito(ambito))


@router.post("/regenerar", status_code=201)
def regenerar(ambito: str = "externo", q: Quien = Depends(solo_persona), s: Session = Depends(sesion)) -> dict:
    """Crea la clave (o la cambia por otra: la anterior deja de valer ya). La clave solo se ve en esta respuesta."""
    _ambito(ambito)
    s.execute(update(ClaveApi).where(ClaveApi.revocada_en.is_(None), ClaveApi.ambito == ambito).values(revocada_en=ahora()))
    clave = AMBITOS[ambito] + secrets.token_urlsafe(32)
    s.add(ClaveApi(huella=_huella(clave), prefijo=clave[:8], ambito=ambito, creada_por=q.nombre))
    s.commit()
    log.info("Clave API (%s) regenerada por %s", ambito, q.nombre)
    return {**_estado(s, ambito), "clave": clave}


@router.delete("", status_code=204)
def revocar(ambito: str = "externo", q: Quien = Depends(solo_persona), s: Session = Depends(sesion)) -> None:
    _ambito(ambito)
    s.execute(update(ClaveApi).where(ClaveApi.revocada_en.is_(None), ClaveApi.ambito == ambito).values(revocada_en=ahora()))
    s.commit()
    log.info("Clave API (%s) revocada por %s", ambito, q.nombre)


@router.get("/registro")
def registro(limite: int = Query(100, ge=1, le=500), q: Quien = Depends(solo_persona), s: Session = Depends(sesion)) -> list[dict]:
    filas = s.scalars(select(UsoClaveApi).order_by(UsoClaveApi.id.desc()).limit(limite))
    return [{"cuando": u.cuando.isoformat(), "metodo": u.metodo, "ruta": u.ruta, "estado": u.estado, "ip": u.ip} for u in filas]


# --- API externa -------------------------------------------------------------------------------------------

_recientes: dict[int, deque] = {}


def _ip(request: Request) -> str:
    real = request.headers.get("x-real-ip", "").strip()
    if real:
        return real[:64]
    adelante = [x.strip() for x in request.headers.get("x-forwarded-for", "").split(",") if x.strip()]
    return (adelante[-1] if adelante else (request.client.host if request.client else "?"))[:64]


def _registrar(request: Request, estado: int) -> None:
    clave_id = getattr(request.state, "clave_id", None)
    n = getattr(request.state, "nucleo", None)
    if clave_id is None or n is None:
        return
    try:
        with n.sesiones() as s:
            s.add(UsoClaveApi(clave_id=clave_id, metodo=request.method, ruta=request.url.path[:200], estado=estado, ip=_ip(request)))
            s.execute(update(ClaveApi).where(ClaveApi.id == clave_id).values(ultimo_uso=ahora(), usos=ClaveApi.usos + 1))
            s.flush()
            ultimo = s.scalar(select(UsoClaveApi.id).order_by(UsoClaveApi.id.desc()).limit(1)) or 0
            if ultimo and ultimo % 500 == 0:
                s.execute(delete(UsoClaveApi).where(UsoClaveApi.id <= ultimo - GUARDAR_USOS))
            s.commit()
    except Exception:  # noqa: BLE001 - el registro nunca debe romper la respuesta
        log.exception("No se pudo registrar el uso de la clave API")


class RutaExterna(APIRoute):
    """Apunta en el registro cada petición hecha con una clave válida, con el código con que se respondió."""

    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            estado = 500
            try:
                resp = await original(request)
                estado = resp.status_code
                return resp
            except HTTPException as e:
                estado = e.status_code
                raise
            finally:
                await run_in_threadpool(_registrar, request, estado)
        return handler


externo = APIRouter(prefix="/api/externo", tags=["externo"], route_class=RutaExterna)


def clave_valida(request: Request, n: Nucleo = Depends(nucleo_actual)) -> int:
    dada = request.headers.get("x-olivia-key", "").strip() or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not dada.startswith(PREFIJO) or len(dada) > 100:
        raise HTTPException(401, "Falta la clave API (cabecera X-Olivia-Key)")
    huella = _huella(dada)
    with n.sesiones() as s:
        fila = s.scalar(select(ClaveApi).where(ClaveApi.huella == huella, ClaveApi.ambito == "externo"))
        if fila is None or fila.revocada_en is not None or not hmac.compare_digest(fila.huella, huella):
            raise HTTPException(401, "Clave API no válida o revocada")
        clave_id = fila.id
    request.state.clave_id = clave_id
    request.state.nucleo = n
    ahora_s = time.monotonic()
    cola = _recientes.setdefault(clave_id, deque())
    while cola and ahora_s - cola[0] > 60:
        cola.popleft()
    if len(cola) >= LIMITE_MINUTO:
        raise HTTPException(429, "Demasiadas peticiones: máximo 120 por minuto")
    cola.append(ahora_s)
    return clave_id


def _hh(t) -> str | None:
    return t.strftime("%H:%M") if t else None


def _ficha(c: dict) -> dict:
    """Solo los datos básicos de contacto; nada de notas, DNI ni salud."""
    return {"id": c.get("id"), "nombre": c.get("nombre") or "", "apellido1": c.get("apellido1") or "",
            "apellido2": c.get("apellido2") or "", "movil": c.get("movil") or "", "email": c.get("email") or ""}


@externo.get("/ping")
def ping(_: int = Depends(clave_valida)) -> dict:
    return {"ok": True, "centro": "Selfie Beauty"}


@externo.get("/servicios/")
def servicios(_: int = Depends(clave_valida), a=Depends(get_asistente)) -> dict:
    try:
        lista = a.agenda.servicios()
    except KoiboxError:
        raise HTTPException(503, "La agenda no responde ahora") from None
    res = [{"id": s.id, "nombre": s.nombre, "precio": s.precio, "duracion_min": s.duracion_min, "categoria": s.categoria}
           for s in lista]
    return {"count": len(res), "results": res}


@externo.get("/agenda/horas-disponibles/")
def horas(fecha: str, servicios: list[int] = Query(...), user: int | None = None, _: int = Depends(clave_valida), a=Depends(get_asistente)) -> list[dict]:
    from ..reservas import _fecha_ok, _huecos, _servicios_ok
    _servicios_ok(a, servicios)
    _fecha_ok(a, fecha)
    return [{"user": int(h["user"]), "hora": h["hora"]} for h in _huecos(a, fecha, servicios, user)]


@externo.get("/agenda/")
def citas(fecha__gte: date, fecha__lte: date | None = None, cliente__id: int | None = None,
          _: int = Depends(clave_valida), n: Nucleo = Depends(nucleo_actual)) -> dict:
    hasta = fecha__lte or fecha__gte
    if hasta < fecha__gte or (hasta - fecha__gte).days > MAX_DIAS_AGENDA:
        raise HTTPException(400, f"El rango de fechas debe ir de 0 a {MAX_DIAS_AGENDA} días")
    consulta = (select(Cita).options(selectinload(Cita.estado), selectinload(Cita.servicios))
                .where(Cita.fecha >= fecha__gte, Cita.fecha <= hasta, Cita.bloqueo.is_(False), Cita.borrada_en_koibox.is_(False))
                .order_by(Cita.fecha, Cita.hora_inicio))
    if cliente__id is not None:
        consulta = consulta.where(Cita.clienta_id == cliente__id)
    with n.sesiones() as s:
        res = [{"id": c.id, "fecha": c.fecha.isoformat(), "hora_inicio": _hh(c.hora_inicio), "hora_fin": _hh(c.hora_fin),
                "user": c.profesional_id, "cliente": c.clienta_id, "servicios": [x.id for x in c.servicios],
                "titulo": c.titulo, "estado": c.estado.nombre if c.estado else None}
               for c in s.scalars(consulta)]
    return {"count": len(res), "results": res}


class NuevaCita(BaseModel):
    fecha: str
    hora_inicio: str
    servicios: list[int]
    user: int | None = None
    cliente: int
    titulo: str = ""
    observaciones: str = ""


@externo.post("/agenda/", status_code=201)
def crear_cita(c: NuevaCita, _: int = Depends(clave_valida), a=Depends(get_asistente)) -> dict:
    from ..assistant import _orden_en_cita
    from ..reservas import _fecha_ok, _huecos, _servicios_ok
    lista = _servicios_ok(a, c.servicios)
    _fecha_ok(a, c.fecha)
    ids = sorted(c.servicios, key=lambda i: _orden_en_cita(a.agenda.servicio(i)))
    libres = [h for h in _huecos(a, c.fecha, ids, c.user) if h["hora"] == c.hora_inicio[:5]]
    if not libres:
        raise HTTPException(409, "Esa hora no está libre")
    empleada = c.user or libres[0]["user"]
    try:
        cita = a.agenda.crear_cita(fecha=c.fecha, hora_inicio=c.hora_inicio[:5], servicio_ids=ids, empleada_id=int(empleada),
                                   cliente_id=c.cliente, titulo=(c.titulo or " + ".join(s.nombre for s in lista))[:300],
                                   observaciones=(c.observaciones or "Reservada desde la API externa")[:500])
    except KoiboxError as e:
        raise HTTPException(400, str(e)[:200]) from None
    return {"id": cita.get("id"), "fecha": c.fecha, "hora_inicio": c.hora_inicio[:5], "user": int(empleada), "cliente": c.cliente}


class CambioCita(BaseModel):
    estado: str


@externo.patch("/agenda/{cita_id}/")
def anular_cita(cita_id: int, c: CambioCita, _: int = Depends(clave_valida), a=Depends(get_asistente)) -> dict:
    """Solo se puede anular (mover o editar citas se hace en OlivIA, para no pisar huecos)."""
    if c.estado.strip().lower() != "anulada":
        raise HTTPException(400, 'Solo se admite {"estado": "anulada"}')
    try:
        return a.agenda.actualizar_cita(cita_id, {"estado": a.agenda.estado_anulada_id()})
    except AttributeError:
        raise HTTPException(501, "No disponible con esta agenda") from None
    except KoiboxError as e:
        raise HTTPException(400, str(e)[:200]) from None


@externo.get("/clientes/")
def clientes(movil: str = Query(..., min_length=6, max_length=30), _: int = Depends(clave_valida), a=Depends(get_asistente)) -> dict:
    try:
        fichas = a.agenda.clientes_por_movil(movil)
    except KoiboxError:
        raise HTTPException(503, "La agenda no responde ahora") from None
    res = [_ficha(f) for f in fichas]
    return {"count": len(res), "results": res}


class NuevaClienta(BaseModel):
    movil: str
    nombre: str
    apellido1: str = ""
    apellido2: str = ""
    email: str = ""
    fecha_nacimiento: str = ""


@externo.post("/clientes/", status_code=201)
def crear_cliente(c: NuevaClienta, _: int = Depends(clave_valida), a=Depends(get_asistente)) -> dict:
    from ..assistant import _datos_ficha_nueva
    from ..reservas import _ficha_existente, normalizar_movil
    try:
        datos = _datos_ficha_nueva({"nombre": c.nombre, "apellido1": c.apellido1, "apellido2": c.apellido2, "email": c.email,
                                    "fecha_nacimiento": c.fecha_nacimiento})
    except ValueError as e:
        raise HTTPException(400, str(e).split(". Pídeselos")[0].replace("no tiene ficha: para abrírsela ", "")) from None
    digitos = normalizar_movil(c.movil)
    try:
        previa = _ficha_existente(a, digitos, c.nombre)
        if previa is not None:
            return _ficha(previa)
        ficha = a.agenda.crear_cliente(telefono=digitos, origen="API externa", **datos)
        a._alta_en_nucleo(digitos, ficha)
    except KoiboxError as e:
        raise HTTPException(400, str(e)[:200]) from None
    return _ficha(ficha)


class CambioClienta(BaseModel):
    nombre: str | None = None
    apellido1: str | None = None
    apellido2: str | None = None
    email: str | None = None
    fecha_nacimiento: str | None = None


@externo.patch("/clientes/{cliente_id}/")
def cambiar_cliente(cliente_id: int, c: CambioClienta, _: int = Depends(clave_valida), a=Depends(get_asistente)) -> dict:
    cambios = {k: v for k, v in c.model_dump().items() if v}
    if not cambios:
        raise HTTPException(400, "No hay nada que cambiar")
    try:
        return _ficha(a.agenda.actualizar_cliente(cliente_id, cambios))
    except KoiboxError as e:
        raise HTTPException(400, str(e)[:200]) from None


def validar_total(n: Nucleo, dada: str, request: Request) -> bool:
    """¿Es una clave de acceso total vigente? Anota cada uso en el registro (método, ruta, resultado 0 = antes de responder)."""
    if not dada.startswith(PREFIJO_TOTAL) or len(dada) > 100:
        return False
    huella = _huella(dada)
    with n.sesiones() as s:
        fila = s.scalar(select(ClaveApi).where(ClaveApi.huella == huella, ClaveApi.ambito == "total"))
        if fila is None or fila.revocada_en is not None or not hmac.compare_digest(fila.huella, huella):
            return False
        s.add(UsoClaveApi(clave_id=fila.id, metodo=request.method, ruta=request.url.path[:200], estado=0, ip=_ip(request)))
        s.execute(update(ClaveApi).where(ClaveApi.id == fila.id).values(ultimo_uso=ahora(), usos=ClaveApi.usos + 1))
        s.commit()
    return True
