"""Mensajes directos de Instagram (Messenger Platform de Meta, cuenta profesional unida a la página de Facebook).

Usa la misma app de Meta y el mismo webhook que WhatsApp. Un mensaje de Instagram llega con
`object == "instagram"` y los datos en `entry[].messaging[]`. Dentro del asistente la persona se identifica
como `ig:<id de Instagram>` para no mezclarse con los teléfonos de WhatsApp.
"""

from __future__ import annotations

import logging
import re
import unicodedata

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


def extraer_comentarios(payload: dict, cuenta_id: str = "") -> list[dict]:
    """Comentarios nuevos en publicaciones del salón: [{id, igsid, usuario, texto, media_id}].

    Se ignoran los del propio salón y las respuestas a otros comentarios (para no contestar en cadena).
    """
    if payload.get("object") != "instagram":
        return []
    salida = []
    for entry in payload.get("entry", []):
        if cuenta_id and str(entry.get("id", "")) != cuenta_id:
            continue
        for cambio in entry.get("changes", []) or []:
            if cambio.get("field") != "comments":
                continue
            v = cambio.get("value") or {}
            autor = v.get("from") or {}
            igsid = str(autor.get("id", ""))
            if not v.get("id") or not igsid or igsid == str(entry.get("id", "")) or v.get("parent_id"):
                continue
            salida.append({"id": str(v["id"]), "igsid": igsid, "usuario": autor.get("username", ""),
                           "texto": v.get("text") or "", "media_id": str((v.get("media") or {}).get("id", ""))})
    return salida


def _normal(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sin_tildes.lower()).strip()


def coincide(palabra: str, texto: str) -> bool:
    """La palabra clave aparece como palabra entera, sin importar mayúsculas ni tildes («laser» = «LÁSER!»)."""
    p = _normal(palabra)
    return bool(p) and re.search(rf"(?<!\w){re.escape(p)}(?!\w)", _normal(texto)) is not None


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
        # graph.instagram.com documenta el token como parámetro (access_token); se manda así además de la cabecera.
        self._token_en_url = host == "graph.instagram.com"
        self._token = token

    def _p(self, extra: dict | None = None) -> dict:
        return {**(extra or {}), **({"access_token": self._token} if self._token_en_url else {})}

    def enviar_texto(self, igsid: str, texto: str) -> dict:
        """Solo se puede contestar a quien escribió en las últimas 24 h (regla de Instagram)."""
        from .whatsapp import comprobar_envio
        comprobar_envio()
        resp = self._http.post(f"{self._base}/{self._envio}/messages", headers=self._headers, params=self._p(), json={
            "recipient": {"id": igsid}, "message": {"text": texto[:1000]}, "messaging_type": "RESPONSE"})
        if resp.is_error:
            log.error("Instagram rechazó el envío (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    def usuario(self, igsid: str) -> str:
        """Nombre de usuario (o nombre) de quien escribe. Si falla, cadena vacía."""
        try:
            r = self._http.get(f"{self._base}/{igsid}", headers=self._headers, params=self._p({"fields": "username,name"}))
            if r.is_error:
                return ""
            d = r.json()
            return d.get("name") or d.get("username") or ""
        except httpx.HTTPError:
            return ""

    def suscribir_pagina(self, pagina_id: str) -> httpx.Response:
        """Pide a Meta que mande a esta app los mensajes de la página (idempotente)."""
        return self._http.post(f"{self._base}/{pagina_id}/subscribed_apps", headers=self._headers,
                               params=self._p({"subscribed_fields": "messages,messaging_postbacks"}))

    def responder_comentario(self, comentario_id: str, texto: str) -> dict:
        """Respuesta pública bajo un comentario."""
        resp = self._http.post(f"{self._base}/{comentario_id}/replies", headers=self._headers,
                               params=self._p(), data={"message": texto[:2000]})
        if resp.is_error:
            log.error("Instagram rechazó la respuesta al comentario (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    def respuesta_privada(self, comentario_id: str, texto: str) -> dict:
        """Mensaje privado a quien comentó. Instagram solo deja uno por comentario y en los 7 días siguientes."""
        resp = self._http.post(f"{self._base}/{self._envio}/messages", headers=self._headers, params=self._p(), json={
            "recipient": {"comment_id": comentario_id}, "message": {"text": texto[:1000]}})
        if resp.is_error:
            log.error("Instagram rechazó la respuesta privada (%s): %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    def perfil(self) -> dict:
        r = self._http.get(f"{self._base}/{self._envio}", headers=self._headers, params=self._p({
            "fields": "username,followers_count,follows_count,media_count"}))
        r.raise_for_status()
        return r.json()

    def publicaciones(self, limite: int = 12) -> list[dict]:
        r = self._http.get(f"{self._base}/{self._envio}/media", headers=self._headers, params=self._p({
            "fields": "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,like_count,comments_count",
            "limit": limite}))
        r.raise_for_status()
        return r.json().get("data", [])
