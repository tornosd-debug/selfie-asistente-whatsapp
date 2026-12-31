"""Llamadas contestadas por OlivIA: puente con Retell AI (voz) y el asistente de WhatsApp (cerebro).

Retell oye a la clienta, la pasa a texto y habla; en cada turno nos pide por websocket qué decir
(«custom LLM») y aquí responde el mismo `Asistente` del WhatsApp (reservas, huecos y reglas), en
modo voz: frases cortas, sin botones y sin horario.

En Retell: agente con «Custom LLM» y URL `wss://<servidor>/api/v1/voz/llm/<RETELL_WS_TOKEN>`; webhook del
agente `https://<servidor>/api/v1/voz/evento/<RETELL_WS_TOKEN>` (evento call_ended). El token es una clave
larga que se inventa david y se pone en Railway como RETELL_WS_TOKEN; sin ella el canal de voz queda apagado.

Al colgar se guarda la transcripción en el Chat de la clienta (canal teléfono). Si OlivIA pasó la llamada a
una persona (recado, algo que no pudo resolver), se crea además la tarea «devolver llamada».
"""

from __future__ import annotations

import asyncio
import random
import hmac
import logging
import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect

from .nucleo.sync import normalizar_movil
from .assistant import MARCA_FIN

log = logging.getLogger("selfie.voz")
router = APIRouter(prefix="/api/v1", tags=["voz"])

# La clienta oye siempre que habla con una IA y que la llamada se graba (aviso de protección de datos)
# david (2026-12-30): el saludo es SOLO este, sin presentarse ni avisos
SALUDO = "Selfie Beauty, ¿en qué puedo ayudarte?"
SIN_VOZ = "Ahora mismo no puedo atenderte por teléfono. Una compañera te llama en cuanto pueda. Hasta luego."
# Muletillas para no dejar silencios mientras se procesa (david 2026-12-30); se elige una al azar cada vez
MULETILLAS = ["Un momentito.", "Ya voy.", "Ahora mismo.", "Ya casi.", "Un segundo.", "No tardo.", "Estoy en ello.",
              "Ya queda poco.", "Dame nada.", "Enseguida.", "Lo miro.", "Ahora te digo.", "Ya lo veo.", "Un pelín.",
              "Casi listo.", "Un instante.", "Voy con ello.", "Ya mismo.", "Un poquito.", "Paciencia, ya voy."]
# Si la clienta interrumpe o se oye algo sin palabras, no se calla: contesta con una de estas
INTERRUPCIONES = ["Dime.", "Sí, dime.", "¿Cómo?"]
ESPERA_MOMENTITO = 1.5  # segundos sin respuesta antes de soltar una muletilla
REMINDER = "¿Hola? ¿Sigues ahí?"
OCULTO = "oculto"
SIN_NUMERO = "No me sale tu número. Dime tu nombre y qué necesitas, y una compañera te llama en cuanto pueda."
SIN_NUMERO_OTRA = "Anotado, te llamamos en cuanto podamos. ¿Algo más?"

# call_id -> {"telefono", "pasada"}; solo mientras dura la llamada y hasta que llega el aviso de fin
_llamadas: dict[str, dict] = {}


def _token_valido(token: str) -> bool:
    esperado = os.environ.get("RETELL_WS_TOKEN", "").strip()
    return bool(esperado) and hmac.compare_digest(token, esperado)


def telefono_de(origen: str | None) -> str:
    """Móvil de quien llama con el formato del asistente (34600111222), o '' si no es un número usable."""
    numero = normalizar_movil(origen)
    return numero if 9 <= len(numero) <= 15 else ""


def ultima_frase(transcript: list[dict]) -> str:
    """Lo último que dijo la clienta desde la última vez que habló el agente."""
    partes: list[str] = []
    for u in reversed(transcript or []):
        if u.get("role") == "agent":
            break
        if u.get("role") == "user" and (u.get("content") or "").strip():
            partes.append(u["content"].strip())
    return " ".join(reversed(partes))


def saludo_para(telefono: str) -> str:
    """Siempre el mismo saludo corto, se sepa o no quién llama."""
    return SALUDO


def modo_de(telefono: str) -> str:
    """«normal» (contesta la voz) o el motivo por el que no debe atender: «apagada» (Configuración › Llamadas, voz
    desactivada) o «vip» (número que siempre debe coger una persona). Si algo falla, la voz atiende como siempre."""
    try:
        from .nucleo.ajustes_llamadas import ajustes, es_vip
        from .nucleo.nucleo import nucleo_global
        n = nucleo_global()
        if n is None:
            return "normal"
        with n.sesiones() as s:
            if not ajustes(s).ia_activa:
                return "apagada"
            if telefono and es_vip(s, telefono):
                return "vip"
    except Exception:  # noqa: BLE001
        log.exception("No se pudieron leer los ajustes de llamadas")
    return "normal"


def _asistente():
    from .main import componentes  # import tardío: main importa este módulo
    return componentes()[3]


def _responder(call_id: str, telefono: str, texto: str) -> tuple[str, bool]:
    if not telefono:  # número oculto: no se puede reservar ni mirar fichas, se recoge un recado
        return (SIN_NUMERO_OTRA if _llamadas.get(call_id, {}).get("recado") else SIN_NUMERO), True
    return _asistente().responder_voz(call_id, telefono, texto)


@router.websocket("/voz/llm/{token}/{call_id}")
async def llm(ws: WebSocket, token: str, call_id: str) -> None:
    if not _token_valido(token):
        await ws.close(code=1008)
        return
    await ws.accept()
    estado = _llamadas.setdefault(call_id, {"telefono": "", "pasada": False})
    candado = asyncio.Lock()  # un turno cada vez: el historial de la llamada no se pisa
    tareas: set[asyncio.Task] = set()
    ultimo = {"id": -1}

    async def enviar(response_id: int, texto: str, completa: bool = True, colgar: bool = False) -> None:
        msg = {"response_type": "response", "response_id": response_id,
               "content": texto, "content_complete": completa}
        if colgar:
            msg["end_call"] = True  # Retell cuelga cuando acaba de decir la despedida
        await ws.send_json(msg)

    async def turno(response_id: int, texto: str) -> None:
        async with candado:
            if response_id != ultimo["id"]:  # la clienta siguió hablando: este turno ya no vale
                return
            try:
                trabajo = asyncio.ensure_future(asyncio.to_thread(_responder, call_id, estado["telefono"], texto))
                hecho, _ = await asyncio.wait([trabajo], timeout=ESPERA_MOMENTITO)
                if not hecho and response_id == ultimo["id"]:
                    await enviar(response_id, random.choice(MULETILLAS) + " ", completa=False)  # que no se quede en silencio
                dicho, pasada = await trabajo
            except Exception:  # noqa: BLE001
                log.exception("Fallo del asistente en la llamada %s", call_id)
                dicho, pasada = "Perdona, no te he entendido. ¿Me lo repites?", False
            if pasada:
                estado["pasada"] = True
                if not estado["telefono"]:
                    estado["recado"] = True
            colgar = MARCA_FIN in dicho
            dicho = dicho.replace(MARCA_FIN, "").strip()
            if response_id == ultimo["id"]:
                await enviar(response_id, dicho or "Hasta luego.", colgar=colgar)

    try:
        await ws.send_json({"response_type": "config", "config": {"auto_reconnect": False, "call_details": True}})
        # El saludo espera un instante a saber quién llama, para decir su nombre si tiene ficha
        pendiente = None
        try:
            ev = await asyncio.wait_for(ws.receive_json(), timeout=1.5)
            if ev.get("interaction_type") == "call_details":
                estado["telefono"] = telefono_de((ev.get("call") or {}).get("from_number"))
            else:
                pendiente = ev
        except asyncio.TimeoutError:
            pass
        modo = await asyncio.to_thread(modo_de, estado["telefono"])
        if modo != "normal":  # voz apagada o número VIP: no se atiende, se pide a una persona que devuelva la llamada
            estado["pasada"], estado["motivo"] = True, modo
            await enviar(0, SIN_VOZ, colgar=True)
            try:
                await asyncio.wait_for(ws.receive_json(), timeout=10)  # Retell cuelga y cierra; no hace falta más
            except asyncio.TimeoutError:
                pass
            return
        await enviar(0, await asyncio.to_thread(saludo_para, estado["telefono"]))
        while True:
            ev, pendiente = (pendiente, None) if pendiente else (await ws.receive_json(), None)
            tipo = ev.get("interaction_type")
            if tipo == "call_details":
                origen = (ev.get("call") or {}).get("from_number")
                estado["telefono"] = telefono_de(origen)
            elif tipo == "ping_pong":
                await ws.send_json({"response_type": "ping_pong", "timestamp": int(time.time() * 1000)})
            elif tipo == "reminder_required":
                ultimo["id"] = ev.get("response_id", -1)
                await enviar(ultimo["id"], REMINDER)
            elif tipo == "response_required":
                ultimo["id"] = ev.get("response_id", -1)
                texto = ultima_frase(ev.get("transcript") or [])
                if not texto:
                    await enviar(ultimo["id"], random.choice(INTERRUPCIONES))
                    continue
                t = asyncio.create_task(turno(ultimo["id"], texto))
                tareas.add(t)
                t.add_done_callback(tareas.discard)
    except WebSocketDisconnect:
        pass
    finally:
        for t in tareas:
            t.cancel()


def transcripcion_texto(call: dict) -> str:
    lineas = []
    for u in call.get("transcript_object") or []:
        quien = "Clienta" if u.get("role") == "user" else "OlivIA"
        if (u.get("content") or "").strip():
            lineas.append(f"{quien}: {u['content'].strip()}")
    return "\n".join(lineas) or (call.get("transcript") or "").strip()


@router.post("/voz/evento/{token}")
async def evento(token: str, request: Request) -> dict:
    """Aviso de Retell al colgar: guarda la transcripción en el Chat y, si hace falta, la tarea de devolver llamada."""
    if not _token_valido(token):
        raise HTTPException(401, "Token no válido")
    cuerpo = await request.json()
    if cuerpo.get("event") != "call_ended":
        return {"ok": True, "ignorado": cuerpo.get("event", "")}
    call = cuerpo.get("call") or {}
    call_id = call.get("call_id") or ""
    estado = _llamadas.pop(call_id, {})
    telefono = estado.get("telefono") or telefono_de(call.get("from_number")) or OCULTO
    try:
        _asistente().cerrar_voz(call_id, "" if telefono == OCULTO else telefono)
    except Exception:  # noqa: BLE001
        log.exception("No se pudo cerrar la llamada %s", call_id)
    texto = transcripcion_texto(call)
    if not texto:
        return {"ok": True, "vacia": True}
    inicio, fin = call.get("start_timestamp"), call.get("end_timestamp")
    segundos = int((fin - inicio) / 1000) if inicio and fin else 0
    duracion = f"{segundos // 60} min {segundos % 60} s" if segundos >= 60 else f"{segundos} s"
    cabecera = f"Llamada atendida por OlivIA ({duracion})"
    if call.get("recording_url"):
        cabecera += f" · Audio: {call['recording_url']}"
    from .nucleo.nucleo import nucleo_global
    n = nucleo_global()
    if n is None:
        return {"ok": False, "motivo": "sin núcleo"}
    from .nucleo.comunicacion import conversacion, registrar_mensaje
    from .nucleo.modelos import Tarea
    from sqlalchemy import select
    with n.sesiones() as s:
        cuando = datetime.fromtimestamp(inicio / 1000, tz=timezone.utc) if inicio else None
        registrar_mensaje(s, canal="telefono", contacto=telefono, sentido="entrante", autor="sistema",
                          texto=f"{cabecera}\n{texto}", id_externo=f"retell:{call_id}" if call_id else None,
                          cuando=cuando)
        if estado.get("pasada"):
            conv = conversacion(s, "telefono", telefono)
            pendiente = s.scalar(select(Tarea.id).where(Tarea.tipo == "devolver_llamada",
                                                        Tarea.conversacion_id == conv.id, Tarea.hecha_en.is_(None)))
            if pendiente is None:
                nombre = conv.clienta.nombre_completo if conv.clienta else (f"+{telefono}" if telefono != OCULTO
                                                                          else "número oculto")
                motivo = {"apagada": "OlivIA no atiende ahora", "vip": "teléfono VIP"}.get(estado.get("motivo"), "dejó recado a OlivIA")
                s.add(Tarea(tipo="devolver_llamada", titulo=f"Devolver llamada a {nombre} ({motivo})",
                            clienta_id=conv.clienta_id, conversacion_id=conv.id))
            conv.estado = "abierta"
        s.commit()
    return {"ok": True}
