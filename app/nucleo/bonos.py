"""Bonos vendidos, como la pestaña de bonos de la ficha de Koibox: qué bonos tiene cada clienta, cuántas
sesiones de cada servicio ha gastado, cuántas le quedan y cuándo caduca.

De dónde salen, mientras se siga cobrando en Koibox (OlivIA no vende ni gasta sesiones todavía):
- De la ficha de una clienta en Koibox (un GET por clienta, cuando alguien lo pide: no es descarga masiva).
- De la copia JSON de ventas de Koibox (koibox_maestro_ventas.json): cada línea de venta que toca un bono
  lleva el bono con sus sesiones. Se lee en streaming, en segundo plano.
"""

from __future__ import annotations

import gzip
import logging
import os
import shutil
import tempfile
import threading
from datetime import date, datetime, timedelta
from typing import IO

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, autorizado, quien, sesion, solo_admin
from .bonos_sesiones import deshacer
from .modelos import BonoSesion, BonoVendido, BonoVendidoServicio, Clienta, Profesional, Servicio, Sincronizacion, ahora
from .nucleo import Nucleo
from .sync import _fecha, _id, _txt

log = logging.getLogger("selfie.nucleo.bonos")
router = APIRouter(prefix="/api/v1", tags=["bonos"])
TANDA = 500


def _momento(valor) -> datetime | None:
    if not valor:
        return None
    try:
        m = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return m if m.tzinfo else m.replace(tzinfo=ahora().tzinfo)


def _comparable(m: datetime | None) -> datetime | None:
    # SQLite devuelve las fechas sin zona
    return m.replace(tzinfo=ahora().tzinfo) if m is not None and m.tzinfo is None else m


def guardar_bono(s: Session, datos: dict, clienta_id: int | None, momento: datetime | None = None,
                 servicios_koibox: dict[int, int] | None = None) -> BonoVendido | None:
    """Guarda un bono vendido de Koibox en cualquiera de sus dos formas:
    API (`servicios`: servicio_id, servicio_nombre, cantidad, consumidos) o copia JSON de ventas
    (`servicios`: servicio, sesiones_restantes, consumidos; con `nombre`). No pisa datos más nuevos."""
    kid = _id(datos.get("id"))
    if kid is None:
        return None
    fila = s.scalar(select(BonoVendido).where(BonoVendido.koibox_id == kid))
    if fila is not None and momento and fila.datos_de and _comparable(fila.datos_de) > momento:
        return fila
    if fila is None:
        fila = BonoVendido(koibox_id=kid)
        s.add(fila)
    if clienta_id is not None:
        fila.clienta_id = clienta_id
    fila.fecha = _fecha(str(datos.get("fecha") or "")[:10]) or fila.fecha
    if "fecha_caducidad" in datos:
        fila.caducidad = _fecha(datos.get("fecha_caducidad"))
    if "limite_sesiones" in datos:
        fila.limite_sesiones = datos.get("limite_sesiones")
    fila.consumido = bool(datos.get("is_consumido"))
    fila.venta_koibox_id = _id(datos.get("venta")) or fila.venta_koibox_id
    fila.datos_de = momento or ahora()

    lineas = []
    for item in datos.get("servicios") or []:
        skid = _id(item.get("servicio_id") or item.get("servicio"))
        servicio_id = None
        if skid is not None:
            if servicios_koibox is not None:
                servicio_id = servicios_koibox.get(skid)
            else:
                servicio_id = s.scalar(select(Servicio.id).where(Servicio.koibox_id == skid))
        consumidas = int(item.get("consumidos") or 0)
        if item.get("sesiones_restantes") is not None:
            restantes = int(item["sesiones_restantes"])
        elif item.get("cantidad") is not None:
            restantes = max(int(item["cantidad"]) - consumidas, 0)
        else:
            restantes = None
        lineas.append(BonoVendidoServicio(servicio_id=servicio_id, nombre=_txt(item.get("servicio_nombre"))[:200],
                                          consumidas=consumidas, restantes=restantes))
    if lineas or not fila.servicios:
        fila.servicios = lineas
    nombre = _txt(datos.get("nombre"))
    if nombre:
        fila.nombre = nombre[:200]
    elif not fila.nombre:
        fila.nombre = ("Bono " + ", ".join(x.nombre for x in lineas if x.nombre))[:200] or f"Bono {kid}"
    return fila


def _vigente(b: BonoVendido, hoy: date) -> bool:
    if b.consumido or (b.caducidad and b.caducidad < hoy):
        return False
    restantes = [x.restantes for x in b.servicios if x.restantes is not None]
    return not restantes or sum(restantes) > 0


def _bono(b: BonoVendido, nombres: dict[int, str], hoy: date) -> dict:
    return {"id": b.id, "koibox_id": b.koibox_id, "nombre": b.nombre, "clienta_id": b.clienta_id,
            "clienta": b.clienta.etiqueta if b.clienta else None,
            "fecha": b.fecha.isoformat() if b.fecha else None,
            "caducidad": b.caducidad.isoformat() if b.caducidad else None,
            "dias_para_caducar": (b.caducidad - hoy).days if b.caducidad else None,
            "consumido": b.consumido, "vigente": _vigente(b, hoy),
            "sesiones_restantes": sum(x.restantes or 0 for x in b.servicios),
            "servicios": [{"id": x.id, "servicio_id": x.servicio_id,
                           "servicio": nombres.get(x.servicio_id) or x.nombre or "Servicio",
                           "consumidas": x.consumidas, "restantes": x.restantes} for x in b.servicios],
            "datos_de": b.datos_de.isoformat() if b.datos_de else None}


def _nombres(s: Session, bonos: list[BonoVendido]) -> dict[int, str]:
    ids = {x.servicio_id for b in bonos for x in b.servicios if x.servicio_id}
    return dict(s.execute(select(Servicio.id, Servicio.nombre).where(Servicio.id.in_(ids))).all()) if ids else {}


def _consulta():
    return select(BonoVendido).options(selectinload(BonoVendido.servicios), selectinload(BonoVendido.clienta))


@router.get("/clientas/{clienta_id}/bonos")
def bonos_de_clienta(clienta_id: int, s: Session = Depends(sesion)) -> list[dict]:
    bonos = list(s.scalars(_consulta().where(BonoVendido.clienta_id == clienta_id)
                           .order_by(BonoVendido.fecha.desc().nulls_last(), BonoVendido.id.desc())))
    hoy = date.today()
    nombres = _nombres(s, bonos)
    return sorted((_bono(b, nombres, hoy) for b in bonos), key=lambda x: not x["vigente"])


@router.get("/bonos/{bono_id}/sesiones")
def sesiones_del_bono(bono_id: int, s: Session = Depends(sesion)) -> dict:
    """«Ver sesiones» de Koibox: cada sesión gastada y, por servicio, sesiones iniciales y restantes. Koibox no da
    el detalle de lo gastado antes de OlivIA: ese resto sale como «anteriores»."""
    b = s.scalar(_consulta().where(BonoVendido.id == bono_id))
    if b is None:
        raise HTTPException(404, "No existe ese bono")
    hechas = list(s.scalars(select(BonoSesion).where(BonoSesion.bono_id == b.id).order_by(BonoSesion.fecha.desc(), BonoSesion.id.desc())))
    de_olivia: dict[str, int] = {}
    for h in hechas:
        if not h.deshecha:
            de_olivia[h.servicio_nombre] = de_olivia.get(h.servicio_nombre, 0) + h.cantidad
    nombres = _nombres(s, [b])
    prof = dict(s.execute(select(Profesional.id, Profesional.nombre)).all()) if hechas else {}
    return {"id": b.id, "nombre": b.nombre, "clienta": b.clienta.etiqueta if b.clienta else None,
            "sesiones": [{"id": h.id, "fecha": h.fecha.isoformat(), "cantidad": h.cantidad, "servicio": h.servicio_nombre,
                          "profesional": prof.get(h.profesional_id), "por": h.por, "deshecha": h.deshecha} for h in hechas],
            "servicios": [{"servicio": nombres.get(x.servicio_id) or x.nombre or "Servicio",
                           "iniciales": (x.consumidas or 0) + x.restantes if x.restantes is not None else None,
                           "restantes": x.restantes, "consumidas": x.consumidas,
                           "anteriores": max((x.consumidas or 0) - de_olivia.get(x.nombre, 0), 0)} for x in b.servicios]}


@router.post("/bonos-olivia/sesiones/{sesion_id}/deshacer")
def deshacer_sesion(sesion_id: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    ses = s.get(BonoSesion, sesion_id)
    if ses is None:
        raise HTTPException(404, "No existe esa sesión")
    deshacer(s, ses)
    s.commit()
    return sesiones_del_bono(ses.bono_id, s)


@router.post("/clientas/{clienta_id}/bonos/koibox")
def leer_bonos_de_koibox(clienta_id: int, n: Nucleo = Depends(autorizado), _: Quien = Depends(quien),
                         s: Session = Depends(sesion)) -> list[dict]:
    """Lee de Koibox los bonos de UNA clienta (un GET) y los guarda. Solo lectura en Koibox."""
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    if c.koibox_id is None:
        raise HTTPException(409, "Este cliente no está enlazado con Koibox")
    if n.sync is None:
        raise HTTPException(503, "Falta KOIBOX_API_KEY")
    try:
        ruta = f"clientes/{c.koibox_id}/bonos-vendidos"
        primera = n.sync.lector.get(ruta, {"limit": 50})
        # Según el endpoint, Koibox da una lista o una página con `results`
        datos = primera if isinstance(primera, list) else (
            n.sync.lector.lista(ruta) if primera.get("next") else primera.get("results", []))
    except Exception as e:  # noqa: BLE001
        log.warning("No se pudieron leer los bonos de la clienta %s: %s", c.koibox_id, e)
        raise HTTPException(502, "Koibox no ha respondido; prueba en un rato") from e
    momento = ahora()
    for d in datos:
        guardar_bono(s, d, c.id, momento)
    s.commit()
    return bonos_de_clienta(clienta_id, s)


@router.get("/bonos")
def bonos(vigentes: bool = True, caducan_en_dias: int | None = Query(default=None, ge=0, le=3650),
          buscar: str = "", limite: int = Query(default=200, ge=1, le=1000), s: Session = Depends(sesion)) -> dict:
    """Bonos de todas las clientas: los vigentes (con sesiones y sin caducar), los que caducan pronto…"""
    hoy = date.today()
    q = _consulta().order_by(BonoVendido.caducidad.asc().nulls_last(), BonoVendido.id.desc())
    if vigentes:
        q = q.where(BonoVendido.consumido.is_(False),
                    or_(BonoVendido.caducidad.is_(None), BonoVendido.caducidad >= hoy))
    if caducan_en_dias is not None:
        q = q.where(BonoVendido.caducidad.is_not(None), BonoVendido.caducidad <= hoy + timedelta(days=caducan_en_dias))
    if buscar.strip():
        t = f"%{buscar.strip()}%"
        q = q.outerjoin(Clienta, BonoVendido.clienta_id == Clienta.id).where(
            or_(BonoVendido.nombre.ilike(t), Clienta.nombre.ilike(t), Clienta.apellido1.ilike(t),
                Clienta.movil.ilike(t)))
    filas = [b for b in s.scalars(q) if not vigentes or _vigente(b, hoy)]
    nombres = _nombres(s, filas[:limite])
    return {"total": len(filas), "sesiones_pendientes": sum(x.restantes or 0 for b in filas for x in b.servicios),
            "bonos": [_bono(b, nombres, hoy) for b in filas[:limite]]}


# --- Copia JSON de ventas de Koibox -----------------------------------------------

def _ventas(archivo: IO[bytes]):
    """Recorre {"id": {venta}, ...} o [{venta}, ...] sin cargarlo entero en memoria. Admite .gz."""
    import ijson
    cabeza = archivo.read(2)
    archivo.seek(0)
    if cabeza == b"\x1f\x8b":
        archivo = gzip.GzipFile(fileobj=archivo)  # type: ignore[assignment]
    inicio = b""
    while not inicio.strip():
        inicio = archivo.read(1)
        if not inicio:
            return
    archivo.seek(0)
    if inicio == b"[":
        yield from (v for v in ijson.items(archivo, "item", use_float=True) if isinstance(v, dict))
    elif inicio == b"{":
        yield from (v for _, v in ijson.kvitems(archivo, "", use_float=True) if isinstance(v, dict))
    else:
        raise ValueError("No es un JSON de ventas de Koibox")


def importar_bonos_json(sesiones, archivo: IO[bytes], avance=None) -> dict:
    """Guarda los bonos que aparecen en la copia JSON de ventas. Devuelve solo cifras."""
    leidas = guardados = sin_clienta = 0
    vistos: set[int] = set()
    with sesiones() as s:
        from .duplicados import mapa_koibox
        clientas = mapa_koibox(s)
        servicios = dict(s.execute(select(Servicio.koibox_id, Servicio.id).where(Servicio.koibox_id.is_not(None))).all())
        pendientes = 0
        for venta in _ventas(archivo):
            leidas += 1
            cliente = _id(venta.get("cliente"))
            clienta_id = clientas.get(cliente) if cliente is not None else None
            for linea in venta.get("lineas_venta") or []:
                bono = linea.get("bono_vendido")
                if not isinstance(bono, dict) or _id(bono.get("id")) is None:
                    continue
                if clienta_id is None:
                    sin_clienta += 1
                momento = _momento(linea.get("updated") or venta.get("updated"))
                bono = {**bono, "venta": bono.get("venta") or venta.get("id")}
                if guardar_bono(s, bono, clienta_id, momento, servicios) is not None:
                    vistos.add(int(bono["id"]))
                    guardados += 1
                    pendientes += 1
            if pendientes >= TANDA:
                s.commit()
                pendientes = 0
                if avance:
                    avance(leidas)
        s.commit()
    return {"ventas_leidas": leidas, "lineas_con_bono": guardados, "bonos": len(vistos),
            "lineas_sin_clienta": sin_clienta}


def _en_segundo_plano(n: Nucleo, ruta: str, quien_importa: str) -> None:
    with n.sesiones() as s:
        registro = Sincronizacion(tipo="json_bonos", resumen={"ventas_leidas": 0, "por": quien_importa})
        s.add(registro)
        s.commit()
        rid = registro.id

    def avance(leidas: int) -> None:
        with n.sesiones() as s2:
            r = s2.get(Sincronizacion, rid)
            r.resumen = {**(r.resumen or {}), "ventas_leidas": leidas}
            s2.commit()

    try:
        with open(ruta, "rb") as f:
            cifras = importar_bonos_json(n.sesiones, f, avance)
        ok, error = True, ""
    except Exception as e:  # noqa: BLE001
        log.exception("Falló la importación de bonos desde la copia JSON")
        cifras, ok, error = {}, False, f"{type(e).__name__}: {e}"[:1000]
    finally:
        try:
            os.unlink(ruta)
        except OSError:
            pass
    with n.sesiones() as s:
        r = s.get(Sincronizacion, rid)
        r.ok, r.error, r.fin = ok, error, ahora()
        r.elementos = cifras.get("bonos", 0)
        r.resumen = {**(r.resumen or {}), **cifras}
        s.commit()


@router.post("/importar/bonos-json", status_code=202)
async def importar_bonos(archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                         n: Nucleo = Depends(autorizado)) -> dict:
    """Sube koibox_maestro_ventas.json (o .json.gz). Se procesa en segundo plano; el progreso, en
    GET /importar/bonos-json. Conviene importar antes las clientas, para que cada bono quede en su ficha."""
    tmp = tempfile.NamedTemporaryFile(prefix="koibox-bonos-", suffix=".json", delete=False)
    try:
        with tmp:
            shutil.copyfileobj(archivo.file, tmp, length=1024 * 1024)
    finally:
        await archivo.close()
    threading.Thread(target=_en_segundo_plano, args=(n, tmp.name, q.nombre), daemon=True).start()
    return {"aceptado": True}


@router.get("/importar/bonos-json")
def estado_importar_bonos(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    filas = s.scalars(select(Sincronizacion).where(Sincronizacion.tipo == "json_bonos")
                      .order_by(Sincronizacion.id.desc()).limit(5))
    return [{"inicio": r.inicio.isoformat(), "fin": r.fin.isoformat() if r.fin else None, "ok": r.ok,
             "error": r.error or None, "resumen": r.resumen or {}} for r in filas]
