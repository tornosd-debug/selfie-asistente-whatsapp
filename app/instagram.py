"""Mensajes directos de Instagram (Messenger Platform de Meta, cuenta profesional unida a la página de Facebook).

Usa la misma app de Meta y el mismo webhook que WhatsApp. Un mensaje de Instagram llega con
`object == "instagram"` y los datos en `entry[].messaging[]`. Dentro del asistente la persona se identifica
como `ig:<id de Instagram>` para no mezclarse con los teléfonos de WhatsApp.
"""

from __future__ import annotations

import logging

import httpx

log = logging.getLogger("selfie.instagram")

PREFIJO = "ig:"


def clave(igsid: str) -> str:
    """Identificador de la persona dentro del asistente (memoria, pausas)."""
    return f"{PREFIJO}{igsid}"


def es_clave(valor: str) -> bool:
    return valor.startswith(PREFIJO)


def sin_prefijo(valor: str) -> str:
    return valor.removeprefix(PREFIJO)


def _texto_adjuntos(m: dict) -> str:
    tipos = [a.get("type") or "adjunto" for a in m.get("attachments") or []]
    return "[" + ", ".join(tipos) + "]" if tipos else ""


def extraer_directos(payload: dict, cuenta_id: str = "") -> tuple[list[dict], list[dict]]:
    """(entrantes, ecos) de un webhook de Instagram.

    entrantes: [{id, igsid, tipo, texto}] mensajes de una persona al salón.
    ecos: [{id, igsid, texto}] mensajes que el equipo mandó desde la app de Instagram (para pausar a OlivIA).
    Si se indica cuenta_id, se ignoran los avisos de otras cuentas.
    """
    if payload.get("object") != "instagram":
        return [], []
    entrantes, ecos = [], []
    for entry in payload.get("entry", []):
        if cuenta_id and str(entry.get("id", "")) != cuenta_id:
            continue
        for ev in entry.get("messaging", []) or []:
            m = ev.get("message")
            if not m or m.get("is_deleted"):
                continue
            texto = m.get("text") or ""
            if m.get("is_echo"):
                otra = str((ev.get("recipient") or {}).get("id", ""))
                if otra:
                    ecos.append({"id": m.get("mid"), "igsid": otra, "texto": texto or _texto_adjuntos(m) or "[mensaje]"})
                continue
            igsid = str((ev.get("sender") or {}).get("id", ""))
            if not igsid:
                continue
            entrantes.append({"id": m.get("mid"), "igsid": igsid,
                              "tipo": "text" if texto else "otro",
                              "texto": texto or _texto_adjuntos(m)})
    return entrantes, ecos


class InstagramClient:
    def __init__(self, token: str, version: str = "v25.0", http: httpx.Client | None = None,
                 envio_id: str = "me", host: str = "graph.facebook.com"):
        self._http = http or httpx.Client(timeout=20.0)
        # graph.facebook.com con token de página o de usuario del sistema; graph.instagram.com con el token
        # de usuario de Instagram que genera la pantalla «Generar tokens de acceso» de la app de Meta.
        self._base = f"https://{host}/{version}"
        # Con token de página basta «me». Con el token de usuario del sistema (inicio de sesión unificado)
        # se envía desde el id de la cuenta de Instagram.
        self._envio = envio_id or "me"
        self._headers = {"Authorization": f"Bearer {token}"}

    def enviar_texto(self, igsid: str, texto: str) -> dict:
        """Solo se puede contestar a quien escribió en las últimas 24 h (regla de Instagram)."""
        resp = self._http.post(f"{self._base}/{self._envio}/messages", headers=self._headers, json={
            "recipient": {"id": igsid}, "message": {"text": texto[:1000]}, "messaging_type": "RESPONSE"})
        if resp.is_error:
            log.error("Instagram rechazó el envío (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    def usuario(self, igsid: str) -> str:
        """Nombre de usuario (o nombre) de quien escribe. Si falla, cadena vacía."""
        try:
            r = self._http.get(f"{self._base}/{igsid}", headers=self._headers, params={"fields": "username,name"})
            if r.is_error:
                return ""
            d = r.json()
            return d.get("name") or d.get("username") or ""
        except httpx.HTTPError:
            return ""

    def suscribir_pagina(self, pagina_id: str) -> httpx.Response:
        """Pide a Meta que mande a esta app los mensajes de la página (idempotente)."""
        return self._http.post(f"{self._base}/{pagina_id}/subscribed_apps", headers=self._headers,
                               params={"subscribed_fields": "messages,messaging_postbacks"})
