"""Área de la clienta en la web (/reservar/mis-citas.html): ver sus citas próximas, cambiarlas o anularlas.

Entra con el móvil y un código por WhatsApp (el mismo mecanismo que la reserva). El pase dura una hora, va
firmado y no guarda nada en el servidor. Solo ve y toca citas de fichas con su móvil. Las reglas son las
del asistente de WhatsApp: con menos de N horas, citas de varios servicios enlazados o si los cambios
están apagados, lo hace recepción.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from . import reservas
from .assistant import Asistente, _duracion_cita, _ids_servicios, _texto
from .koibox import KoiboxError
from .reservas import get_asistente, get_whatsapp, normalizar_movil
from .whatsapp import WhatsAppClient

log = logging.getLogger("selfie.mis_citas")
router = APIRouter(prefix="/api/clienta", tags=["clienta"])

PASE_VALE_S = 3600
_ALEATORIA = hashlib.sha256(str(time.time_ns()).encode()).hexdigest()


def _clave(a: Asistente) -> bytes:
    return (a.s.wa_app_secret or _ALEATORIA).encode() + b"|pase-clienta"


def _firmar(a: Asistente, telefono: str) -> str:
    cuerpo = base64.urlsafe_b64encode(json.dumps({"t": telefono, "e": int(time.time()) + PASE_VALE_S}).encode()).decode()
    return cuerpo + "." + hmac.new(_clave(a), cuerpo.encode(), hashlib.sha256).hexdigest()


def sesion(authorization: str = Header(default=""), a: Asistente = Depends(get_asistente)) -> str:
    """Móvil (34600…) de quien tiene el pase en la cabecera Authorization: Bearer …"""
    pase = authorization.removeprefix("Bearer ").strip()
    cuerpo, _, firma = pase.partition(".")
    if not firma or not hmac.compare_digest(firma, hmac.new(_clave(a), cuerpo.encode(), hashlib.sha256).hexdigest()):
        raise HTTPException(401, "Vuelve a entrar con tu móvil")
    try:
        datos = json.loads(base64.urlsafe_b64decode(cuerpo))
    except ValueError:
        raise HTTPException(401, "Vuelve a entrar con tu móvil") from None
    if datos.get("e", 0) < time.time():
        raise HTTPException(401, "La sesión ha caducado; vuelve a entrar")
    return datos["t"]


class Telefono(BaseModel):
    telefono: str = Field(min_length=9, max_length=20)


class Entrada(Telefono):
    codigo: str = Field(min_length=4, max_length=10)


def _fichas(a: Asistente, telefono: str) -> list[dict]:
    try:
        fichas = a.agenda.clientes_por_movil(telefono)
    except KoiboxError:
        raise HTTPException(503, "La agenda no responde ahora; prueba en unos minutos") from None
    return [{"id": int(c["id"]), "nombre": " ".join(str(c.get(k) or "").strip() for k in ("nombre", "apellido1")
                                                    if c.get(k))} for c in fichas]


@router.post("/codigo")
def pedir_codigo(p: Telefono, request: Request, a: Asistente = Depends(get_asistente),
                 wa: WhatsAppClient = Depends(get_whatsapp)) -> dict:
    """Respuesta igual tenga ficha o no, para no revelar quién es clienta; solo se envía si la tiene."""
    reservas._limitar("a:" + reservas._ip(request), (10, 3600))
    tel = normalizar_movil(p.telefono)
    if _fichas(a, tel):
        reservas.mandar_codigo(tel, wa)
    return {"ok": True, "vale_s": reservas.CODIGO_VALE_S}


@router.post("/entrar")
def entrar(e: Entrada, request: Request, a: Asistente = Depends(get_asistente)) -> dict:
    reservas._limitar("e:" + reservas._ip(request), (30, 3600))
    tel = normalizar_movil(e.telefono)
    reservas.comprobar_codigo(tel, e.codigo)
    fichas = _fichas(a, tel)
    if not fichas:
        raise HTTPException(400, "El código no es correcto")
    reservas._codigos.pop(tel, None)
    return {"pase": _firmar(a, tel), "fichas": fichas}


def _ficha_ok(a: Asistente, tel: str, ficha_id: int) -> None:
    if ficha_id not in {f["id"] for f in _fichas(a, tel)}:
        raise HTTPException(403, "Esa ficha no es de este móvil")


def _puede(a: Asistente, cita: dict, todas: list[dict]) -> str | None:
    """None si la clienta puede cambiar o anular la cita ella misma; si no, el motivo."""
    if not a.s.cambios_citas:
        return "Para cambiar o anular esta cita llámanos al 954 42 48 13"
    motivo = a._motivo_no_cambiable(cita, todas)
    return motivo[:1].upper() + motivo[1:] if motivo else None


def _vigentes(a: Asistente, ficha_id: int) -> list[dict]:
    try:
        return a._citas_vigentes(ficha_id)
    except KoiboxError:
        raise HTTPException(503, "La agenda no responde ahora; prueba en unos minutos") from None


def _cita(a: Asistente, tel: str, ficha_id: int, cita_id: int) -> tuple[dict, list[dict]]:
    _ficha_ok(a, tel, ficha_id)
    citas = _vigentes(a, ficha_id)
    cita = next((c for c in citas if c.get("id") == cita_id), None)
    if cita is None:
        raise HTTPException(404, "Esa cita ya no está vigente")
    motivo = _puede(a, cita, citas)
    if motivo:
        raise HTTPException(409, motivo)
    return cita, citas


@router.get("/fichas")
def fichas(tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    """Fichas de ese móvil, para recuperar la sesión al volver a abrir la página."""
    return {"fichas": _fichas(a, tel)}


@router.get("/citas")
def citas(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    _ficha_ok(a, tel, ficha)
    todas = _vigentes(a, ficha)
    salida = []
    for c in todas:
        motivo = _puede(a, c, todas)
        salida.append({
            "id": c.get("id"), "fecha": c.get("fecha"), "hora": str(c.get("hora_inicio", ""))[:5],
            "titulo": c.get("titulo") or "Cita", "profesional": _texto(c.get("user")),
            "duracion_min": int((_duracion_cita(c).total_seconds() // 60) if _duracion_cita(c) else 0),
            "se_puede_cambiar": motivo is None, "motivo": motivo})
    return {"citas": salida[:20]}


class Anular(BaseModel):
    ficha: int


@router.post("/citas/{cita_id}/anular")
def anular(cita_id: int, p: Anular, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    if not a.s.estado_anulada_id:
        raise HTTPException(409, "Para anular esta cita llámanos al 954 42 48 13")
    cita, _ = _cita(a, tel, p.ficha, cita_id)
    try:
        a._marcar_anulada(cita, "Anulada por la clienta desde la web")
    except KoiboxError:
        log.exception("No se pudo anular la cita %s", cita_id)
        raise HTTPException(503, "No hemos podido anularla; llámanos al 954 42 48 13") from None
    log.info("Cita %s anulada desde la web", cita_id)
    return {"ok": True}


@router.get("/citas/{cita_id}/huecos")
def huecos_para_cambiar(cita_id: int, ficha: int, fecha: str, request: Request, tel: str = Depends(sesion),
                        a: Asistente = Depends(get_asistente)) -> dict:
    reservas._limitar("c:" + reservas._ip(request), reservas.LIMITE_CONSULTAS)
    cita, _ = _cita(a, tel, ficha, cita_id)
    ids = _ids_servicios(cita)
    if not ids or not all(a.agenda.servicio(i) for i in ids):
        raise HTTPException(409, "Para cambiar esta cita llámanos al 954 42 48 13")
    reservas._fecha_ok(a, fecha)
    por_hora: dict[str, dict] = {}
    for h in sorted(reservas._huecos(a, fecha, ids, None), key=lambda h: h["hora"]):
        por_hora.setdefault(h["hora"], {"hora": h["hora"], "profesionales": []})["profesionales"].append(h["user"])
    return {"fecha": fecha, "horas": list(por_hora.values())}


@router.get("/citas/{cita_id}/dias")
def dias_para_cambiar(cita_id: int, ficha: int, desde: str, request: Request, tel: str = Depends(sesion),
                      a: Asistente = Depends(get_asistente)) -> dict:
    reservas._limitar("d:" + reservas._ip(request), (40, 3600))
    cita, _ = _cita(a, tel, ficha, cita_id)
    ids = _ids_servicios(cita)
    return reservas.dias_libres(a, ids, desde, 14, None)


class Cambio(BaseModel):
    ficha: int
    fecha: str
    hora: str = Field(pattern=r"^\d\d:\d\d$")
    empleada_id: int | None = None


@router.post("/citas/{cita_id}/cambiar")
def cambiar(cita_id: int, p: Cambio, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    cita, _ = _cita(a, tel, p.ficha, cita_id)
    ids = _ids_servicios(cita)
    if not ids or not all(a.agenda.servicio(i) for i in ids):
        raise HTTPException(409, "Para cambiar esta cita llámanos al 954 42 48 13")
    reservas._fecha_ok(a, p.fecha)
    libres = [h for h in reservas._huecos(a, p.fecha, ids, p.empleada_id) if h["hora"] == p.hora]
    if not libres:
        raise HTTPException(409, "Esa hora acaba de ocuparse; elige otra")
    empleada = p.empleada_id or libres[0]["user"]
    cambios = {"fecha": p.fecha, "hora_inicio": p.hora, "user": empleada, "titulo": cita.get("titulo") or "Cita"}
    duracion = _duracion_cita(cita)
    if duracion:
        inicio = datetime.strptime(f"{p.fecha} {p.hora}", "%Y-%m-%d %H:%M")
        cambios["hora_fin"] = (inicio + duracion).strftime("%H:%M")
    try:
        a.agenda.actualizar_cita(int(cita["id"]), cambios)
    except KoiboxError:
        log.exception("No se pudo cambiar la cita %s", cita_id)
        raise HTTPException(503, "No hemos podido cambiarla; llámanos al 954 42 48 13") from None
    log.info("Cita %s cambiada desde la web a %s %s", cita_id, p.fecha, p.hora)
    return {"ok": True, "fecha": p.fecha, "hora": p.hora, "profesional": a.s.empleadas.get(str(empleada), "")}
