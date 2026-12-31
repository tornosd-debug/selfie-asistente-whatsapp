"""Envío y recepción de mensajes con la WhatsApp Cloud API de Meta (sin intermediarios)."""

from __future__ import annotations

import hashlib
import contextlib
import contextvars
import hmac
import logging
import os

import httpx


def firma_valida(app_secret: str, cuerpo: bytes, cabecera: str | None) -> bool:
    """Comprueba la cabecera X-Hub-Signature-256 que Meta añade a cada webhook."""
    if not cabecera or not cabecera.startswith("sha256="):
        return False
    esperado = hmac.new(app_secret.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera.removeprefix("sha256="))


def extraer_mensajes(payload: dict) -> list[dict]:
    """Devuelve [{id, telefono, nombre, tipo, texto}] de un webhook de Meta."""
    salida = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            nombres = {c.get("wa_id"): c.get("profile", {}).get("name", "")
                       for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                tipo = m.get("type")
                texto = ""
                if tipo == "text":
                    texto = m.get("text", {}).get("body", "")
                elif tipo == "button":
                    texto = m.get("button", {}).get("text", "")
                elif tipo == "interactive":
                    inter = m.get("interactive", {})
                    elegido = inter.get("button_reply") or inter.get("list_reply") or {}
                    texto = elegido.get("title", "")
                salida.append({
                    "id": m.get("id"), "telefono": m.get("from"),
                    "nombre": nombres.get(m.get("from"), ""), "tipo": tipo, "texto": texto,
                })
    return salida

log = logging.getLogger("selfie.whatsapp")

# Interruptor general: ENVIOS_AUTOMATICOS=no corta todo lo que sale a clientas sin que una persona lo pida
# (respuestas de OlivIA, avisos, recordatorios, confirmaciones). Siguen saliendo los envíos que hace una persona
# desde la app (contestar en el Chat, reabrir, enlace de firma) y los códigos que la propia clienta pide.
_MANUAL = contextvars.ContextVar("envio_manual", default=False)


class EnviosPausados(RuntimeError):
    """El interruptor general de envíos automáticos está apagado."""


def envios_automaticos() -> bool:
    return os.environ.get("ENVIOS_AUTOMATICOS", "si").strip().lower() != "no"


@contextlib.contextmanager
def envio_manual():
    """Marca el envío como pedido por una persona: pasa aunque los automáticos estén apagados."""
    token = _MANUAL.set(True)
    try:
        yield
    finally:
        _MANUAL.reset(token)


def comprobar_envio() -> None:
    if not envios_automaticos() and not _MANUAL.get():
        log.warning("Envío automático bloqueado (ENVIOS_AUTOMATICOS=no)")
        raise EnviosPausados("Envíos automáticos apagados")


class WhatsAppClient:
    def __init__(self, token: str, phone_number_id: str, version: str = "v25.0",
                 http: httpx.Client | None = None):
        self._http = http or httpx.Client(timeout=20.0)
        self._url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
        self._headers = {"Authorization": f"Bearer {token}"}

    def _post(self, cuerpo: dict) -> dict:
        resp = self._http.post(self._url, headers=self._headers, json=cuerpo)
        if resp.is_error:
            # El cuerpo de Meta explica el motivo (número no permitido, ventana de 24 h, token caducado...).
            log.error("WhatsApp rechazó el envío (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    def enviar_texto(self, telefono: str, texto: str, responde_a: str | None = None) -> dict:
        comprobar_envio()
        cuerpo = {
            "messaging_product": "whatsapp", "to": telefono, "type": "text",
            "text": {"body": texto[:4096], "preview_url": False},
        }
        if responde_a:  # cita el mensaje original, como «Responder» en WhatsApp
            cuerpo["context"] = {"message_id": responde_a}
        return self._post(cuerpo)

    def enviar_reaccion(self, telefono: str, wamid: str, emoji: str) -> dict:
        """Reacciona a un mensaje (de menos de 30 días); con emoji vacío quita la reacción."""
        comprobar_envio()
        return self._post({"messaging_product": "whatsapp", "to": telefono, "type": "reaction",
                           "reaction": {"message_id": wamid, "emoji": emoji}})

    def enviar_opciones(self, telefono: str, texto: str, opciones: list[str]) -> dict:
        """Mensaje con opciones que la clienta toca en vez de escribir. Hasta 3 cortas (≤ 20 letras):
        botones; si no, lista desplegable (hasta 10, ≤ 24 letras). Lo que toca llega como texto normal."""
        comprobar_envio()
        opciones = [o.strip() for o in opciones if o and o.strip()][:10]
        cuerpo = {"text": texto[:1024] or "Elige una opción"}
        if len(opciones) <= 3 and all(len(o) <= 20 for o in opciones):
            interactivo = {"type": "button", "body": cuerpo, "action": {"buttons": [
                {"type": "reply", "reply": {"id": f"op{i}", "title": o}} for i, o in enumerate(opciones)]}}
        else:
            interactivo = {"type": "list", "body": cuerpo, "action": {"button": "Ver opciones", "sections": [
                {"title": "Opciones", "rows": [{"id": f"op{i}", "title": o[:24]} for i, o in enumerate(opciones)]}]}}
        return self._post({"messaging_product": "whatsapp", "to": telefono, "type": "interactive",
                           "interactive": interactivo})

    def enviar_plantilla(self, telefono: str, plantilla: str, parametros: list[str],
                         idioma: str = "es", boton_url: str | None = None) -> dict:
        """Mensajes que inicia el negocio (p. ej. recordatorios): necesitan plantilla aprobada por Meta."""
        comprobar_envio()
        plantilla_meta: dict = {"name": plantilla, "language": {"code": idioma}}
        componentes: list[dict] = []
        if parametros:  # una plantilla sin variables (p. ej. «Buenas») no lleva componentes
            componentes.append({"type": "body", "parameters": [{"type": "text", "text": p} for p in parametros]})
        if boton_url is not None:  # botón URL con parte variable (el final del enlace)
            componentes.append({"type": "button", "sub_type": "url", "index": "0",
                                "parameters": [{"type": "text", "text": boton_url}]})
        if componentes:
            plantilla_meta["components"] = componentes
        return self._post({
            "messaging_product": "whatsapp", "to": telefono, "type": "template",
            "template": plantilla_meta,
        })

    def enviar_codigo(self, telefono: str, plantilla: str, codigo: str, idioma: str = "es") -> dict:
        """Código de un solo uso con una plantilla de categoría «Autenticación» (lleva botón de copiar código)."""
        return self._post({
            "messaging_product": "whatsapp", "to": telefono, "type": "template",
            "template": {
                "name": plantilla, "language": {"code": idioma},
                "components": [
                    {"type": "body", "parameters": [{"type": "text", "text": codigo}]},
                    {"type": "button", "sub_type": "url", "index": "0",
                     "parameters": [{"type": "text", "text": codigo}]},
                ],
            },
        })
