"""Clientas de OlivIA → Google Contactos (david, 2026-12-21).

OlivIA mantiene en la lista de contactos de Google del centro una ficha por clienta activa, con el código de clienta en el campo «Prefijo»
(sale delante del nombre: «1234 Ana Pérez»), móvil, fijo, correo y cumpleaños. Así el móvil del equipo reconoce quién llama o escribe. Nunca se
envían notas, datos de salud ni DNI. Solo se tocan los contactos que OlivIA creó (quedan apuntados en `contactos_google` y en el
grupo «Clientas OlivIA»); los contactos que ya tuvieras en Google no se modifican ni se borran. Una clienta que pasa a no activa,
o que se une a otra ficha, se quita de Google. Lo que se edite a mano en un contacto de OlivIA se pisa en la siguiente pasada.

Conexión (OAuth con refresh token guardado cifrado con NUCLEO_CLAVE_CIFRADO). Una cuenta de servicio no vale: la API de Personas
solo deja a una cuenta de servicio leer contactos de un dominio de Workspace, no los de un Gmail normal.
  Cliente OAuth («Aplicación web») en el proyecto de Google Cloud, con la API de Google People activada. Se sube el .json que
  descarga Google desde /equipo/google-contactos.html (o variables GOOGLE_OAUTH_CLIENT_ID y GOOGLE_OAUTH_CLIENT_SECRET).
  GOOGLE_URL_PUBLICA  opcional; por defecto la de Railway. «URI de redireccionamiento» del cliente:
                      <url>/api/v1/google-contactos/callback
La pantalla de consentimiento debe estar «En producción»: en «Prueba» Google caduca el acceso a los 7 días.
El planificador trabaja cada 15 minutos en lotes pequeños (Google limita las escrituras por minuto).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, sesion, solo_admin
from .modelos import AjustesContactos, Clienta, ContactoGoogle, ahora
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.google_contactos")
router = APIRouter(prefix="/api/v1/google-contactos", tags=["google-contactos"])

URL_PUBLICA = "https://selfie-asistente-whatsapp-production.up.railway.app"
AUTORIZAR = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO = "https://www.googleapis.com/oauth2/v2/userinfo"
API = "https://people.googleapis.com/v1"
AMBITOS = "https://www.googleapis.com/auth/contacts https://www.googleapis.com/auth/userinfo.email"
GRUPO = "Clientas OlivIA"
CAMPOS = "names,phoneNumbers,emailAddresses,birthdays"
CREAR_LOTE = 200  # por pasada (máximo de la API por llamada)
ACTUALIZAR_LOTE = 60
QUITAR_LOTE = 200
_acceso: tuple[str, float] = ("", 0.0)


def _redirect() -> str:
    return (os.environ.get("GOOGLE_URL_PUBLICA", "").strip() or URL_PUBLICA).rstrip("/") + "/api/v1/google-contactos/callback"


def _post(url: str, **kw) -> httpx.Response:
    return httpx.post(url, timeout=60, **kw)


def _request(metodo: str, url: str, **kw) -> httpx.Response:
    return httpx.request(metodo, url, timeout=60, **kw)


def _cliente(s: Session, n: Nucleo | None) -> tuple[str, str]:
    """(client_id, client_secret): primero lo subido a la app (cifrado), si no las variables de Railway."""
    fila = s.get(AjustesContactos, 1)
    if fila is not None and fila.cliente_oauth and n is not None and n.cifrador is not None:
        try:
            d = json.loads(n.cifrador.descifrar(fila.cliente_oauth))
            return d.get("client_id", ""), d.get("client_secret", "")
        except Exception:  # noqa: BLE001
            pass
    return os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip(), os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()


def _leer_cliente(crudo: str) -> dict | None:
    """El .json de Google trae {"web": {...}} (o «installed»); también se admite {client_id, client_secret} sueltos."""
    i, j = crudo.find("{"), crudo.rfind("}")
    try:
        d = json.loads(crudo[i:j + 1])
    except ValueError:
        return None
    if isinstance(d, dict):
        d = d.get("web") or d.get("installed") or d
    if isinstance(d, dict) and d.get("client_id") and d.get("client_secret"):
        return {"client_id": str(d["client_id"]).strip(), "client_secret": str(d["client_secret"]).strip()}
    return None


def _token(s: Session, n: Nucleo, fila: AjustesContactos) -> str:
    global _acceso
    if _acceso[0] and time.monotonic() < _acceso[1]:
        return _acceso[0]
    cid, secreto = _cliente(s, n)
    r = _post(TOKEN_URL, data={"grant_type": "refresh_token", "refresh_token": n.cifrador.descifrar(fila.refresh_token),
                               "client_id": cid, "client_secret": secreto})
    if r.status_code != 200:
        raise RuntimeError(f"Google rechazó el acceso ({r.status_code}): hay que volver a conectar la cuenta")
    d = r.json()
    _acceso = (d["access_token"], time.monotonic() + max(60, int(d.get("expires_in", 3600)) - 120))
    return _acceso[0]


# --- Qué clientas van y cómo se ven -------------------------------------------------------------

def telefono(c: Clienta, fijo: bool = False) -> str:
    """Número con «+» y prefijo de país (España por defecto); vacío si no hay uno usable."""
    if fijo:
        d = "".join(ch for ch in c.fijo if ch.isdigit())
    else:
        d = c.movil_normalizado or "".join(ch for ch in c.movil if ch.isdigit())
    if len(d) == 9:
        d = "34" + d
    return "+" + d if len(d) >= 10 else ""


def contacto(c: Clienta) -> dict:
    """Lo que se escribe en Google. Regla de la app: el código de clienta siempre delante del nombre."""
    nombre = c.nombre.strip() or c.apellido1.strip()
    apellidos = " ".join(x for x in (c.apellido1.strip(), c.apellido2.strip()) if x) if c.nombre.strip() else ""
    n: dict = {"givenName": nombre, "familyName": apellidos}
    if c.codigo.strip():
        n["honorificPrefix"] = c.codigo.strip()  # campo «Prefijo» de Google: sale delante del nombre (regla de david)
    p: dict = {"names": [n]}
    tels = [{"value": v, "type": t} for v, t in ((telefono(c), "mobile"), (telefono(c, True), "home")) if v]
    if len(tels) == 2 and tels[0]["value"] == tels[1]["value"]:
        tels = tels[:1]
    if tels:
        p["phoneNumbers"] = tels
    if c.email.strip():
        p["emailAddresses"] = [{"value": c.email.strip(), "type": "home"}]
    if c.fecha_nacimiento:
        f = c.fecha_nacimiento
        p["birthdays"] = [{"date": {"year": f.year, "month": f.month, "day": f.day}}]
    return p


def elegibles(s: Session) -> dict[int, dict]:
    """Clientas activas, no unidas a otra ficha, con nombre y algún teléfono o correo."""
    res = {}
    for c in s.scalars(select(Clienta).where(Clienta.activa.is_(True), Clienta.baja_manual.is_(False), Clienta.unida_a_id.is_(None))):
        if not (c.nombre.strip() or c.apellido1.strip()):
            continue
        p = contacto(c)
        if "phoneNumbers" in p or "emailAddresses" in p:
            res[c.id] = p
    return res


def _huella(p: dict) -> str:
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# --- Pasada ------------------------------------------------------------------------------------

def _grupo(fila: AjustesContactos, h: dict) -> str:
    if fila.grupo:
        return fila.grupo
    r = _post(f"{API}/contactGroups", headers=h, json={"contactGroup": {"name": GRUPO}})
    if r.status_code == 200:
        fila.grupo = r.json().get("resourceName", "")
    elif r.status_code == 409:  # ya existe un grupo con ese nombre: se busca
        q = _request("GET", f"{API}/contactGroups", headers=h, params={"pageSize": 200})
        for g in (q.json().get("contactGroups", []) if q.status_code == 200 else []):
            if g.get("name") == GRUPO:
                fila.grupo = g["resourceName"]
    else:
        raise RuntimeError(f"No se pudo crear el grupo en Google ({r.status_code}): {r.text[:200]}")
    return fila.grupo


def sincronizar(s: Session, n: Nucleo) -> dict:
    """Una pasada: quita, crea y actualiza en lotes. Devuelve lo hecho y lo que queda."""
    fila = s.get(AjustesContactos, 1)
    if fila is None or not fila.refresh_token or n.cifrador is None:
        return {"activa": False}
    quedan = {"crear": 0, "actualizar": 0}
    hecho = {"creados": 0, "actualizados": 0, "quitados": 0}
    try:
        h = {"Authorization": f"Bearer {_token(s, n, fila)}"}
        deseados = elegibles(s)
        enlaces = {e.clienta_id: e for e in s.scalars(select(ContactoGoogle))}
        # 1) fuera: ya no activas / unidas / sin datos
        fuera = [e for cid, e in enlaces.items() if cid not in deseados and e.recurso][:QUITAR_LOTE]
        if fuera:
            r = _post(f"{API}/people:batchDeleteContacts", headers=h, json={"resourceNames": [e.recurso for e in fuera]})
            if r.status_code not in (200, 404):
                raise RuntimeError(f"No se pudieron quitar contactos ({r.status_code}): {r.text[:200]}")
            for e in fuera:
                s.delete(e)
            hecho["quitados"] = len(fuera)
        for cid, e in list(enlaces.items()):
            if cid not in deseados and not e.recurso:
                s.delete(e)
        # 2) nuevas
        nuevas = [cid for cid in deseados if cid not in enlaces]
        quedan["crear"] = max(0, len(nuevas) - CREAR_LOTE)
        lote = nuevas[:CREAR_LOTE]
        if lote:
            grupo = _grupo(fila, h)
            cuerpos = []
            for cid in lote:
                p = dict(deseados[cid])
                if grupo:
                    p["memberships"] = [{"contactGroupMembership": {"contactGroupResourceName": grupo}}]
                cuerpos.append({"contactPerson": p})
            r = _post(f"{API}/people:batchCreateContacts", headers=h, json={"contacts": cuerpos, "readMask": "names"})
            if r.status_code != 200:
                raise RuntimeError(f"No se pudieron crear contactos ({r.status_code}): {r.text[:200]}")
            for cid, res in zip(lote, r.json().get("createdPeople", [])):
                p = res.get("person") or {}
                if p.get("resourceName"):
                    s.add(ContactoGoogle(clienta_id=cid, recurso=p["resourceName"], etag=p.get("etag", ""), huella=_huella(deseados[cid])))
                    hecho["creados"] += 1
        # 3) cambiadas
        cambiadas = [cid for cid, e in enlaces.items() if cid in deseados and e.recurso and e.huella != _huella(deseados[cid])]
        quedan["actualizar"] = max(0, len(cambiadas) - ACTUALIZAR_LOTE)
        for cid in cambiadas[:ACTUALIZAR_LOTE]:
            e = enlaces[cid]
            for intento in range(2):
                r = _request("PATCH", f"{API}/{e.recurso}:updateContact", headers=h, params={"updatePersonFields": CAMPOS},
                             json={**deseados[cid], "etag": e.etag})
                if r.status_code == 400 and intento == 0 and "etag" in r.text.lower():  # editado a mano en Google: se relee el etag
                    g = _request("GET", f"{API}/{e.recurso}", headers=h, params={"personFields": "names"})
                    if g.status_code == 200:
                        e.etag = g.json().get("etag", "")
                        continue
                break
            if r.status_code == 404:  # lo borraron en Google: se vuelve a crear en la siguiente pasada
                s.delete(e)
                continue
            if r.status_code != 200:
                raise RuntimeError(f"No se pudo actualizar un contacto ({r.status_code}): {r.text[:200]}")
            e.etag, e.huella = r.json().get("etag", e.etag), _huella(deseados[cid])
            hecho["actualizados"] += 1
        fila.ultimo_error = ""
    except Exception as ex:  # noqa: BLE001
        fila.ultimo_error = str(ex)[:300]
        log.warning("Google Contactos: %s", ex)
    fila.ultima_pasada = ahora()
    s.commit()
    return {"activa": True, **hecho, "pendientes": quedan["crear"] + quedan["actualizar"], "error": fila.ultimo_error}


def ciclo_en_segundo_plano(n: Nucleo) -> None:
    try:
        with n.sesiones() as s:
            fila = s.get(AjustesContactos, 1)
            if fila is None or not fila.refresh_token:
                return
            sincronizar(s, n)
    except Exception:  # noqa: BLE001
        log.exception("Google Contactos: fallo en la pasada")


# --- API y conexión ----------------------------------------------------------------------------

@router.get("")
def estado(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    fila = s.get(AjustesContactos, 1)
    cid, secreto = _cliente(s, n)
    enlazados = len(list(s.scalars(select(ContactoGoogle.id).where(ContactoGoogle.recurso != ""))))
    return {"cliente_listo": bool(cid and secreto), "cifrado": n.cifrador is not None, "redirect_uri": _redirect(),
            "conectada": bool(fila and fila.refresh_token), "cuenta": fila.cuenta if fila else "",
            "ultimo_error": fila.ultimo_error if fila else "", "contactos": enlazados, "deberian": len(elegibles(s)),
            "ultima": fila.ultima_pasada.isoformat() if fila and fila.ultima_pasada else ""}


@router.post("/credenciales")
async def subir_cliente(archivo: UploadFile = File(...), _: Quien = Depends(solo_admin), s: Session = Depends(sesion),
                        n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Recibe el .json del cliente OAuth («Aplicación web») de Google Cloud y lo guarda cifrado."""
    if n.cifrador is None:
        raise HTTPException(409, "Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se guarda la clave")
    datos = (await archivo.read(100_001)).decode("utf-8", errors="ignore")
    d = _leer_cliente(datos) if len(datos) <= 100_000 else None
    if d is None:
        raise HTTPException(400, "Ese archivo no es el .json del cliente OAuth (debe traer client_id y client_secret)")
    fila = s.get(AjustesContactos, 1) or AjustesContactos(id=1)
    fila.cliente_oauth = n.cifrador.cifrar(json.dumps(d))
    s.add(fila)
    s.commit()
    return {"cliente_listo": True, "redirect_uri": _redirect()}


@router.post("/conectar")
def conectar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    cid, secreto = _cliente(s, n)
    if not (cid and secreto):
        raise HTTPException(409, "Falta el cliente OAuth de Google: sube su .json primero")
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor")
    fila = s.get(AjustesContactos, 1) or AjustesContactos(id=1)
    fila.estado_oauth, fila.estado_oauth_hasta = secrets.token_urlsafe(24), ahora() + timedelta(minutes=15)
    s.add(fila)
    s.commit()
    q = urlencode({"client_id": cid, "redirect_uri": _redirect(), "response_type": "code", "scope": AMBITOS, "access_type": "offline",
                   "prompt": "consent select_account", "state": fila.estado_oauth})
    return {"url": f"{AUTORIZAR}?{q}"}


def _pagina(texto: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Google Contactos</title>"
                        f"<body style='font:18px system-ui;max-width:30rem;margin:3rem auto;padding:0 1rem'><p>{texto}</p>"
                        f"<p><a href='/equipo/google-contactos.html'>Volver</a></p>", status)


def _caducado(hasta) -> bool:
    if hasta is None:
        return True
    return (hasta if hasta.tzinfo else hasta.replace(tzinfo=ahora().tzinfo)) < ahora()


@router.get("/callback")
def callback(code: str = Query(default=""), state: str = Query(default=""), error: str = Query(default=""),
             n: Nucleo = Depends(nucleo_actual)) -> HTMLResponse:
    # Sin sesión de usuaria: la abre Google al volver. Lo protege el «state» de un solo uso.
    global _acceso
    with n.sesiones() as s:
        fila = s.scalar(select(AjustesContactos).where(AjustesContactos.estado_oauth == state)) if state else None
        if error:
            return _pagina("Google no se ha conectado: has cancelado o rechazado el permiso.", 400)
        if fila is None or _caducado(fila.estado_oauth_hasta) or not code:
            return _pagina("El enlace de conexión ha caducado. Vuelve a OlivIA y pulsa «Conectar» otra vez.", 400)
        if n.cifrador is None:
            return _pagina("Falta la clave de cifrado en el servidor.", 503)
        cid, secreto = _cliente(s, n)
        r = _post(TOKEN_URL, data={"grant_type": "authorization_code", "code": code, "redirect_uri": _redirect(),
                                   "client_id": cid, "client_secret": secreto})
        d = r.json() if r.status_code == 200 else {}
        if not d.get("refresh_token"):
            return _pagina("Google no ha entregado el acceso permanente. Vuelve a intentarlo.", 400)
        if "auth/contacts" not in d.get("scope", ""):
            return _pagina("Google te conectó, pero sin el permiso de <b>contactos</b>: en la pantalla de permisos hay que dejar "
                           "marcadas <b>todas</b> las casillas. Vuelve a pulsar «Conectar con Google» y márcalas.", 400)
        cuenta = ""
        try:
            i = _request("GET", USERINFO, headers={"Authorization": f"Bearer {d['access_token']}"})
            cuenta = (i.json().get("email") or "") if i.status_code == 200 else ""
        except httpx.HTTPError:
            pass
        if fila.cuenta and cuenta and fila.cuenta != cuenta:  # otra cuenta de Google: los contactos y el grupo de la anterior ya no valen
            s.execute(delete(ContactoGoogle))
            fila.grupo = ""
        fila.refresh_token, fila.cuenta, fila.estado_oauth, fila.ultimo_error = n.cifrador.cifrar(d["refresh_token"]), cuenta[:160], "", ""
        fila.conectada_en = ahora()
        s.commit()
        _acceso = ("", 0.0)
        return _pagina("Google Contactos conectado. OlivIA empieza a copiar las clientas en lotes cada 15 minutos.")


@router.post("/sincronizar")
def sincronizar_ahora(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    return sincronizar(s, n)


@router.delete("", status_code=204)
def desconectar(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> None:
    """Olvida el acceso. Los contactos ya creados se quedan en Google; no se vuelven a tocar."""
    global _acceso
    fila = s.get(AjustesContactos, 1)
    if fila is not None:
        fila.refresh_token, fila.cuenta, fila.grupo = "", "", ""
        s.execute(delete(ContactoGoogle))
        s.commit()
    _acceso = ("", 0.0)
