"""Resumen de las llamadas de la centralita: Zadarma graba y transcribe, Claude resume y OlivIA lo deja en el Chat.

Flujo (cada pasada del planificador, ver ciclo_en_segundo_plano):
1. Una llamada atendida con grabación (`grabacion_id`) se pide a Zadarma para transcribir (PUT /v1/speech_recognition/).
2. En las pasadas siguientes se pregunta por el resultado (GET). Cuando está «recognized» se arma el texto,
   Claude escribe el resumen y se guarda como un mensaje del sistema «📞 …» en la conversación de esa clienta
   (la de WhatsApp si existe, y siempre la del teléfono). La transcripción completa queda en la llamada.

Hace falta ZADARMA_API_KEY y ZADARMA_API_SECRET en Railway, y en Zadarma (Mi centralita > cada extensión >
Grabación) la opción «Para reconocimiento manual», que es la que deja pedir la transcripción por la API.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .modelos import Conversacion, Llamada, Mensaje, ahora
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.llamadas_ia")

API = "https://api.zadarma.com"
MIN_SEGUNDOS = 12          # llamadas más cortas casi nunca llevan nada que resumir
MAX_INTENTOS = 30          # pasadas (cada ~5 min) esperando a que Zadarma termine de transcribir
VENTANA_DIAS = 3
LIMITE_TRANSCRIPCION = 12000  # caracteres que se mandan a Claude

PROMPT_RESUMEN = """Eres la asistente interna de Selfie Beauty, un centro de estética y peluquería. Te paso la transcripción \
automática de una llamada de teléfono (puede tener errores de reconocimiento; «Voz 1» y «Voz 2» son las dos personas, deduce \
cuál es la clienta y cuál el centro). Escribe un resumen para el equipo en español, de 1 a 4 líneas cortas, sin saludos: \
motivo de la llamada, lo acordado (cita con día, hora y servicio si se cogió) y lo que queda pendiente por hacer. \
No inventes nada que no esté en el texto. Si no hay contenido útil (silencio, ruido, equivocación), responde solo: «Sin contenido».

Transcripción:
{texto}"""


def claves() -> tuple[str, str]:
    return os.environ.get("ZADARMA_API_KEY", "").strip(), os.environ.get("ZADARMA_API_SECRET", "").strip()


def firmar(secreto: str, metodo: str, parametros: dict) -> str:
    """Firma de la API de Zadarma: base64(HMAC-SHA1 en hex de «método + parámetros + md5(parámetros)»)."""
    cadena = urlencode(sorted(parametros.items()))
    base = metodo + cadena + hashlib.md5(cadena.encode()).hexdigest()
    return base64.b64encode(hmac.new(secreto.encode(), base.encode(), hashlib.sha1).hexdigest().encode()).decode()


def llamar_api(verbo: str, metodo: str, parametros: dict, cliente: httpx.Client | None = None) -> dict:
    """verbo GET o PUT; metodo como «/v1/speech_recognition/». Devuelve el JSON de Zadarma."""
    clave, secreto = claves()
    if not clave or not secreto:
        raise RuntimeError("Faltan ZADARMA_API_KEY y ZADARMA_API_SECRET")
    cabecera = {"Authorization": f"{clave}:{firmar(secreto, metodo, parametros)}"}
    c = cliente or httpx.Client(timeout=30)
    try:
        if verbo == "GET":
            r = c.get(API + metodo, params=parametros, headers=cabecera)
        else:
            r = c.request(verbo, API + metodo, data=parametros, headers=cabecera)
        return r.json()
    finally:
        if cliente is None:
            c.close()


def texto_de(resultado: dict) -> str:
    """Frases de la transcripción con su voz (canal) delante, en el orden que da Zadarma."""
    lineas = []
    for f in resultado.get("phrases") or []:
        frase = (f.get("result") or "").strip()
        if frase:
            lineas.append(f"Voz {f.get('channel', '?')}: {frase}")
    return "\n".join(lineas)


def resumir(texto: str, claude=None) -> str:
    if not texto.strip():
        return "Sin contenido"
    import anthropic
    from ..config import Settings
    claude = claude or anthropic.Anthropic()
    modelo = os.environ.get("CLAUDE_MODEL", Settings.claude_model)
    r = claude.messages.create(model=modelo, max_tokens=400,
                               messages=[{"role": "user", "content": PROMPT_RESUMEN.format(texto=texto[:LIMITE_TRANSCRIPCION])}])
    return "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip() or "Sin contenido"


def _mensaje_resumen(llamada: Llamada) -> str:
    m, seg = divmod(llamada.duracion_seg, 60)
    sentido = "entrante" if llamada.sentido == "entrante" else "saliente"
    return f"📞 Llamada {sentido} · {m}:{seg:02d}\n{llamada.resumen}"


def _guardar_en_chat(s: Session, llamada: Llamada) -> None:
    """Pone el resumen en la conversación del teléfono y, si hay una de WhatsApp con ese número, también en ella."""
    texto = _mensaje_resumen(llamada)
    destinos = []
    if llamada.conversacion_id:
        destinos.append(llamada.conversacion_id)
    tel = s.get(Conversacion, llamada.conversacion_id) if llamada.conversacion_id else None
    if tel is not None:
        wa = s.scalar(select(Conversacion).where(Conversacion.canal == "whatsapp", Conversacion.contacto == tel.contacto))
        if wa is not None:
            destinos.append(wa.id)
    for cid in destinos:
        s.add(Mensaje(conversacion_id=cid, sentido="entrante", autor="sistema", texto=texto, creado=llamada.inicio))


def procesar(s: Session, cliente: httpx.Client | None = None, claude=None) -> int:
    """Una pasada: pide, consulta y resume. Devuelve cuántas llamadas se terminaron."""
    desde = ahora() - timedelta(days=VENTANA_DIAS)
    pendientes = s.scalars(select(Llamada).where(
        Llamada.estado == "atendida", Llamada.grabacion_id != "", Llamada.proceso.in_(["", "pedida"]),
        Llamada.duracion_seg >= MIN_SEGUNDOS, Llamada.inicio >= desde).order_by(Llamada.inicio).limit(10)).all()
    hechas = 0
    for ll in pendientes:
        try:
            if ll.proceso == "":
                r = llamar_api("PUT", "/v1/speech_recognition/", {"call_id": ll.grabacion_id, "lang": "es-ES"}, cliente)
                if r.get("status") != "success":
                    ll.intentos += 1
                    log.warning("Zadarma no aceptó transcribir la llamada %s: %s", ll.id, r)
                else:
                    ll.proceso = "pedida"
            else:
                r = llamar_api("GET", "/v1/speech_recognition/", {"call_id": ll.grabacion_id, "return": "phrases"}, cliente)
                estado = r.get("recognitionStatus", "")
                if r.get("status") == "success" and estado == "recognized":
                    ll.transcripcion = texto_de(r)
                    ll.resumen = resumir(ll.transcripcion, claude)
                    ll.proceso = "listo"
                    if ll.resumen.strip(" .").lower() != "sin contenido":
                        _guardar_en_chat(s, ll)
                    hechas += 1
                elif estado in ("error", "not available for recognize"):
                    ll.proceso = "error"
                else:
                    ll.intentos += 1
            if ll.intentos >= MAX_INTENTOS and ll.proceso != "listo":
                ll.proceso = "error"
        except Exception:  # noqa: BLE001 - una llamada con problemas no frena las demás
            ll.intentos += 1
            log.exception("Fallo al procesar la llamada %s", ll.id)
        s.commit()
    return hechas


def ciclo_en_segundo_plano(n: Nucleo) -> None:
    if not all(claves()):
        return
    try:
        with n.sesiones() as s:
            procesar(s)
    except Exception:  # noqa: BLE001
        log.exception("Llamadas: fallo en la pasada de resúmenes")
