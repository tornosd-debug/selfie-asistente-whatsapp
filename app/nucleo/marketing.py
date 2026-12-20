"""Pestaña Marketing: embudo (del chat a la cita y de cliente nuevo a fiel), reseñas de Google pedidas por
WhatsApp, tarjetas regalo con código y saldo, y el estado de lo que aún necesita cuentas (Instagram, web...).

Nada de aquí escribe a nadie por su cuenta: los mensajes salen con el botón verde de WhatsApp (wa.me), que
la persona del equipo envía a mano desde su móvil. Gratis y sin plantillas de Meta.
"""

from __future__ import annotations

import secrets
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .api import Quien, quien, sesion, solo_admin, permiso
from .baja_publicidad import PIE_BAJA
from .modelos import (AjustesMarketing, Cita, Clienta, Conversacion, EstadoCita, LineaVenta, Mensaje,
                      MovimientoTarjetaRegalo, ResenaPedida, TarjetaRegalo, Venta)

router = APIRouter(prefix="/api/v1/marketing", tags=["marketing"])
ZONA = ZoneInfo("Europe/Madrid")
CERO = Decimal("0")

TEXTO_RESENA = ("¡Hola, {nombre}! 👋 Gracias por venir a Selfie Beauty. Si te ha gustado, ¿nos dejas una reseña "
                "en Google? Nos ayuda muchísimo ⭐ {enlace} " + PIE_BAJA)
TEXTO_CUMPLE = "¡Feliz cumpleaños, {nombre}! 🎂 Todo el equipo de Selfie Beauty te desea un día precioso. " + PIE_BAJA
# Sin volver a pedir reseña a la misma persona en este tiempo
DIAS_SIN_REPETIR_RESENA = 180
# Una cita cuenta para el embudo del chat si es en los 60 días siguientes al primer mensaje
DIAS_CHAT_A_CITA = 60
LETRAS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sin 0/O ni 1/I, que se confunden al dictarlo


def _con_baja(texto: str) -> str:
    """Todo mensaje comercial lleva la forma de darse de baja (LSSI art. 21), también los textos que escriba el equipo."""
    texto = (texto or "").strip()
    return texto if not texto or "BAJA" in texto.upper() else f"{texto} {PIE_BAJA}"


def _ajustes(s: Session) -> AjustesMarketing:
    a = s.get(AjustesMarketing, 1)
    if a is None:
        a = AjustesMarketing(id=1)
        s.add(a)
        s.flush()
    return a


def _ajustes_dict(a: AjustesMarketing) -> dict:
    return {"enlace_resenas": a.enlace_resenas, "texto_resena": _con_baja(a.texto_resena) or TEXTO_RESENA,
            "texto_cumple": _con_baja(a.texto_cumple) or TEXTO_CUMPLE}


def _realizada(nombre: str | None) -> bool:
    return "realizad" in (nombre or "").lower()


def _anulada(nombre: str | None) -> bool:
    n = (nombre or "").lower()
    return any(p in n for p in ("anulad", "perdid", "eliminad"))


def _local(m: datetime) -> datetime:
    return (m if m.tzinfo else m.replace(tzinfo=ZoneInfo("UTC"))).astimezone(ZONA)


def _pct(parte: int, total: int) -> int | None:
    return round(100 * parte / total) if total else None


def _paso(nombre: str, n: int, anterior: int | None) -> dict:
    return {"paso": nombre, "n": n, "pct": _pct(n, anterior) if anterior is not None else None}


# --- Ajustes --------------------------------------------------------------------------

@router.get("/ajustes", dependencies=[Depends(permiso("marketing_gestion"))])
def leer_ajustes(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    a = _ajustes(s)
    s.commit()
    return _ajustes_dict(a)


class AjustesDatos(BaseModel):
    enlace_resenas: str = Field(default="", max_length=500)
    texto_resena: str = Field(default="", max_length=1000)
    texto_cumple: str = Field(default="", max_length=1000)


@router.put("/ajustes")
def guardar_ajustes(datos: AjustesDatos, s: Session = Depends(sesion), _: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    enlace = datos.enlace_resenas.strip()
    if enlace and not enlace.startswith("https://"):
        raise HTTPException(400, "El enlace de reseñas tiene que empezar por https://")
    a = _ajustes(s)
    a.enlace_resenas = enlace
    nueva_resena, nuevo_cumple = _con_baja(datos.texto_resena.strip()), _con_baja(datos.texto_cumple.strip())
    a.texto_resena = "" if nueva_resena == TEXTO_RESENA else nueva_resena
    a.texto_cumple = "" if nuevo_cumple == TEXTO_CUMPLE else nuevo_cumple
    s.commit()
    return _ajustes_dict(a)


# --- Resumen de la pestaña -----------------------------------------------------------

@router.get("/resumen", dependencies=[Depends(permiso("marketing"))])
def resumen(s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    """Estado de cada sección, para las tarjetas de arriba."""
    hace_30 = datetime.now(ZONA) - timedelta(days=30)
    por_canal = dict(s.execute(select(Conversacion.canal, func.count(Conversacion.id))
                               .group_by(Conversacion.canal)).all())
    resenas_30 = s.scalar(select(func.count(ResenaPedida.id)).where(ResenaPedida.pedida_en >= hace_30)) or 0
    tarjetas = s.scalars(select(TarjetaRegalo).where(TarjetaRegalo.anulada.is_(False))).all()
    hoy = date.today()
    vivas = [t for t in tarjetas if t.saldo > 0 and (t.caduca is None or t.caduca >= hoy)]
    a = _ajustes(s)
    s.commit()
    return {"conversaciones": por_canal, "resenas_pedidas_30_dias": resenas_30,
            "enlace_resenas": bool(a.enlace_resenas),
            "tarjetas_vivas": len(vivas), "saldo_tarjetas": float(sum((t.saldo for t in vivas), CERO)),
            "instagram_conectado": por_canal.get("instagram", 0) > 0}


# --- Embudo ---------------------------------------------------------------------------

@router.get("/embudo")
def embudo(desde: date | None = None, hasta: date | None = None, s: Session = Depends(sesion),
           _: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    hasta = hasta or date.today()
    desde = desde or hasta - timedelta(days=90)
    if hasta < desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    ini = datetime.combine(desde, time.min, ZONA)
    fin = datetime.combine(hasta + timedelta(days=1), time.min, ZONA)

    # Citas de verdad (sin las partes de un combinado ni las borradas), por clienta
    citas_por_clienta: dict[int, list[tuple[date, str]]] = defaultdict(list)
    for cid, fecha, estado in s.execute(
            select(Cita.clienta_id, Cita.fecha, EstadoCita.nombre).outerjoin(EstadoCita, Cita.estado_id == EstadoCita.id)
            .where(Cita.clienta_id.is_not(None), Cita.padre_koibox_id.is_(None), Cita.borrada_en_koibox.is_(False))):
        citas_por_clienta[cid].append((fecha, estado or ""))

    # 1) Del chat a la cita: conversaciones que empezaron en el periodo
    primeros = s.execute(select(Mensaje.conversacion_id, func.min(Mensaje.creado))
                         .group_by(Mensaje.conversacion_id)).all()
    empezaron = {cid: _local(m).date() for cid, m in primeros if m is not None and ini <= _local(m) < fin}
    convs = s.scalars(select(Conversacion).where(Conversacion.id.in_(empezaron))).all() if empezaron else []
    canales: dict[str, dict[str, int]] = {}
    for c in convs:
        d = canales.setdefault(c.canal, {"empezaron": 0, "con_ficha": 0, "con_cita": 0, "vinieron": 0})
        d["empezaron"] += 1
        if c.clienta_id is None:
            continue
        d["con_ficha"] += 1
        primer = empezaron[c.id]
        despues = [(f, e) for f, e in citas_por_clienta.get(c.clienta_id, [])
                   if primer <= f <= primer + timedelta(days=DIAS_CHAT_A_CITA) and not _anulada(e)]
        if despues:
            d["con_cita"] += 1
        if any(_realizada(e) for _, e in despues):
            d["vinieron"] += 1
    tot = {k: sum(c[k] for c in canales.values()) for k in ("empezaron", "con_ficha", "con_cita", "vinieron")}
    chat = [_paso("Escribieron por primera vez", tot["empezaron"], None),
            _paso("Unidos a una ficha", tot["con_ficha"], tot["empezaron"]),
            _paso("Cogieron cita", tot["con_cita"], tot["con_ficha"]),
            _paso("Vinieron", tot["vinieron"], tot["con_cita"])]

    # 2) De cliente nuevo a fiel: altas del periodo y cuántas veces han venido desde entonces
    nuevos = [c for c in s.scalars(select(Clienta).where(Clienta.fecha_alta != ""))
              if c.alta is not None and desde <= c.alta <= hasta]
    vinieron = [sum(1 for _, e in citas_por_clienta.get(c.id, []) if _realizada(e)) for c in nuevos]
    n1 = sum(1 for v in vinieron if v >= 1)
    n2 = sum(1 for v in vinieron if v >= 2)
    n4 = sum(1 for v in vinieron if v >= 4)
    fidelidad = [_paso("Clientes nuevos (alta)", len(nuevos), None), _paso("Vinieron una vez", n1, len(nuevos)),
                 _paso("Repitieron", n2, n1), _paso("Cuatro visitas o más", n4, n2)]
    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "chat": chat, "chat_por_canal": canales,
            "fidelidad": fidelidad, "dias_chat_a_cita": DIAS_CHAT_A_CITA}


# --- Reseñas de Google ------------------------------------------------------------------

@router.get("/resenas", dependencies=[Depends(permiso("marketing"))])
def resenas(dias: int = Query(default=3, ge=0, le=30), s: Session = Depends(sesion),
            _: Quien = Depends(quien)) -> dict:
    """Clientes que vinieron estos días (cita realizada), con móvil, a quienes pedir una reseña."""
    hoy = date.today()
    filas = s.execute(
        select(Cita, EstadoCita.nombre).join(EstadoCita, Cita.estado_id == EstadoCita.id)
        .where(Cita.fecha >= hoy - timedelta(days=dias), Cita.fecha <= hoy, Cita.clienta_id.is_not(None),
               Cita.padre_koibox_id.is_(None), Cita.borrada_en_koibox.is_(False))
        .options(selectinload(Cita.clienta), selectinload(Cita.servicios), selectinload(Cita.profesional))
        .order_by(Cita.fecha.desc(), Cita.hora_inicio.desc())).all()
    pedidas = {cid: cuando for cid, cuando in s.execute(
        select(ResenaPedida.clienta_id, func.max(ResenaPedida.pedida_en))
        .where(ResenaPedida.pedida_en >= datetime.now(ZONA) - timedelta(days=DIAS_SIN_REPETIR_RESENA))
        .group_by(ResenaPedida.clienta_id)).all()}
    vistos: set[int] = set()
    lista = []
    for cita, estado in filas:
        c = cita.clienta
        if not _realizada(estado) or c is None or not c.movil or c.id in vistos:
            continue
        vistos.add(c.id)
        lista.append({"cita_id": cita.id, "clienta_id": c.id, "nombre": c.etiqueta,
                      "nombre_pila": (c.nombre or "").split(" ")[0].title(), "movil": c.movil,
                      "fecha": cita.fecha.isoformat(), "servicios": [x.nombre for x in cita.servicios] or [cita.titulo],
                      "profesional": cita.profesional.nombre if cita.profesional else "",
                      "pedida_en": _local(pedidas[c.id]).isoformat() if c.id in pedidas else None})
    lista.sort(key=lambda x: x["pedida_en"] is not None)
    a = _ajustes(s)
    s.commit()
    return {"enlace_resenas": a.enlace_resenas, "texto": _con_baja(a.texto_resena) or TEXTO_RESENA, "clientes": lista,
            "dias_sin_repetir": DIAS_SIN_REPETIR_RESENA}


class Pedir(BaseModel):
    clienta_id: int
    cita_id: int | None = None


@router.post("/resenas", status_code=201, dependencies=[Depends(permiso("marketing"))])
def apuntar_resena(datos: Pedir, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    if s.get(Clienta, datos.clienta_id) is None:
        raise HTTPException(404, "No existe ese cliente")
    r = ResenaPedida(clienta_id=datos.clienta_id, cita_id=datos.cita_id, pedida_por=q.nombre)
    s.add(r)
    s.commit()
    return {"id": r.id, "pedida_en": _local(r.pedida_en).isoformat()}


# --- Cumpleaños -------------------------------------------------------------------------

@router.get("/cumpleanos/proximos", dependencies=[Depends(permiso("marketing"))])
def cumpleanos_proximos(dias: int = Query(default=7, ge=0, le=60), s: Session = Depends(sesion),
                        _: Quien = Depends(quien)) -> dict:
    """Quién cumple hoy y en los próximos días, con el texto de felicitación ya escrito."""
    hoy = date.today()
    fechas = {(hoy + timedelta(days=i)).strftime("%m-%d"): i for i in range(dias + 1)}
    lista = []
    for c in s.scalars(select(Clienta).where(Clienta.fecha_nacimiento.is_not(None), Clienta.activa.is_(True))):
        md = c.fecha_nacimiento.strftime("%m-%d")
        if md == "02-29" and "02-29" not in fechas and "03-01" in fechas:
            md = "03-01"  # los del 29 de febrero, el 1 de marzo en años no bisiestos
        if md in fechas:
            lista.append({"id": c.id, "nombre": c.etiqueta, "nombre_pila": (c.nombre or "").split(" ")[0].title(),
                          "movil": c.movil, "en_dias": fechas[md],
                          "anios": (hoy + timedelta(days=fechas[md])).year - c.fecha_nacimiento.year,
                          "acepta_publicidad": bool(c.acepta_sms or c.acepta_email),
                          "ultima_visita": c.fecha_ultima_cita or None})
    lista.sort(key=lambda x: (x["en_dias"], x["nombre"]))
    a = _ajustes(s)
    s.commit()
    return {"texto": _con_baja(a.texto_cumple) or TEXTO_CUMPLE, "clientes": lista}


# --- Tarjetas regalo ----------------------------------------------------------------------

def _codigo(s: Session) -> str:
    while True:
        c = "SB-" + "".join(secrets.choice(LETRAS) for _ in range(4)) + "-" + "".join(secrets.choice(LETRAS) for _ in range(4))
        if s.scalar(select(TarjetaRegalo.id).where(TarjetaRegalo.codigo == c)) is None:
            return c


def _estado_tarjeta(t: TarjetaRegalo) -> str:
    if t.anulada:
        return "anulada"
    if t.saldo <= 0:
        return "gastada"
    if t.caduca and t.caduca < date.today():
        return "caducada"
    return "activa"


def _tarjeta(t: TarjetaRegalo, con_movimientos: bool = False) -> dict:
    d = {"id": t.id, "codigo": t.codigo, "importe": float(t.importe), "saldo": float(t.saldo), "servicio": t.servicio,
         "de": t.de, "para": t.para, "movil_para": t.movil_para, "mensaje": t.mensaje,
         "caduca": t.caduca.isoformat() if t.caduca else None, "estado": _estado_tarjeta(t),
         "creada_por": t.creada_por, "creada_en": _local(t.creada_en).isoformat()}
    if con_movimientos:
        d["movimientos"] = [{"tipo": m.tipo, "importe": float(m.importe), "nota": m.nota, "por": m.por,
                             "fecha": _local(m.fecha).isoformat()} for m in t.movimientos]
    return d


@router.get("/tarjetas", dependencies=[Depends(permiso("marketing"))])
def tarjetas(buscar: str = "", s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    consulta = select(TarjetaRegalo).order_by(TarjetaRegalo.creada_en.desc()).limit(200)
    b = buscar.strip()
    if b:
        patron = f"%{b}%"
        consulta = consulta.where(or_(TarjetaRegalo.codigo.ilike(patron), TarjetaRegalo.para.ilike(patron),
                                      TarjetaRegalo.de.ilike(patron), TarjetaRegalo.movil_para.ilike(patron)))
    lista = [_tarjeta(t) for t in s.scalars(consulta)]
    # Las vendidas en Koibox (último año), para ver que cada una tiene su código aquí
    hace_un_anio = datetime.now(ZONA) - timedelta(days=365)
    koibox = [{"fecha": _local(v.fecha).date().isoformat(), "ticket": v.ticket, "cliente": v.nombre_clienta,
               "concepto": l.concepto, "importe": float(l.total or 0)}
              for l, v in s.execute(select(LineaVenta, Venta).join(Venta, LineaVenta.venta_id == Venta.id)
                                    .where(Venta.fecha >= hace_un_anio,
                                           or_(LineaVenta.tipo == "tarjeta_regalo",
                                               (LineaVenta.tipo == "") & LineaVenta.concepto.ilike("%tarjeta regalo%")))
                                    .order_by(Venta.fecha.desc()).limit(100)).all()]
    return {"tarjetas": lista, "vendidas_koibox": koibox}


@router.get("/tarjetas/{tid}/imagen", dependencies=[Depends(permiso("marketing"))])
def imagen_tarjeta(tid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> Response:
    from .tarjeta_imagen import dibujar
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    png = dibujar(t.importe, t.saldo, t.codigo, t.servicio, t.para, t.de, t.caduca)
    return Response(png, media_type="image/png", headers={"Content-Disposition": f'inline; filename="tarjeta-{t.codigo}.png"'})


@router.get("/tarjetas/{tid}", dependencies=[Depends(permiso("marketing"))])
def tarjeta(tid: int, s: Session = Depends(sesion), _: Quien = Depends(quien)) -> dict:
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    return _tarjeta(t, con_movimientos=True)


class TarjetaNueva(BaseModel):
    importe: Decimal = Field(gt=0, le=5000)
    servicio: str = Field(default="", max_length=200)
    de: str = Field(default="", max_length=200)
    para: str = Field(default="", max_length=200)
    movil_para: str = Field(default="", max_length=30)
    mensaje: str = Field(default="", max_length=500)
    caduca: date | None = None


@router.post("/tarjetas", status_code=201, dependencies=[Depends(permiso("marketing"))])
def nueva_tarjeta(datos: TarjetaNueva, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    caduca = datos.caduca or date.today() + timedelta(days=365)  # un año si no se dice otra cosa
    if caduca < date.today():
        raise HTTPException(400, "La fecha de caducidad ya ha pasado")
    t = TarjetaRegalo(codigo=_codigo(s), importe=datos.importe, saldo=datos.importe, servicio=datos.servicio.strip(),
                      de=datos.de.strip(), para=datos.para.strip(), movil_para=datos.movil_para.strip(),
                      mensaje=datos.mensaje.strip(), caduca=caduca, creada_por=q.nombre)
    t.movimientos.append(MovimientoTarjetaRegalo(tipo="alta", importe=datos.importe, por=q.nombre))
    s.add(t)
    s.commit()
    return _tarjeta(t, con_movimientos=True)


class Canje(BaseModel):
    importe: Decimal = Field(gt=0)
    nota: str = Field(default="", max_length=300)


@router.post("/tarjetas/{tid}/canjear", dependencies=[Depends(permiso("marketing"))])
def canjear(tid: int, datos: Canje, s: Session = Depends(sesion), q: Quien = Depends(quien)) -> dict:
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    estado = _estado_tarjeta(t)
    if estado != "activa":
        raise HTTPException(409, f"La tarjeta está {estado}")
    if datos.importe > t.saldo:
        raise HTTPException(409, f"Solo le quedan {t.saldo} €")
    t.saldo -= datos.importe
    t.movimientos.append(MovimientoTarjetaRegalo(tipo="canje", importe=datos.importe, nota=datos.nota.strip(),
                                                 por=q.nombre))
    s.commit()
    return _tarjeta(t, con_movimientos=True)


class Anular(BaseModel):
    nota: str = Field(default="", max_length=300)


@router.post("/tarjetas/{tid}/anular")
def anular(tid: int, datos: Anular, s: Session = Depends(sesion), q: Quien = Depends(permiso("marketing_gestion"))) -> dict:
    t = s.get(TarjetaRegalo, tid)
    if t is None:
        raise HTTPException(404, "No existe esa tarjeta")
    if t.anulada:
        raise HTTPException(409, "Ya estaba anulada")
    t.anulada = True
    t.movimientos.append(MovimientoTarjetaRegalo(tipo="anulacion", importe=t.saldo, nota=datos.nota.strip(), por=q.nombre))
    s.commit()
    return _tarjeta(t, con_movimientos=True)
