"""Dropbox ↔ Buzón. Varias cuentas, cada una con un rol:

- ENTRADA: carpeta donde ya llegan los documentos (escaneados, fotos…). OlivIA la vigila, mete cada archivo en el Buzón
  (lo lee, clasifica y registra) y lo MUEVE a «Procesados/AAAA-MM» dentro de esa misma carpeta. Nunca borra.
- SALIDA: carpeta donde OlivIA deja cada documento ya renombrado y archivado (AAAA/Tn/Gastos…), desde el servidor, con el
  PC apagado. Se puede elegir una carpeta que ya exista; nunca se sobrescribe nada (modo «add» con renombrado automático).
Cada carpeta de salida lleva un tipo de documento (david, 20-dic): «escaneadas» (facturas de producto y gastos),
«laboral» (nóminas y bajas: datos de salud, que en Dropbox quedan SIN cifrar; lo pidió david expresamente) u «otras».
Una misma cuenta puede tener las tres carpetas (se añaden sin volver a iniciar sesión).

Configuración (variables de Railway; las crea david al registrar su app en dropbox.com/developers):
  DROPBOX_APP_KEY, DROPBOX_APP_SECRET   claves de la app («Full Dropbox»; permisos files.content.read/write,
                                        files.metadata.read, account_info.read)
  DROPBOX_URL_PUBLICA                   opcional; por defecto la de Railway. «Redirect URI» de la app:
                                        <url>/api/v1/dropbox/callback
Cada cuenta se conecta una vez (OAuth con refresh token, guardado cifrado con NUCLEO_CLAVE_CIFRADO). La misma app sirve
para varias cuentas de Dropbox: basta con iniciar sesión con cada una al conectarla.
El planificador revisa entrada y salida cada 15 minutos; también se puede lanzar a mano desde el Buzón.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets
from datetime import timedelta
from time import monotonic
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, sesion, solo_admin
from .modelos import DocumentoBuzon, DropboxConexion, DropboxEnvio, ahora
from .nucleo import Nucleo

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/dropbox", tags=["dropbox"])

URL_PUBLICA = "https://selfie-asistente-whatsapp-production.up.railway.app"
API = "https://api.dropboxapi.com"
CONTENIDO = "https://content.dropboxapi.com"
AUTORIZAR = "https://www.dropbox.com/oauth2/authorize"
ROLES = ("entrada", "salida")
LOTE = 15  # documentos por pasada y cuenta
MAX_ENTRADA = 30 * 1024 * 1024
EXT = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
PROCESADOS = "Procesados"
_acceso: dict[int, tuple[str, float]] = {}


def _claves() -> tuple[str, str]:
    return os.environ.get("DROPBOX_APP_KEY", "").strip(), os.environ.get("DROPBOX_APP_SECRET", "").strip()


def _redirect() -> str:
    return (os.environ.get("DROPBOX_URL_PUBLICA", "").strip() or URL_PUBLICA).rstrip("/") + "/api/v1/dropbox/callback"


def _limpia_ruta(r: str) -> str:
    partes = [p.strip() for p in (r or "").replace("\\", "/").split("/") if p.strip() and p.strip() not in (".", "..")]
    return "/" + "/".join(partes) if partes else ""


def _post(url: str, **kw) -> httpx.Response:
    return httpx.post(url, timeout=60, **kw)


def _conexiones(s: Session, rol: str | None = None) -> list[DropboxConexion]:
    consulta = select(DropboxConexion).where(DropboxConexion.refresh_token != "").order_by(DropboxConexion.id)
    if rol:
        consulta = consulta.where(DropboxConexion.rol == rol, DropboxConexion.carpeta != "")
    return list(s.scalars(consulta))


def _token_acceso(n: Nucleo, c: DropboxConexion) -> str:
    guardado = _acceso.get(c.id)
    if guardado and monotonic() < guardado[1]:
        return guardado[0]
    clave, secreto = _claves()
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor")
    r = _post(f"{API}/oauth2/token", data={"grant_type": "refresh_token", "refresh_token": n.cifrador.descifrar(c.refresh_token),
                                           "client_id": clave, "client_secret": secreto})
    if r.status_code != 200:
        raise RuntimeError(f"Dropbox rechazó el acceso ({r.status_code}): hay que volver a conectar la cuenta")
    d = r.json()
    _acceso[c.id] = (d["access_token"], monotonic() + max(60, int(d.get("expires_in", 14400)) - 300))
    return d["access_token"]


def _arg(**kw) -> str:
    return json.dumps(kw, ensure_ascii=True)


def _subir_archivo(token: str, ruta: str, contenido: bytes) -> None:
    r = _post(f"{CONTENIDO}/2/files/upload", content=contenido, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream",
        "Dropbox-API-Arg": _arg(path=ruta, mode="add", autorename=True, mute=True)})
    if r.status_code != 200:
        raise RuntimeError(f"Dropbox no aceptó «{ruta}» ({r.status_code}): {r.text[:200]}")


# --- Salida: lo archivado en el Buzón → Dropbox -----------------------------------------------

CONTENIDOS = {"escaneadas": ("Productos", "Gastos"), "laboral": ("Laboral",), "otras": ("Otros",), "copias": ()}  # «copias»: solo copias de seguridad (copias.py), ningún documento


def _subible(d: DocumentoBuzon, c: DropboxConexion) -> bool:
    """Cada carpeta de salida recibe un tipo de documento: escaneadas (facturas de producto y gastos), laboral u otras."""
    from .buzon import CARPETAS
    return (bool(d.datos) and d.estado not in ("error", "duplicada") and bool(d.nombre_final) and bool(d.ruta)
            and CARPETAS.get(d.tipo) in CONTENIDOS.get(c.contenido, ()))


def pendientes(s: Session, c: DropboxConexion) -> list[DocumentoBuzon]:
    hechos = select(DropboxEnvio.documento_id).where(DropboxEnvio.conexion_id == c.id)
    docs = s.scalars(select(DocumentoBuzon).where(DocumentoBuzon.id.not_in(hechos), DocumentoBuzon.estado.not_in(("error", "duplicada")))
                     .order_by(DocumentoBuzon.id))
    return [d for d in docs if _subible(d, c)]


def _salida(s: Session, n: Nucleo, c: DropboxConexion, limite: int) -> int:
    from .buzon import _leer_bytes
    cid = c.id
    docs = pendientes(s, c)
    subidos = 0
    try:
        token = _token_acceso(n, c)
        for d in docs[:limite]:
            contenido = _leer_bytes(n, d)
            _subir_archivo(token, f"{c.carpeta}/{d.ruta}/{d.nombre_final}", contenido)
            if d.tipo == "factura_proveedor":  # como en el ZIP: las compras de producto también cuentan en Gastos
                _subir_archivo(token, f"{c.carpeta}/{d.ruta.rsplit('/', 1)[0]}/Gastos/{d.nombre_final}", contenido)
            s.add(DropboxEnvio(documento_id=d.id, conexion_id=cid))
            s.commit()
            subidos += 1
        c.ultimo_error = ""
    except Exception as e:  # noqa: BLE001 - se explica en pantalla y se reintenta en la próxima pasada
        log.exception("Dropbox salida: no se pudo subir")
        s.rollback()
        c = s.get(DropboxConexion, cid)
        if c is not None:
            c.ultimo_error = str(getattr(e, "detail", e))[:300]
    s.commit()
    return subidos


# --- Entrada: Dropbox → Buzón -------------------------------------------------------------------

def _entrada(s: Session, n: Nucleo, c: DropboxConexion, limite: int) -> int:
    from .buscador import cliente_claude
    from .buzon import procesar_archivo
    cid = c.id
    hechos = 0
    try:
        token = _token_acceso(n, c)
        cab = {"Authorization": f"Bearer {token}"}
        r = _post(f"{API}/2/files/list_folder", json={"path": c.carpeta, "limit": 200}, headers=cab)
        if r.status_code != 200:
            raise RuntimeError(f"No se pudo leer la carpeta de entrada «{c.carpeta}» ({r.status_code}): {r.text[:160]}")
        archivos = [e for e in r.json().get("entries", []) if e.get(".tag") == "file"
                    and os.path.splitext(e["name"].lower())[1] in EXT]
        for e in archivos[:limite]:
            if int(e.get("size") or 0) > MAX_ENTRADA:
                continue
            ext = os.path.splitext(e["name"].lower())[1]
            d = _post(f"{CONTENIDO}/2/files/download", headers={**cab, "Dropbox-API-Arg": _arg(path=e["id"])})
            if d.status_code != 200 or not d.content:
                raise RuntimeError(f"No se pudo descargar «{e['name']}» ({d.status_code})")
            procesar_archivo(s, n, cliente_claude(), Quien(None, "Dropbox", "admin", True), e["name"][:200],
                             EXT.get(ext) or mimetypes.guess_type(e["name"])[0] or "application/pdf", d.content)
            mes = ahora().strftime("%Y-%m")  # lo procesado se aparta, no se borra
            m = _post(f"{API}/2/files/move_v2", json={"from_path": e["id"], "to_path": f"{c.carpeta}/{PROCESADOS}/{mes}/{e['name']}",
                                                      "autorename": True}, headers=cab)
            if m.status_code != 200:
                raise RuntimeError(f"«{e['name']}» entró en el Buzón pero no se pudo mover a Procesados ({m.status_code}): {m.text[:160]}")
            hechos += 1
        c.ultimo_error = ""
    except Exception as e:  # noqa: BLE001
        log.exception("Dropbox entrada: fallo")
        s.rollback()
        c = s.get(DropboxConexion, cid)
        if c is not None:
            c.ultimo_error = str(getattr(e, "detail", e))[:300]
    s.commit()
    return hechos


def ciclo(s: Session, n: Nucleo, limite: int = LOTE) -> dict:
    """Entrada primero (así lo recién llegado sale en la misma pasada) y luego salida. Nunca lanza."""
    if not all(_claves()) or n.cifrador is None:
        return {"entrada": 0, "salida": 0}
    entrada = sum(_entrada(s, n, c, limite) for c in _conexiones(s, "entrada"))
    salida = sum(_salida(s, n, c, limite) for c in _conexiones(s, "salida"))
    return {"entrada": entrada, "salida": salida}


def ciclo_en_segundo_plano(n: Nucleo, solo_salida: bool = False) -> None:
    try:
        with n.sesiones() as s:
            if solo_salida:
                if all(_claves()) and n.cifrador is not None:
                    for c in _conexiones(s, "salida"):
                        _salida(s, n, c, LOTE)
            else:
                ciclo(s, n)
    except Exception:  # noqa: BLE001
        log.exception("Dropbox: fallo en la pasada")


def sincronizar_en_segundo_plano(n: Nucleo) -> None:
    """Tras subir un documento a mano: solo copia a las cuentas de salida."""
    ciclo_en_segundo_plano(n, solo_salida=True)


# --- API -------------------------------------------------------------------------------------

@router.get("")
def estado(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    clave, secreto = _claves()
    cuentas = [{"id": c.id, "rol": c.rol, "contenido": c.contenido, "cuenta": c.cuenta, "carpeta": c.carpeta, "ultimo_error": c.ultimo_error,
                "pendientes": len(pendientes(s, c)) if c.rol == "salida" and c.carpeta else 0}
               for c in _conexiones(s)]
    from .copias import activa, ultima_copia
    return {"configurada": bool(clave and secreto), "cifrado": n.cifrador is not None, "redirect_uri": _redirect(), "cuentas": cuentas,
            "copia": {"activa": activa(), "ultima": ultima_copia(n)}}


@router.post("/copia-ahora")
def copia_ahora(_: Quien = Depends(solo_admin), n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Hace la copia de seguridad cifrada ya (aunque COPIAS_DROPBOX no esté puesta) para probar que sube bien."""
    from .copias import hacer_copia
    return hacer_copia(n)


class Conectar(BaseModel):
    rol: str
    contenido: str = "escaneadas"  # solo salida


@router.post("/conectar")
def conectar(d: Conectar, _: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    if d.rol not in ROLES:
        raise HTTPException(400, "El rol es «entrada» o «salida»")
    if d.contenido not in CONTENIDOS:
        raise HTTPException(400, "El contenido es «escaneadas», «laboral», «otras» o «copias»")
    clave, secreto = _claves()
    if not (clave and secreto):
        raise HTTPException(409, "Faltan DROPBOX_APP_KEY y DROPBOX_APP_SECRET en Railway")
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se guarda el acceso a Dropbox")
    s.execute(delete(DropboxConexion).where(DropboxConexion.refresh_token == "", DropboxConexion.estado_oauth_hasta < ahora()))
    c = DropboxConexion(rol=d.rol, contenido=d.contenido, estado_oauth=secrets.token_urlsafe(24), estado_oauth_hasta=ahora() + timedelta(minutes=15))
    s.add(c)
    s.commit()
    q = urlencode({"client_id": clave, "response_type": "code", "token_access_type": "offline", "redirect_uri": _redirect(),
                   "state": c.estado_oauth, "force_reauthentication": "true",
                   "scope": "files.content.write files.content.read files.metadata.read account_info.read"})
    return {"url": f"{AUTORIZAR}?{q}"}


def _caducado(hasta) -> bool:
    if hasta is None:
        return True
    return (hasta if hasta.tzinfo else hasta.replace(tzinfo=ahora().tzinfo)) < ahora()


def _pagina(texto: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Dropbox</title>"
                        f"<body style='font:18px system-ui;max-width:30rem;margin:3rem auto;padding:0 1rem'><p>{texto}</p>"
                        f"<p><a href='/equipo/'>Volver a OlivIA</a></p>", status)


@router.get("/callback")
def callback(code: str = Query(default=""), state: str = Query(default=""), error: str = Query(default=""),
             n: Nucleo = Depends(nucleo_actual)) -> HTMLResponse:
    # Sin sesión de usuaria: la abre Dropbox al volver. Lo protege el «state» de un solo uso.
    with n.sesiones() as s:
        c = s.scalar(select(DropboxConexion).where(DropboxConexion.estado_oauth == state)) if state else None
        if error:
            return _pagina("Dropbox no se ha conectado: has cancelado o rechazado el permiso.", 400)
        if c is None or _caducado(c.estado_oauth_hasta):
            return _pagina("El enlace de conexión ha caducado. Vuelve a OlivIA y pulsa «Conectar» otra vez.", 400)
        if n.cifrador is None:
            return _pagina("Falta la clave de cifrado en el servidor.", 503)
        clave, secreto = _claves()
        r = _post(f"{API}/oauth2/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": _redirect(),
                                               "client_id": clave, "client_secret": secreto})
        if r.status_code != 200 or not r.json().get("refresh_token"):
            return _pagina("Dropbox no ha entregado el acceso. Vuelve a intentarlo.", 400)
        d = r.json()
        cuenta = ""
        try:
            i = _post(f"{API}/2/users/get_current_account", headers={"Authorization": f"Bearer {d['access_token']}"})
            cuenta = (i.json().get("email") or "") if i.status_code == 200 else ""
        except httpx.HTTPError:
            pass
        c.refresh_token, c.cuenta, c.estado_oauth, c.ultimo_error = n.cifrador.cifrar(d["refresh_token"]), cuenta[:160], "", ""
        c.conectada_en = ahora()
        s.commit()
        return _pagina(f"Dropbox ({c.rol}) conectado. Elige ahora la carpeta en OlivIA, dentro de Buzón.")


class OtraCarpeta(BaseModel):
    contenido: str


@router.post("/{conexion_id}/otra-salida", status_code=201)
def otra_salida(conexion_id: int, d: OtraCarpeta, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Otra carpeta de salida (otro tipo de documento) con la misma cuenta de Dropbox, sin volver a iniciar sesión."""
    base = s.get(DropboxConexion, conexion_id)
    if base is None or not base.refresh_token:
        raise HTTPException(404, "Esa cuenta no está conectada")
    if d.contenido not in CONTENIDOS:
        raise HTTPException(400, "El contenido es «escaneadas», «laboral», «otras» o «copias»")
    c = DropboxConexion(rol="salida", contenido=d.contenido, refresh_token=base.refresh_token, cuenta=base.cuenta,
                        conectada_en=ahora())
    s.add(c)
    s.commit()
    return {"id": c.id}


class Carpeta(BaseModel):
    carpeta: str


def _anidada(a: str, b: str) -> bool:
    a, b = a.lower().rstrip("/") + "/", b.lower().rstrip("/") + "/"
    return a.startswith(b) or b.startswith(a)


@router.put("/{conexion_id}/carpeta")
def elegir_carpeta(conexion_id: int, d: Carpeta, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    c = s.get(DropboxConexion, conexion_id)
    if c is None or not c.refresh_token:
        raise HTTPException(404, "Esa cuenta no está conectada")
    ruta = _limpia_ruta(d.carpeta)
    if not ruta:
        raise HTTPException(400, "Elige una carpeta (no la raíz de Dropbox)")
    # Si la salida cayera dentro de la entrada (o al revés) OlivIA se leería a sí misma: se impide.
    for o in _conexiones(s):
        if o.id != c.id and o.rol != c.rol and o.carpeta and (o.cuenta or "?") == (c.cuenta or "?") and _anidada(o.carpeta, ruta):
            raise HTTPException(400, f"Esa carpeta se solapa con la de {o.rol} de la misma cuenta ({o.carpeta}): OlivIA volvería a leer lo que guarda")
    c.carpeta = ruta
    s.commit()
    return {"carpeta": c.carpeta}


@router.get("/{conexion_id}/carpetas")
def carpetas(conexion_id: int, ruta: str = "", _: Quien = Depends(solo_admin), s: Session = Depends(sesion),
             n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Subcarpetas de una carpeta de esa cuenta de Dropbox, para elegir entre las que ya existen."""
    c = s.get(DropboxConexion, conexion_id)
    if c is None or not c.refresh_token:
        raise HTTPException(404, "Esa cuenta no está conectada")
    ruta = _limpia_ruta(ruta)
    try:
        r = _post(f"{API}/2/files/list_folder", json={"path": ruta, "limit": 500},
                  headers={"Authorization": f"Bearer {_token_acceso(n, c)}"})
    except (httpx.HTTPError, RuntimeError) as e:
        raise HTTPException(502, str(e)) from e
    if r.status_code != 200:
        raise HTTPException(502, f"Dropbox no pudo listar «{ruta or '/'}» ({r.status_code})")
    nombres = sorted((e["name"] for e in r.json().get("entries", []) if e.get(".tag") == "folder"), key=str.lower)
    return {"ruta": ruta, "carpetas": nombres}


@router.post("/sincronizar")
def sincronizar_ahora(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    return ciclo(s, n, limite=100)


@router.delete("/{conexion_id}", status_code=204)
def desconectar(conexion_id: int, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> None:
    """Olvida el acceso de esa cuenta. No toca nada de lo que ya esté en Dropbox."""
    c = s.get(DropboxConexion, conexion_id)
    if c is not None:
        s.execute(delete(DropboxEnvio).where(DropboxEnvio.conexion_id == c.id))
        s.delete(c)
        s.commit()
    _acceso.pop(conexion_id, None)
