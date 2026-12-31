"""Tarjeta regalo pedida desde la web (/tarjeta-regalo/) y su vídeo personalizado.

Flujo: la persona elige importe (25 a 200 €), los servicios del «vale por», para quién es y de parte de quién →
se guarda un pedido pendiente y se le da el enlace de pago de Redsys → al confirmar el banco el pago la tarjeta queda
activa con su código de 5 cifras (3 meses) y se genera sola su vídeo con voz. La tarjeta se queda en la cuenta de
quien la paga hasta que el centro la asigna a la clienta que la recibe. El vídeo NO se envía solo: queda guardado y se
manda cuando david lo autorice (regla: nada automático a clientas mientras el 954 70 99 34 sea de pruebas).
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from fastapi import Header
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import tarjeta_video
from .api import Quien, nucleo_actual, permiso, quien, sesion
from .modelos import Categoria, Clienta, MovimientoTarjetaRegalo, PagoRedsys, Servicio, TarjetaRegalo
from .nucleo import nucleo_global
from .redsys import Config, TIPOS  # noqa: F401

log = logging.getLogger("selfie.nucleo.tarjeta_regalo_web")
publico = APIRouter(prefix="/api/v1/publico/tarjeta-regalo", tags=["publico"])
router = APIRouter(prefix="/api/v1/marketing/tarjetas", tags=["marketing"])

IMPORTES = (25, 50, 75, 100, 150, 200)
MAX_SERVICIOS = 12
_golpes: dict[str, deque] = defaultdict(deque)


def _limitar(clave: str, maximo: int, ventana: int) -> None:
    cola, ahora = _golpes[clave], time.monotonic()
    while cola and ahora - cola[0] > ventana:
        cola.popleft()
    if len(cola) >= maximo:
        raise HTTPException(429, "Demasiadas peticiones; prueba más tarde o escríbenos por WhatsApp al 954 42 48 13")
    cola.append(ahora)


def _ip(request: Request) -> str:
    return (request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else ""))


def _en_tres_meses(d: date) -> date:
    m = d.month + 3
    anio, mes = d.year + (m - 1) // 12, (m - 1) % 12 + 1
    ultimo = [31, 29 if anio % 4 == 0 and (anio % 100 or anio % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mes - 1]
    return date(anio, mes, min(d.day, ultimo))


def _codigo_5(s: Session) -> str:
    while True:
        c = tarjeta_video.codigo_5()
        if s.scalar(select(TarjetaRegalo.id).where(TarjetaRegalo.codigo == c)) is None:
            return c


def _movil(t: str) -> str:
    d = re.sub(r"\D", "", t or "")
    if d.startswith("34") and len(d) == 11:
        d = d[2:]
    return d


# --- API pública ---------------------------------------------------------------------------

def sesion_publica(n=Depends(nucleo_actual)):
    with n.sesiones() as s:
        yield s


def _reservable() -> tuple:
    """Mismos servicios que /reservar/: activos, reservables online, con precio y duración (sin los internos)."""
    return (Servicio.activo.is_(True), Servicio.online.is_(True), Servicio.precio > 0, Servicio.duracion_min > 0)


@publico.get("/config")
def config(s: Session = Depends(sesion_publica)) -> dict:
    filas = s.execute(select(Servicio, Categoria.nombre).join(Categoria, Servicio.categoria_id == Categoria.id, isouter=True)
                      .where(*_reservable())
                      .order_by(Categoria.nombre, Servicio.nombre)).all()
    return {"importes": list(IMPORTES), "max_servicios": MAX_SERVICIOS,
            "servicios": [{"id": sv.id, "nombre": sv.nombre, "categoria": cat or "", "precio": float(sv.precio)} for sv, cat in filas]}


class Pedido(BaseModel):
    importe: int
    servicios_ids: list[int] = Field(default_factory=list, max_length=MAX_SERVICIOS)
    para: str = Field(min_length=2, max_length=120)
    de: str = Field(min_length=2, max_length=120)
    comprador: str = Field(default="", max_length=120)
    movil: str = Field(min_length=9, max_length=20)
    email: str = Field(default="", max_length=200)
    movil_para: str = Field(default="", max_length=20)
    campo_trampa: str = ""


@publico.post("/pedido", status_code=201)
def pedido(datos: Pedido, request: Request, s: Session = Depends(sesion_publica)) -> dict:
    if datos.campo_trampa:  # un robot rellenó el campo oculto
        return {"ok": True}
    _limitar("pedido:" + _ip(request), 6, 3600)
    return crear_pedido(s, datos.importe, datos.servicios_ids, datos.para, datos.de, datos.comprador, datos.movil,
                        datos.email, datos.movil_para, "Web")


def crear_pedido(s: Session, importe: int, servicios_ids: list[int], para: str, de: str, comprador: str, movil_pagador: str,
                 email: str, movil_para: str, origen: str) -> dict:
    """Crea la tarjeta pendiente de pago y su enlace de pago. La usan la web pública y la zona de la clienta."""
    if importe not in IMPORTES:
        raise HTTPException(422, "Importe no válido")
    movil = _movil(movil_pagador)
    if len(movil) != 9:
        raise HTTPException(422, "Escribe un móvil de 9 cifras")
    nombres: list[str] = []
    for sid in dict.fromkeys(servicios_ids):
        sv = s.get(Servicio, sid)
        if sv is None or not sv.activo or not sv.online or sv.precio <= 0 or sv.duracion_min <= 0:
            raise HTTPException(422, "Alguno de los servicios ya no está disponible")
        nombres.append(sv.nombre)
    t = TarjetaRegalo(codigo=_codigo_5(s), importe=Decimal(importe), saldo=Decimal(0),
                      servicio=", ".join(nombres)[:200], de=de.strip(), para=para.strip(),
                      movil_para=_movil(movil_para), servicios=json.dumps(nombres, ensure_ascii=False),
                      pagador_nombre=comprador.strip(), pagador_movil=movil, pagador_email=email.strip(),
                      estado_pago="pendiente", creada_por=origen)
    cfg = Config()
    enlace = None
    if cfg.lista and cfg.cobro_clientas:
        p = PagoRedsys(token=secrets.token_urlsafe(24), pedido=f"tmp{secrets.token_hex(4)}"[:12],
                       importe_cent=importe * 100, concepto=f"Tarjeta regalo {importe} €"[:120],
                       tipo="tarjeta_regalo", entorno=cfg.entorno, creado_por=origen)
        s.add(p)
        s.flush()
        p.pedido = f"{p.id:012d}"
        t.pago_token = p.token
        enlace = f"{cfg.url_publica}/pagar/{p.token}"
    s.add(t)
    s.commit()
    return {"ok": True, "pago_enlace": enlace,
            "aviso": "" if enlace else "Hemos recibido tu pedido. El pago online todavía no está activo: te escribiremos para cerrarlo."}


# --- Pago confirmado -----------------------------------------------------------------------

def al_pagar(s: Session, pago: PagoRedsys) -> int | None:
    """Llamado por la notificación del banco cuando un pago de tarjeta regalo se confirma. Activa la tarjeta y lanza
    su vídeo en segundo plano. Devuelve el id de la tarjeta o None si ese pago no era de una tarjeta pedida por web."""
    if pago.tipo != "tarjeta_regalo":
        return None
    t = s.scalar(select(TarjetaRegalo).where(TarjetaRegalo.pago_token == pago.token))
    if t is None or t.estado_pago == "pagada":
        return None
    t.estado_pago, t.saldo, t.caduca = "pagada", t.importe, _en_tres_meses(date.today())
    t.movimientos.append(MovimientoTarjetaRegalo(tipo="alta", importe=t.importe, por="Web (pago confirmado)"))
    s.commit()
    threading.Thread(target=generar_video, args=(t.id,), daemon=True).start()
    return t.id


def familia_dominante(s: Session, nombres: list[str]) -> str:
    """La categoría (peluquería, depilación…) con más servicios entre los elegidos."""
    if not nombres:
        return ""
    cuenta: dict[str, int] = defaultdict(int)
    for nombre in nombres:
        cat = s.scalar(select(Categoria.nombre).join(Servicio, Servicio.categoria_id == Categoria.id)
                       .where(Servicio.nombre == nombre).limit(1))
        if cat:
            cuenta[cat] += 1
    return max(cuenta, key=cuenta.get) if cuenta else ""


def generar_video(tarjeta_id: int) -> bool:
    n = nucleo_global()
    if n is None:
        return False
    try:
        with n.sesiones() as s:
            t = s.get(TarjetaRegalo, tarjeta_id)
            if t is None:
                return False
            servicios = json.loads(t.servicios) if t.servicios else ([t.servicio] if t.servicio else [])
            hoy = date.today()
            t.video = tarjeta_video.generar(t.para, t.de, servicios or [f"{t.importe:.0f} € en Selfie Beauty"], t.codigo,
                                            tarjeta_video.fecha_es(hoy), tarjeta_video.fecha_es(t.caduca or _en_tres_meses(hoy)),
                                            familia_dominante(s, servicios))
            s.commit()
        return True
    except Exception:  # noqa: BLE001
        log.exception("No se pudo generar el vídeo de la tarjeta %s", tarjeta_id)
        return False


# --- Equipo --------------------------------------------------------------------------------

@router.get("/{tid}/video", dependencies=[Depends(permiso("marketing"))])
def ver_video(tid: int, s: Session = Depends(sesion)) -> Response:
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    if not t.video:
        raise HTTPException(404, "Esa tarjeta aún no tiene vídeo")
    return Response(t.video, media_type="video/mp4", headers={"Content-Disposition": f'inline; filename="tarjeta-{t.codigo}.mp4"'})


@router.post("/{tid}/video/generar", dependencies=[Depends(permiso("marketing"))])
def regenerar_video(tid: int, s: Session = Depends(sesion)) -> dict:
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    if t.estado_pago == "pendiente":
        raise HTTPException(409, "La tarjeta aún no está pagada")
    threading.Thread(target=generar_video, args=(tid,), daemon=True).start()
    return {"ok": True, "mensaje": "Generando el vídeo; tarda un minuto"}


class Asignar(BaseModel):
    clienta_id: int


@router.post("/{tid}/asignar", dependencies=[Depends(permiso("marketing"))])
def asignar(tid: int, datos: Asignar, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    if s.get(Clienta, datos.clienta_id) is None:
        raise HTTPException(404, "No existe esa clienta")
    t.asignada_clienta_id = datos.clienta_id
    t.movimientos.append(MovimientoTarjetaRegalo(tipo="asignacion", nota=f"Asignada a la clienta {datos.clienta_id}", por=q.nombre))
    s.commit()
    return {"ok": True, "asignada_clienta_id": t.asignada_clienta_id}


# --- Vídeo de muestra para la web ----------------------------------------------------------

def _fila_muestra(s: Session) -> TarjetaRegalo | None:
    return s.scalar(select(TarjetaRegalo).where(TarjetaRegalo.codigo == "MUESTRA"))


def _hacer_muestra() -> None:
    n = nucleo_global()
    if n is None:
        return
    try:
        hoy = date.today()
        mp4 = tarjeta_video.generar("María González", "tus padres Manuel y Carmen", ["Radiofrecuencia", "Leaxer"], "48213",
                                    tarjeta_video.fecha_es(hoy), tarjeta_video.fecha_es(_en_tres_meses(hoy)))
        with n.sesiones() as s:
            t = _fila_muestra(s)
            if t is None:
                t = TarjetaRegalo(codigo="MUESTRA", importe=Decimal(0), saldo=Decimal(0), anulada=True, estado_pago="muestra",
                                  para="María González", de="tus padres Manuel y Carmen", creada_por="Web (muestra)")
                s.add(t)
            t.video = mp4
            s.commit()
    except Exception:  # noqa: BLE001
        log.exception("No se pudo hacer el vídeo de muestra")


@router.post("/muestra", dependencies=[Depends(permiso("marketing_gestion"))])
def generar_muestra() -> dict:
    """Rehace el vídeo de muestra de la web (María González) con la voz del servidor. Tarda un par de minutos."""
    threading.Thread(target=_hacer_muestra, daemon=True).start()
    return {"ok": True}


@publico.get("/muestra.mp4")
def muestra(range: str | None = Header(default=None), s: Session = Depends(sesion_publica)) -> Response:
    t = _fila_muestra(s)
    if t is None or not t.video:
        raise HTTPException(404, "Aún no hay vídeo de muestra")
    datos, total = t.video, len(t.video)
    cab = {"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"}
    m = re.match(r"bytes=(\d*)-(\d*)$", range or "")
    if m and (m.group(1) or m.group(2)):
        ini = int(m.group(1)) if m.group(1) else max(total - int(m.group(2)), 0)
        fin = min(int(m.group(2)), total - 1) if (m.group(1) and m.group(2)) else total - 1
        if ini > fin or ini >= total:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
        return Response(datos[ini:fin + 1], status_code=206, media_type="video/mp4",
                        headers={**cab, "Content-Range": f"bytes {ini}-{fin}/{total}"})
    return Response(datos, media_type="video/mp4", headers=cab)
