"""Área de la clienta en la web (/reservar/mis-citas.html): ver sus citas próximas, cambiarlas o anularlas.

Entra con el móvil y un código por WhatsApp (el mismo mecanismo que la reserva). El pase dura una hora, va
firmado y no guarda nada en el servidor. Solo ve y toca citas de fichas con su móvil. Las reglas son las
del asistente de WhatsApp: con menos de N horas, citas de varios servicios enlazados o si los cambios
están apagados, lo hace recepción.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
import secrets
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import reservas
from .assistant import Asistente, _duracion_cita, _ids_servicios, _texto
from .koibox import KoiboxError
from .reservas import get_asistente, get_whatsapp, normalizar_movil
from .nucleo.api import _consulta_citas
from .nucleo.bonos import _bono, _consulta as _consulta_bonos, _nombres
from .nucleo.consentimientos import firmas_vigentes, plantillas_de_servicios
from .nucleo.modelos import BonoVendido, Cita, Clienta, SolicitudFirma, ahora
from .nucleo.nucleo import Nucleo, nucleo_global
from .whatsapp import WhatsAppClient

log = logging.getLogger("selfie.mis_citas")
router = APIRouter(prefix="/api/clienta", tags=["clienta"])

PASE_VALE_S = 3600
_ALEATORIA = hashlib.sha256(str(time.time_ns()).encode()).hexdigest()


def _clave(a: Asistente) -> bytes:
    return (a.s.wa_app_secret or _ALEATORIA).encode() + b"|pase-clienta"


def _firmar(a: Asistente, telefono: str) -> str:
    cuerpo = base64.urlsafe_b64encode(json.dumps({"t": telefono, "e": int(time.time()) + PASE_VALE_S}).encode()).decode()
    return cuerpo + "." + hmac.new(_clave(a), cuerpo.encode(), hashlib.sha256).hexdigest()


def sesion(authorization: str = Header(default=""), a: Asistente = Depends(get_asistente)) -> str:
    """Móvil (34600…) de quien tiene el pase en la cabecera Authorization: Bearer …"""
    pase = authorization.removeprefix("Bearer ").strip()
    cuerpo, _, firma = pase.partition(".")
    if not firma or not hmac.compare_digest(firma, hmac.new(_clave(a), cuerpo.encode(), hashlib.sha256).hexdigest()):
        raise HTTPException(401, "Vuelve a entrar con tu móvil")
    try:
        datos = json.loads(base64.urlsafe_b64decode(cuerpo))
    except ValueError:
        raise HTTPException(401, "Vuelve a entrar con tu móvil") from None
    if datos.get("e", 0) < time.time():
        raise HTTPException(401, "La sesión ha caducado; vuelve a entrar")
    return datos["t"]


class Telefono(BaseModel):
    telefono: str = Field(min_length=9, max_length=20)


class Entrada(Telefono):
    codigo: str = Field(min_length=4, max_length=10)


def _fichas(a: Asistente, telefono: str) -> list[dict]:
    try:
        fichas = a.agenda.clientes_por_movil(telefono)
    except KoiboxError:
        raise HTTPException(503, "La agenda no responde ahora; prueba en unos minutos") from None
    return [{"id": int(c["id"]), "nombre": " ".join(str(c.get(k) or "").strip() for k in ("nombre", "apellido1")
                                                    if c.get(k))} for c in fichas]


@router.post("/codigo")
def pedir_codigo(p: Telefono, request: Request, a: Asistente = Depends(get_asistente),
                 wa: WhatsAppClient = Depends(get_whatsapp)) -> dict:
    """Respuesta igual tenga ficha o no, para no revelar quién es clienta; solo se envía si la tiene."""
    reservas._limitar("a:" + reservas._ip(request), (10, 3600))
    tel = normalizar_movil(p.telefono)
    canal = "sms"
    if _fichas(a, tel):
        canal = reservas.mandar_codigo(tel, wa)
    return {"ok": True, "vale_s": reservas.CODIGO_VALE_S, "canal": canal}


@router.post("/entrar")
def entrar(e: Entrada, request: Request, a: Asistente = Depends(get_asistente)) -> dict:
    reservas._limitar("e:" + reservas._ip(request), (30, 3600))
    tel = normalizar_movil(e.telefono)
    reservas.comprobar_codigo(tel, e.codigo)
    fichas = _fichas(a, tel)
    if not fichas:
        raise HTTPException(400, "El código no es correcto")
    reservas._codigos.pop(tel, None)
    return {"pase": _firmar(a, tel), "fichas": fichas}


def _ficha_ok(a: Asistente, tel: str, ficha_id: int) -> None:
    if ficha_id not in {f["id"] for f in _fichas(a, tel)}:
        raise HTTPException(403, "Esa ficha no es de este móvil")


def _puede(a: Asistente, cita: dict, todas: list[dict]) -> str | None:
    """None si la clienta puede cambiar o anular la cita ella misma; si no, el motivo."""
    if not a.s.cambios_citas:
        return "Para cambiar o anular esta cita llámanos al 954 42 48 13"
    motivo = a._motivo_no_cambiable(cita, todas)
    return motivo[:1].upper() + motivo[1:] if motivo else None


def _vigentes(a: Asistente, ficha_id: int) -> list[dict]:
    try:
        return a._citas_vigentes(ficha_id)
    except KoiboxError:
        raise HTTPException(503, "La agenda no responde ahora; prueba en unos minutos") from None


def _cita(a: Asistente, tel: str, ficha_id: int, cita_id: int) -> tuple[dict, list[dict]]:
    _ficha_ok(a, tel, ficha_id)
    citas = _vigentes(a, ficha_id)
    cita = next((c for c in citas if c.get("id") == cita_id), None)
    if cita is None:
        raise HTTPException(404, "Esa cita ya no está vigente")
    motivo = _puede(a, cita, citas)
    if motivo:
        raise HTTPException(409, motivo)
    return cita, citas


@router.get("/fichas")
def fichas(tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    """Fichas de ese móvil, para recuperar la sesión al volver a abrir la página."""
    return {"fichas": _fichas(a, tel)}


@router.get("/citas")
def citas(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    _ficha_ok(a, tel, ficha)
    todas = _vigentes(a, ficha)
    salida = []
    for c in todas:
        motivo = _puede(a, c, todas)
        salida.append({
            "id": c.get("id"), "fecha": c.get("fecha"), "hora": str(c.get("hora_inicio", ""))[:5],
            "titulo": c.get("titulo") or "Cita", "profesional": _texto(c.get("user")),
            "duracion_min": int((_duracion_cita(c).total_seconds() // 60) if _duracion_cita(c) else 0),
            "se_puede_cambiar": motivo is None, "motivo": motivo})
    return {"citas": salida[:20]}


class Anular(BaseModel):
    ficha: int


@router.post("/citas/{cita_id}/anular")
def anular(cita_id: int, p: Anular, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    if not a.s.estado_anulada_id:
        raise HTTPException(409, "Para anular esta cita llámanos al 954 42 48 13")
    cita, _ = _cita(a, tel, p.ficha, cita_id)
    try:
        a._marcar_anulada(cita, "Anulada por la clienta desde la web")
    except KoiboxError:
        log.exception("No se pudo anular la cita %s", cita_id)
        raise HTTPException(503, "No hemos podido anularla; llámanos al 954 42 48 13") from None
    log.info("Cita %s anulada desde la web", cita_id)
    return {"ok": True}


@router.get("/citas/{cita_id}/huecos")
def huecos_para_cambiar(cita_id: int, ficha: int, fecha: str, request: Request, tel: str = Depends(sesion),
                        a: Asistente = Depends(get_asistente)) -> dict:
    reservas._limitar("c:" + reservas._ip(request), reservas.LIMITE_CONSULTAS)
    cita, _ = _cita(a, tel, ficha, cita_id)
    ids = _ids_servicios(cita)
    if not ids or not all(a.agenda.servicio(i) for i in ids):
        raise HTTPException(409, "Para cambiar esta cita llámanos al 954 42 48 13")
    reservas._fecha_ok(a, fecha)
    por_hora: dict[str, dict] = {}
    for h in sorted(reservas._huecos(a, fecha, ids, None), key=lambda h: h["hora"]):
        por_hora.setdefault(h["hora"], {"hora": h["hora"], "profesionales": []})["profesionales"].append(h["user"])
    return {"fecha": fecha, "horas": list(por_hora.values())}


@router.get("/citas/{cita_id}/dias")
def dias_para_cambiar(cita_id: int, ficha: int, desde: str, request: Request, tel: str = Depends(sesion),
                      a: Asistente = Depends(get_asistente)) -> dict:
    reservas._limitar("d:" + reservas._ip(request), (40, 3600))
    cita, _ = _cita(a, tel, ficha, cita_id)
    ids = _ids_servicios(cita)
    return reservas.dias_libres(a, ids, desde, 14, None)


class Cambio(BaseModel):
    ficha: int
    fecha: str
    hora: str = Field(pattern=r"^\d\d:\d\d$")
    empleada_id: int | None = None


@router.post("/citas/{cita_id}/cambiar")
def cambiar(cita_id: int, p: Cambio, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente)) -> dict:
    cita, _ = _cita(a, tel, p.ficha, cita_id)
    ids = _ids_servicios(cita)
    if not ids or not all(a.agenda.servicio(i) for i in ids):
        raise HTTPException(409, "Para cambiar esta cita llámanos al 954 42 48 13")
    reservas._fecha_ok(a, p.fecha)
    libres = [h for h in reservas._huecos(a, p.fecha, ids, p.empleada_id) if h["hora"] == p.hora]
    if not libres:
        raise HTTPException(409, "Esa hora acaba de ocuparse; elige otra")
    empleada = p.empleada_id or libres[0]["user"]
    cambios = {"fecha": p.fecha, "hora_inicio": p.hora, "user": empleada, "titulo": cita.get("titulo") or "Cita"}
    if p.empleada_id:
        cambios["profesional_pedida"] = True
    duracion = _duracion_cita(cita)
    if duracion:
        inicio = datetime.strptime(f"{p.fecha} {p.hora}", "%Y-%m-%d %H:%M")
        cambios["hora_fin"] = (inicio + duracion).strftime("%H:%M")
    try:
        a.agenda.actualizar_cita(int(cita["id"]), cambios)
    except KoiboxError:
        log.exception("No se pudo cambiar la cita %s", cita_id)
        raise HTTPException(503, "No hemos podido cambiarla; llámanos al 954 42 48 13") from None
    log.info("Cita %s cambiada desde la web a %s %s", cita_id, p.fecha, p.hora)
    return {"ok": True, "fecha": p.fecha, "hora": p.hora, "profesional": a.s.empleadas.get(str(empleada), "")}


# --- Bonos y consentimientos (salen del núcleo: copia de Koibox y firmas propias) --------------------

def get_nucleo() -> Nucleo:
    n = nucleo_global()
    if n is None:
        raise HTTPException(503, "Esta parte no está disponible ahora; llámanos al 954 42 48 13")
    return n


def _clienta(s, ficha: int, n: Nucleo) -> Clienta | None:
    """La ficha del núcleo. En modo OlivIA (agenda propia) los ids de ficha ya son los de OlivIA;
    con Koibox, son los de Koibox."""
    if getattr(n, "modo_olivia", False):
        return s.get(Clienta, ficha)
    return s.scalar(select(Clienta).where(Clienta.koibox_id == ficha))


@router.get("/bonos")
def bonos(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
          n: Nucleo = Depends(get_nucleo)) -> dict:
    """Bonos vigentes de la clienta, con las sesiones que le quedan (datos de la copia de Koibox)."""
    _ficha_ok(a, tel, ficha)
    with n.sesiones() as s:
        c = _clienta(s, ficha, n)
        if c is None:
            return {"bonos": []}
        lista = list(s.scalars(_consulta_bonos().where(BonoVendido.clienta_id == c.id)
                               .order_by(BonoVendido.caducidad.asc().nulls_last())))
        nombres = _nombres(s, lista)
        hoy = date.today()
        filas = [_bono(b, nombres, hoy) for b in lista]
    return {"bonos": [{"nombre": f["nombre"], "caducidad": f["caducidad"], "sesiones_restantes": f["sesiones_restantes"],
                       "servicios": f["servicios"], "datos_de": f["datos_de"]} for f in filas if f["vigente"]]}


def _pendientes(s, c: Clienta) -> tuple[list[dict], list[dict]]:
    """(por firmar, ya firmados) para las citas próximas de la clienta."""
    proximas = list(s.scalars(_consulta_citas().where(Cita.clienta_id == c.id, Cita.fecha >= date.today(),
                                                      Cita.borrada_en_koibox.is_(False))))
    necesarias = plantillas_de_servicios(s, {sv.id for cita in proximas for sv in cita.servicios})
    firmadas = firmas_vigentes(s, c.id)
    por_firmar, firmados = [], []
    for p in sorted(necesarias, key=lambda p: p.nombre):
        fechas = sorted({cita.fecha.isoformat() for cita in proximas
                         if {sv.id for sv in cita.servicios} & {x.id for x in p.servicios_cubiertos}})
        if p.id in firmadas:
            firmados.append({"plantilla_id": p.id, "nombre": p.nombre, "firmada": firmadas[p.id].firmada.date().isoformat()})
        else:
            por_firmar.append({"plantilla_id": p.id, "nombre": p.nombre, "citas": fechas})
    return por_firmar, firmados


@router.get("/puntos")
def puntos(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
           n: Nucleo = Depends(get_nucleo)) -> dict:
    """Puntos de la clienta en el programa de la app (si el centro lo tiene encendido)."""
    from .nucleo.fidelidad import saldo
    from .nucleo.marketing import _ajustes
    _ficha_ok(a, tel, ficha)
    with n.sesiones() as s:
        aj = _ajustes(s)
        c = _clienta(s, ficha, n)
        if not aj.fid_activa or c is None:
            return {"activa": False}
        return {"activa": True, "puntos_por_euro": aj.fid_puntos_por_euro, "puntos_premio": aj.fid_puntos_premio,
                "premio_euros": aj.fid_premio_euros, "puntos_amiga": aj.fid_puntos_amiga, "codigo": c.codigo or "",
                **saldo(s, aj, c.id)}


@router.get("/consentimientos")
def consentimientos(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
                    n: Nucleo = Depends(get_nucleo)) -> dict:
    """Consentimientos que piden sus próximas citas: los que faltan por firmar y los ya firmados."""
    _ficha_ok(a, tel, ficha)
    with n.sesiones() as s:
        c = _clienta(s, ficha, n)
        if c is None:
            return {"por_firmar": [], "firmados": []}
        por_firmar, firmados = _pendientes(s, c)
    return {"por_firmar": por_firmar, "firmados": firmados}


class PedirFirma(BaseModel):
    ficha: int


@router.post("/consentimientos/{plantilla_id}/firmar")
def firmar(plantilla_id: int, p: PedirFirma, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
           n: Nucleo = Depends(get_nucleo)) -> dict:
    """Enlace de un solo uso a la página de firma de siempre (/firmar/…), solo de un consentimiento que
    pidan sus próximas citas y aún no tenga firmado."""
    _ficha_ok(a, tel, p.ficha)
    with n.sesiones() as s:
        c = _clienta(s, p.ficha, n)
        if c is None:
            raise HTTPException(404, "No encontramos tu ficha; llámanos al 954 42 48 13")
        por_firmar, _ = _pendientes(s, c)
        if plantilla_id not in {x["plantilla_id"] for x in por_firmar}:
            raise HTTPException(409, "Ese consentimiento no hace falta o ya está firmado")
        plantilla = next(x for x in plantillas_de_servicios(s, {sv.id for cita in s.scalars(
            _consulta_citas().where(Cita.clienta_id == c.id, Cita.fecha >= date.today())) for sv in cita.servicios})
            if x.id == plantilla_id)
        sol = SolicitudFirma(token=secrets.token_urlsafe(32), clienta_id=c.id, version_id=plantilla.vigente.id,
                             metodo="enlace", creada_por="web de clientas", caduca=ahora() + timedelta(days=1))
        s.add(sol)
        s.commit()
        return {"url": f"/firmar/{sol.token}"}


# --- Tarjeta regalo desde la cuenta (la clienta ya está identificada: no se le piden sus datos) ---------------

class PedidoTarjeta(BaseModel):
    ficha: int
    importe: int
    servicios_ids: list[int] = Field(default_factory=list, max_length=12)
    para: str = Field(min_length=2, max_length=120)
    de: str = Field(min_length=2, max_length=120)
    movil_para: str = Field(default="", max_length=20)


@router.post("/tarjeta-regalo", status_code=201)
def regalar_tarjeta(d: PedidoTarjeta, request: Request, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
                    n: Nucleo = Depends(get_nucleo)) -> dict:
    from .nucleo.tarjeta_regalo_web import crear_pedido
    reservas._limitar("tr:" + tel, (6, 3600))
    ficha = next((f for f in _fichas(a, tel) if f["id"] == d.ficha), None)
    if ficha is None:
        raise HTTPException(403, "Esa ficha no es de este móvil")
    with n.sesiones() as s:
        return crear_pedido(s, d.importe, d.servicios_ids, d.para, d.de, ficha["nombre"], tel[-9:], "", d.movil_para, "App clienta")


@router.get("/tarjetas-regalo")
def mis_tarjetas_regalo(tel: str = Depends(sesion), n: Nucleo = Depends(get_nucleo)) -> dict:
    """Tarjetas regalo que ha comprado este móvil (el código sirve para pagar al reservar)."""
    from sqlalchemy import select as _sel
    from .nucleo.modelos import TarjetaRegalo
    with n.sesiones() as s:
        filas = list(s.scalars(_sel(TarjetaRegalo).where(TarjetaRegalo.pagador_movil == tel[-9:],
                                                         TarjetaRegalo.estado_pago.in_(("pendiente", "pagada")))
                               .order_by(TarjetaRegalo.id.desc()).limit(20)))
        return {"tarjetas": [{"para": t.para, "importe": float(t.importe), "estado": t.estado_pago,
                              "codigo": t.codigo if t.estado_pago == "pagada" else "",
                              "caduca": t.caduca.isoformat() if t.caduca else None,
                              "asignada": t.asignada_clienta_id is not None} for t in filas]}


@router.get("/compras")
def ultimas_compras(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
                    n: Nucleo = Depends(get_nucleo)) -> dict:
    """Sus 3 últimas compras (tickets cobrados en el centro, sin devoluciones), con lo que se llevó."""
    from .nucleo.modelos import Venta
    _ficha_ok(a, tel, ficha)
    with n.sesiones() as s:
        c = _clienta(s, ficha, n)
        if c is None:
            return {"compras": []}
        ventas = list(s.scalars(select(Venta).where(Venta.clienta_id == c.id, ~Venta.ticket.startswith("R-"), Venta.total > 0)
                                .order_by(Venta.fecha.desc()).limit(3)))
        return {"compras": [{"fecha": v.fecha.date().isoformat(), "total": float(v.total),
                             "conceptos": [ln.concepto for ln in v.lineas][:6]} for v in ventas]}
