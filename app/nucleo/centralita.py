"""Avisos de la centralita Zadarma: cada llamada terminada se apunta en la bandeja.

En Zadarma: Ajustes > Integraciones y API > Notificaciones, «Sobre llamadas de la centralita»,
con la dirección https://<servidor>/api/v1/zadarma/aviso y los avisos NOTIFY_END y NOTIFY_OUT_END.
Zadarma comprueba la dirección con un GET ?zd_echo=... y firma cada aviso en la cabecera
`Signature` (HMAC-SHA1 en base64 con la clave secreta de la API, ZADARMA_API_SECRET).

Una entrante no contestada crea la tarea «devolver llamada»; cualquier llamada contestada
con ese número la da por hecha (ver comunicacion.registrar_llamada).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
from datetime import datetime
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from .api import nucleo_actual
from .comunicacion import registrar_llamada
from .modelos import Llamada
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.centralita")
router = APIRouter(prefix="/api/v1", tags=["centralita"])


def firma_zadarma(secreto: str, texto: str) -> str:
    return base64.b64encode(hmac.new(secreto.encode(), texto.encode(), hashlib.sha1).hexdigest().encode()).decode()


def _inicio(texto: str) -> datetime | None:
    """Zadarma manda la hora de la cuenta sin zona ('2026-12-17 19:00:05')."""
    try:
        return datetime.fromisoformat(texto).replace(tzinfo=ZoneInfo(os.environ.get("TZ_NEGOCIO", "Europe/Madrid")))
    except (TypeError, ValueError):
        return None


@router.get("/zadarma/aviso", response_class=PlainTextResponse)
def comprobar(zd_echo: str = "") -> str:
    return zd_echo


@router.post("/zadarma/aviso")
async def aviso(request: Request, n: Nucleo = Depends(nucleo_actual)) -> dict:
    secreto = os.environ.get("ZADARMA_API_SECRET", "").strip()
    if not secreto:
        raise HTTPException(503, "Falta ZADARMA_API_SECRET")
    datos = {k: v[0] for k, v in parse_qs((await request.body()).decode(), keep_blank_values=True).items()}
    evento = datos.get("event", "")
    if evento == "NOTIFY_END":
        firmado = datos.get("caller_id", "") + datos.get("called_did", "") + datos.get("call_start", "")
        telefono, sentido = datos.get("caller_id", ""), "entrante"
    elif evento == "NOTIFY_RECORD":  # la grabación ya se puede descargar
        firmado = datos.get("pbx_call_id", "") + datos.get("call_id_with_rec", "")
        if not hmac.compare_digest(request.headers.get("Signature", ""), firma_zadarma(secreto, firmado)):
            raise HTTPException(401, "Firma no válida")
        with n.sesiones() as s:
            llamada = s.scalar(select(Llamada).where(Llamada.id_externo == datos.get("pbx_call_id", "")))
            if llamada is not None and datos.get("call_id_with_rec") and not llamada.grabacion_id:
                llamada.grabacion_id = datos["call_id_with_rec"]
                s.commit()
        return {"ok": True}
    elif evento == "NOTIFY_OUT_END":
        firmado = datos.get("internal", "") + datos.get("destination", "") + datos.get("call_start", "")
        telefono, sentido = datos.get("destination", ""), "saliente"
    else:
        return {"ok": True, "ignorado": evento or "sin evento"}  # el resto de avisos no se usan
    if not hmac.compare_digest(request.headers.get("Signature", ""), firma_zadarma(secreto, firmado)):
        raise HTTPException(401, "Firma no válida")
    try:
        duracion = int(datos.get("duration") or 0)
    except ValueError:
        duracion = 0
    estado = "atendida" if datos.get("disposition") == "answered" else "perdida"
    with n.sesiones() as s:
        llamada = registrar_llamada(s, telefono=telefono, sentido=sentido, estado=estado, duracion_seg=duracion,
                                    atendida_por=datos.get("internal", ""), inicio=_inicio(datos.get("call_start", "")),
                                    id_externo=datos.get("pbx_call_id") or None)
        if llamada is not None and datos.get("is_recorded") == "1":
            llamada.grabacion_id = datos.get("call_id_with_rec", "")
        s.commit()
    return {"ok": True}
