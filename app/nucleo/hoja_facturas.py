"""Hoja de Google para la gestoría (david, 2026-12-20): una sola tabla con Nº factura, Fecha, Proveedor, CIF, Base, IVA y Total.

OlivIA la mantiene sola: cada vuelta del planificador (15 min) y desde el botón de Configuración compara las facturas
confirmadas con lo último que escribió y, si algo cambió, reescribe A2:G de la pestaña. Así entran las facturas nuevas, las
ya confirmadas antes de existir la hoja, y desaparecen las que se deshacen o se borran. Las duplicadas (mismo proveedor y
mismo número) salen una sola vez. La hoja es solo de salida: lo que se escriba a mano en A2:G se pisa.

Configuración (variables de Railway):
  GOOGLE_SHEETS_CREDENCIALES   JSON de la clave de una cuenta de servicio de Google Cloud (API de Google Sheets activada)
  GOOGLE_SHEETS_FACTURAS_ID    opcional; id de la hoja (por defecto la creada para la gestoría)
  GOOGLE_SHEETS_FACTURAS_PESTANA  opcional; nombre de la pestaña (por defecto «Facturas»)
La hoja se comparte con el correo de la cuenta de servicio como editora. No usa librerías de Google: firma el JWT con
`cryptography` y llama a la API REST con httpx.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import time
from datetime import date
from decimal import Decimal

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, sesion, solo_admin
from .modelos import AjustesHoja, FacturaProveedor, Proveedor, ahora
from .nucleo import Nucleo
from . import proveedores as prov

log = logging.getLogger("selfie.nucleo.hoja_facturas")
router = APIRouter(prefix="/api/v1/hoja-facturas", tags=["gestoria"])

ID_POR_DEFECTO = "1tOwOvLbhw1Ia2WXN9sxljZfd_DliPlezTrk3r7Y89v0"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://sheets.googleapis.com/v4/spreadsheets"
AMBITO = "https://www.googleapis.com/auth/spreadsheets"
CABECERA = ["Nº factura", "Fecha", "Proveedor", "CIF", "Base imponible", "IVA", "Total"]
FILAS_MAX = 5000  # tamaño de lo que se limpia antes de reescribir
_acceso: tuple[str, float] = ("", 0.0)
_ultimo: dict = {"huella": "", "error": "", "filas": 0, "cuando": ""}


def _leer_json(crudo: str) -> dict | None:
    crudo = (crudo or "").strip()
    if not crudo:
        return None
    i, j = crudo.find("{"), crudo.rfind("}")  # tolera BOM, comillas de envoltorio o texto antes y después
    try:
        if i < 0 or j <= i:
            raise ValueError(f"no hay llaves; {len(crudo)} caracteres, empieza por el código {ord(crudo[0])}")
        d = json.loads(crudo[i:j + 1], strict=False)  # Railway puede dejar saltos de línea reales dentro de la clave privada
    except ValueError as e:
        _ultimo["error"] = f"La clave de Google no es un JSON válido ({e})"[:300]
        return None
    if not (isinstance(d, dict) and d.get("client_email") and d.get("private_key")):
        _ultimo["error"] = "La clave de Google no trae client_email y private_key"
        return None
    return d


def _credenciales(s: Session | None = None, n: Nucleo | None = None) -> dict | None:
    """Primero la variable de Railway; si no es válida o no está, la clave subida desde la app (cifrada en la base de datos)."""
    d = _leer_json(os.environ.get("GOOGLE_SHEETS_CREDENCIALES", ""))
    if d is None and s is not None and n is not None and n.cifrador is not None:
        fila = s.get(AjustesHoja, 1)
        if fila is not None and fila.credenciales:
            try:
                d = _leer_json(n.cifrador.descifrar(fila.credenciales))
            except Exception:  # noqa: BLE001
                _ultimo["error"] = "No se pudo descifrar la clave de Google guardada"
    return d


def _hoja() -> tuple[str, str]:
    return (os.environ.get("GOOGLE_SHEETS_FACTURAS_ID", "").strip() or ID_POR_DEFECTO,
            os.environ.get("GOOGLE_SHEETS_FACTURAS_PESTANA", "").strip() or "Facturas")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _post(url: str, **kw) -> httpx.Response:
    return httpx.post(url, timeout=60, **kw)


def _request(metodo: str, url: str, **kw) -> httpx.Response:
    return httpx.request(metodo, url, timeout=60, **kw)


def _token(cred: dict) -> str:
    global _acceso
    if _acceso[0] and time.monotonic() < _acceso[1]:
        return _acceso[0]
    ahora = int(time.time())
    cab = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    cuerpo = _b64(json.dumps({"iss": cred["client_email"], "scope": AMBITO, "aud": TOKEN_URL,
                              "iat": ahora, "exp": ahora + 3600}).encode())
    clave = serialization.load_pem_private_key(cred["private_key"].encode(), password=None)
    firma = clave.sign(f"{cab}.{cuerpo}".encode(), padding.PKCS1v15(), hashes.SHA256())
    r = _post(TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                               "assertion": f"{cab}.{cuerpo}.{_b64(firma)}"})
    if r.status_code != 200:
        raise RuntimeError(f"Google no dio acceso ({r.status_code}): {r.text[:200]}")
    d = r.json()
    _acceso = (d["access_token"], time.monotonic() + int(d.get("expires_in", 3600)) - 120)
    return _acceso[0]


def _serie(d: date) -> int:
    return (d - date(1899, 12, 30)).days


def _num(v: Decimal | None) -> float | str:
    return float(v) if v is not None else ""


def filas(s: Session) -> list[list]:
    """Facturas confirmadas, sin duplicadas (mismo proveedor y número: queda la primera), por fecha."""
    cif_prov = {p.clave: p.cif for p in s.scalars(select(Proveedor)) if p.cif}
    vistas: set[tuple[str, str]] = set()
    fs = list(s.scalars(select(FacturaProveedor).where(FacturaProveedor.estado == "confirmada").order_by(FacturaProveedor.id)))
    utiles = []
    for f in fs:
        numero = f.numero.strip()
        if numero and f.proveedor.strip():
            k = (prov.clave(f.proveedor), numero.lower())
            if k in vistas:
                continue
            vistas.add(k)
        utiles.append(f)
    utiles.sort(key=lambda f: (f.fecha or date.max, f.id))
    return [["'" + f.numero.strip() if f.numero.strip() else "", _serie(f.fecha) if f.fecha else "", f.proveedor.strip(),
             (f.cif or cif_prov.get(prov.clave(f.proveedor), "")).strip(), _num(f.base), _num(f.iva_importe), _num(f.total)]
            for f in utiles]


def sincronizar(s: Session, forzar: bool = False, n: Nucleo | None = None) -> dict:
    """Reescribe la hoja si las facturas cambiaron desde la última vez. Devuelve el estado."""
    cred = _credenciales(s, n)
    if cred is None:
        return {"activa": False, "motivo": _ultimo["error"] or "Falta la clave de Google: súbela en /equipo/hoja-facturas.html"}
    datos = filas(s)
    huella = hashlib.sha256(json.dumps(datos, default=str).encode()).hexdigest()
    if not forzar and huella == _ultimo["huella"]:
        return {"activa": True, "filas": len(datos), "cambios": False, "error": ""}
    sid, pestana = _hoja()
    try:
        h = {"Authorization": f"Bearer {_token(cred)}"}
        rango = f"'{pestana}'!A2:G{FILAS_MAX}"
        base = f"{API}/{sid}/values"
        r = _post(f"{base}/{rango}:clear", headers=h, json={})
        if r.status_code != 200:
            raise RuntimeError(f"No se pudo limpiar la hoja ({r.status_code}): {r.text[:200]}")
        if datos:
            r = _request("PUT", f"{base}/'{pestana}'!A2:G{len(datos) + 1}", headers=h,
                         params={"valueInputOption": "USER_ENTERED"}, json={"values": datos})
            if r.status_code != 200:
                raise RuntimeError(f"No se pudo escribir en la hoja ({r.status_code}): {r.text[:200]}")
    except Exception as e:  # noqa: BLE001
        _ultimo["error"] = str(e)[:300]
        log.warning("Hoja de facturas: %s", e)
        return {"activa": True, "filas": len(datos), "cambios": False, "error": _ultimo["error"]}
    _ultimo.update(huella=huella, error="", filas=len(datos), cuando=time.strftime("%Y-%m-%d %H:%M"))
    return {"activa": True, "filas": len(datos), "cambios": True, "error": ""}


def ciclo_en_segundo_plano(n: Nucleo) -> None:
    try:
        with n.sesiones() as s:
            if _credenciales(s, n) is None:
                return
            sincronizar(s, n=n)
    except Exception:  # noqa: BLE001
        log.exception("Hoja de facturas: fallo en la pasada")


@router.get("")
def estado(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    cred = _credenciales(s, n)
    sid, pestana = _hoja()
    return {"activa": cred is not None, "correo_cuenta": cred["client_email"] if cred else "", "hoja_id": sid, "pestana": pestana,
            "enlace": f"https://docs.google.com/spreadsheets/d/{sid}/edit", "ultimo_error": _ultimo["error"],
            "filas": _ultimo["filas"], "ultima": _ultimo["cuando"], "cifrado": n.cifrador is not None}


@router.post("/sincronizar")
def sincronizar_ahora(_: Quien = Depends(solo_admin), s: Session = Depends(sesion), n: Nucleo = Depends(nucleo_actual)) -> dict:
    return sincronizar(s, forzar=True, n=n)


@router.post("/credenciales")
async def subir_credenciales(archivo: UploadFile = File(...), _: Quien = Depends(solo_admin), s: Session = Depends(sesion),
                             n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Recibe el .json de la cuenta de servicio, lo guarda cifrado y vuelca la hoja al momento."""
    if n.cifrador is None:
        raise HTTPException(409, "Falta NUCLEO_CLAVE_CIFRADO en el servidor: sin ella no se guarda la clave")
    datos = (await archivo.read(200_001)).decode("utf-8", errors="ignore")
    if len(datos) > 200_000:
        raise HTTPException(413, "El archivo es demasiado grande")
    d = _leer_json(datos)
    if d is None:
        raise HTTPException(400, _ultimo["error"] or "Ese archivo no es la clave JSON de Google")
    fila = s.get(AjustesHoja, 1) or AjustesHoja(id=1)
    fila.credenciales, fila.subida_en = n.cifrador.cifrar(json.dumps(d)), ahora()
    s.add(fila)
    s.commit()
    global _acceso
    _acceso = ("", 0.0)
    return {"correo_cuenta": d["client_email"], **sincronizar(s, forzar=True, n=n)}
