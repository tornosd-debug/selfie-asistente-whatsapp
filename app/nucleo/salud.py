"""Endpoints de consentimientos, casillas de salud y la página pública de firma."""

from __future__ import annotations

import logging
import os
import hashlib
import hmac
import secrets
import time
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..url_publica import url_publica

from ..sms import enviar_sms, sms_configurado
from .api import Quien, _consulta_citas, nucleo_actual, quien, sesion, solo_admin
from .comunicacion import registrar_mensaje
from .consentimientos import (condiciones, firmas_vigentes, guardar_condiciones, huella_firma, pdf_firma,
                              plantillas_de_servicios)
from .modelos import (CONDICIONES_SALUD, AccesoDatos, Cita, Clienta, Conversacion, FirmaConsentimiento,
                      Mensaje, PlantillaConsentimiento, Recurso, Servicio, SolicitudFirma, VersionConsentimiento, ahora)
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.salud")
router = APIRouter(prefix="/api/v1", tags=["salud y consentimientos"])
DIAS_ENLACE = 14
MAX_FIRMA = 400_000  # bytes del PNG en base64


class Casilla(BaseModel):
    texto: str = Field(min_length=3, max_length=400)
    obligatoria: bool = True


class NuevaPlantilla(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    texto: str = Field(min_length=20, max_length=30000)
    casillas: list[Casilla] | None = Field(default=None, max_length=4)
    pide_cuestionario: bool = True
    servicio_ids: list[int] = []
    recurso_ids: list[int] = []


class CambioPlantilla(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=120)
    texto: str | None = Field(default=None, min_length=20, max_length=30000)
    casillas: list[Casilla] | None = Field(default=None, max_length=4)
    pide_cuestionario: bool | None = None
    activa: bool | None = None
    servicio_ids: list[int] | None = None
    recurso_ids: list[int] | None = None


class Claves(BaseModel):
    claves: list[str]


class PedirFirma(BaseModel):
    plantilla_id: int
    metodo: str = "enlace"  # enlace | tablet
    enviar_whatsapp: bool = False


class Firma(BaseModel):
    nombre: str = Field(min_length=3, max_length=200)
    firma_png: str = Field(max_length=MAX_FIRMA)
    acepta: bool
    condiciones: list[str] = []
    casillas: list[int] = []  # posiciones de las casillas marcadas
    codigo: str = Field(default="", max_length=10)  # código SMS, obligatorio en la firma por enlace si hay SMS


def _plantilla(p: PlantillaConsentimiento) -> dict:
    v = p.vigente
    return {"id": p.id, "nombre": p.nombre, "activa": p.activa, "pide_cuestionario": p.pide_cuestionario,
            "version": v.numero if v else None, "texto": v.texto if v else "", "casillas": (v.casillas or []) if v else [],
            "servicios": [{"id": x.id, "nombre": x.nombre} for x in sorted(p.servicios, key=lambda x: x.nombre)],
            "recursos": [{"id": r.id, "nombre": r.nombre} for r in sorted(p.recursos, key=lambda r: r.nombre)],
            "servicios_de_equipos": [{"id": x.id, "nombre": x.nombre}
                                     for x in sorted(p.servicios_cubiertos, key=lambda x: x.nombre)
                                     if x.id not in {y.id for y in p.servicios}]}


def _con_relaciones():
    return select(PlantillaConsentimiento).options(selectinload(PlantillaConsentimiento.servicios),
                                                   selectinload(PlantillaConsentimiento.recursos).selectinload(Recurso.servicios),
                                                   selectinload(PlantillaConsentimiento.versiones))


def _recursos(s: Session, ids: list[int]) -> list[Recurso]:
    filas = list(s.scalars(select(Recurso).where(Recurso.id.in_(ids)))) if ids else []
    if len(filas) != len(set(ids)):
        raise HTTPException(400, "Algún equipo no existe")
    return filas


def _servicios(s: Session, ids: list[int]) -> list[Servicio]:
    filas = list(s.scalars(select(Servicio).where(Servicio.id.in_(ids)))) if ids else []
    if len(filas) != len(set(ids)):
        raise HTTPException(400, "Algún servicio no existe")
    return filas


# --- Plantillas (las gestiona administración) ---------------------------------

@router.get("/salud/condiciones")
def lista_condiciones(_: Quien = Depends(quien)) -> dict:
    return CONDICIONES_SALUD


@router.get("/consentimientos")
def plantillas(_: Quien = Depends(quien), s: Session = Depends(sesion)) -> list[dict]:
    return [_plantilla(p) for p in s.scalars(_con_relaciones().order_by(PlantillaConsentimiento.nombre))]


@router.post("/consentimientos", status_code=201)
def crear_plantilla(datos: NuevaPlantilla, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    if s.scalar(select(PlantillaConsentimiento.id).where(PlantillaConsentimiento.nombre == datos.nombre.strip())):
        raise HTTPException(409, "Ya hay un consentimiento con ese nombre")
    p = PlantillaConsentimiento(nombre=datos.nombre.strip(), pide_cuestionario=datos.pide_cuestionario)
    p.servicios = _servicios(s, datos.servicio_ids)
    p.recursos = _recursos(s, datos.recurso_ids)
    p.versiones = [VersionConsentimiento(numero=1, texto=datos.texto.strip(), creada_por=q.nombre,
                                         casillas=[c.model_dump() for c in datos.casillas] if datos.casillas else None)]
    s.add(p)
    s.commit()
    return _plantilla(s.scalar(_con_relaciones().where(PlantillaConsentimiento.id == p.id)))


@router.put("/consentimientos/{plantilla_id}")
def cambiar_plantilla(plantilla_id: int, datos: CambioPlantilla, q: Quien = Depends(solo_admin),
                      s: Session = Depends(sesion)) -> dict:
    p = s.scalar(_con_relaciones().where(PlantillaConsentimiento.id == plantilla_id))
    if p is None:
        raise HTTPException(404, "No existe")
    if datos.nombre:
        p.nombre = datos.nombre.strip()
    for campo in ("pide_cuestionario", "activa"):
        if getattr(datos, campo) is not None:
            setattr(p, campo, getattr(datos, campo))
    if datos.servicio_ids is not None:
        p.servicios = _servicios(s, datos.servicio_ids)
    if datos.recurso_ids is not None:
        p.recursos = _recursos(s, datos.recurso_ids)
    nuevas = [c.model_dump() for c in datos.casillas] if datos.casillas is not None else None
    cambia_texto = bool(datos.texto) and (p.vigente is None or datos.texto.strip() != p.vigente.texto)
    cambia_casillas = nuevas is not None and (p.vigente is None or nuevas != (p.vigente.casillas or []))
    if cambia_texto or cambia_casillas:
        # Texto o casillas nuevos = versión nueva: las firmas anteriores dejan de valer para las próximas citas
        p.versiones.append(VersionConsentimiento(
            numero=(p.vigente.numero if p.vigente else 0) + 1,
            texto=datos.texto.strip() if datos.texto else p.vigente.texto,
            casillas=nuevas if nuevas is not None else (p.vigente.casillas if p.vigente else None),
            creada_por=q.nombre))
    s.commit()
    return _plantilla(s.scalar(_con_relaciones().where(PlantillaConsentimiento.id == p.id)))


@router.put("/servicios/{servicio_id}/contraindicaciones")
def contraindicaciones(servicio_id: int, datos: Claves, _: Quien = Depends(solo_admin),
                       s: Session = Depends(sesion)) -> dict:
    sv = s.get(Servicio, servicio_id)
    if sv is None:
        raise HTTPException(404, "No existe")
    desconocidas = set(datos.claves) - set(CONDICIONES_SALUD)
    if desconocidas:
        raise HTTPException(400, f"Casillas desconocidas: {', '.join(sorted(desconocidas))}")
    sv.contraindicaciones = sorted(set(datos.claves))
    s.commit()
    return {"id": sv.id, "nombre": sv.nombre, "contraindicaciones": sv.contraindicaciones}


# --- Salud de una clienta -------------------------------------------------------

@router.get("/clientas/{clienta_id}/salud")
def salud_clienta(clienta_id: int, q: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual),
                  s: Session = Depends(sesion)) -> dict:
    """Consentimientos que necesitan sus próximas citas (firmados o no) y, con permiso, sus casillas."""
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    proximas = s.scalars(_consulta_citas().where(Cita.clienta_id == c.id, Cita.fecha >= date.today(),
                                                 Cita.borrada_en_koibox.is_(False)))
    necesarias = plantillas_de_servicios(s, {sv.id for cita in proximas for sv in cita.servicios})
    firmadas = firmas_vigentes(s, c.id)
    ids = {p.id for p in necesarias} | set(firmadas)
    lista = []
    for p in s.scalars(_con_relaciones().where(PlantillaConsentimiento.id.in_(ids)).order_by(PlantillaConsentimiento.nombre)):
        f = firmadas.get(p.id)
        lista.append({"plantilla_id": p.id, "nombre": p.nombre, "version": p.vigente.numero,
                      "necesario": p in necesarias, "firmado": f is not None,
                      "firma": {"id": f.id, "firmada": f.firmada.isoformat(), "metodo": f.metodo} if f else None})
    # Las casillas de salud solo salen si una próxima cita lleva un servicio que las pide
    # (consentimiento con cuestionario): si no, ni se descifran ni se registra acceso.
    necesaria = any(p.pide_cuestionario for p in necesarias)
    salida = {"consentimientos": lista, "puede_ver_salud": q.ve_salud, "salud_necesaria": necesaria}
    if q.ve_salud and necesaria:
        salida["condiciones"] = condiciones(n.cifrador, c)
        salida["condiciones_actualizadas"] = c.condiciones_actualizadas.isoformat() if c.condiciones_actualizadas else None
        s.add(AccesoDatos(usuaria=q.nombre, clienta_id=c.id, que="casillas de salud"))
        s.commit()
    return salida


@router.put("/clientas/{clienta_id}/condiciones")
def cambiar_condiciones(clienta_id: int, datos: Claves, q: Quien = Depends(quien),
                        n: Nucleo = Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    if not q.ve_salud:
        raise HTTPException(403, "No tienes permiso para ver ni cambiar datos de salud")
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    try:
        claves = guardar_condiciones(n.cifrador, c, datos.claves)
    except ValueError as e:
        raise HTTPException(503, str(e)) from e
    s.add(AccesoDatos(usuaria=q.nombre, clienta_id=c.id, que="cambio de casillas de salud"))
    s.commit()
    return {"condiciones": claves}


@router.post("/clientas/{clienta_id}/firmas/solicitud")
def pedir_firma(clienta_id: int, datos: PedirFirma, request: Request, q: Quien = Depends(quien),
                n: Nucleo = Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    """Crea un enlace de firma de un solo uso. Con enviar_whatsapp, se lo manda a la clienta
    (solo dentro de las 24 h desde su último mensaje, como cualquier texto libre)."""
    c = s.get(Clienta, clienta_id)
    p = s.scalar(_con_relaciones().where(PlantillaConsentimiento.id == datos.plantilla_id))
    if c is None or p is None or not p.activa or p.vigente is None:
        raise HTTPException(404, "No existe")
    if datos.metodo not in ("enlace", "tablet"):
        raise HTTPException(400, "Método no válido")
    sol = SolicitudFirma(token=secrets.token_urlsafe(32), clienta_id=c.id, version_id=p.vigente.id,
                         metodo=datos.metodo, creada_por=q.nombre, caduca=ahora() + timedelta(days=DIAS_ENLACE))
    s.add(sol)
    s.flush()
    base = os.environ.get("URL_PUBLICA", "").strip().rstrip("/") or url_publica()
    url = f"{base}/firmar/{sol.token}"
    enviado = False
    if datos.enviar_whatsapp:
        if not c.movil_normalizado:
            raise HTTPException(400, "El cliente no tiene móvil en la ficha")
        if n.enviar_whatsapp is None:
            raise HTTPException(503, "WhatsApp no está conectado")
        conv = s.scalar(select(Conversacion).where(Conversacion.canal == "whatsapp",
                                                   Conversacion.contacto == c.movil_normalizado))
        ultimo = s.scalar(select(Mensaje.creado).where(Mensaje.conversacion_id == conv.id, Mensaje.sentido == "entrante")
                          .order_by(Mensaje.id.desc()).limit(1)) if conv else None
        if ultimo is not None and ultimo.tzinfo is None:
            ultimo = ultimo.replace(tzinfo=ahora().tzinfo)
        if ultimo is None or ahora() - ultimo > timedelta(hours=24):
            raise HTTPException(409, "Han pasado más de 24 h desde su último mensaje: copia el enlace y "
                                     "mándaselo cuando escriba, o usa la tablet.")
        texto = (f"Hola, {c.nombre} 😊 Antes de tu cita necesitamos tu consentimiento para "
                 f"{p.nombre}. Puedes leerlo y firmarlo aquí: {url}")
        try:
            wamid = n.enviar_whatsapp(c.movil_normalizado, texto)
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo mandar el enlace de firma")
            raise HTTPException(502, "WhatsApp no aceptó el mensaje") from e
        m = registrar_mensaje(s, canal="whatsapp", contacto=c.movil_normalizado, sentido="saliente",
                              autor="equipo", texto=texto, id_externo=wamid or None)
        if m is not None:
            m.usuaria = q.nombre
        enviado = True
    s.commit()
    return {"url": url, "caduca": sol.caduca.isoformat(), "enviado": enviado}


@router.get("/firmas/{firma_id}/pdf")
def pdf(firma_id: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> Response:
    f = s.scalar(select(FirmaConsentimiento).where(FirmaConsentimiento.id == firma_id)
                 .options(selectinload(FirmaConsentimiento.version).selectinload(VersionConsentimiento.plantilla)))
    if f is None:
        raise HTTPException(404, "No existe")
    return Response(pdf_firma(f), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="consentimiento-{f.id}.pdf"'})


# --- Página pública de firma (sin cuenta: vale el enlace de un solo uso) --------

def _solicitud(s: Session, token: str) -> SolicitudFirma:
    sol = s.scalar(select(SolicitudFirma).where(SolicitudFirma.token == token)
                   .options(selectinload(SolicitudFirma.version).selectinload(VersionConsentimiento.plantilla),
                            selectinload(SolicitudFirma.clienta)))
    if sol is None:
        raise HTTPException(404, "Este enlace no existe")
    caduca = sol.caduca if sol.caduca.tzinfo else sol.caduca.replace(tzinfo=ahora().tzinfo)
    if sol.usada_en is not None:
        raise HTTPException(410, "Este consentimiento ya está firmado. ¡Gracias!")
    if caduca < ahora():
        raise HTTPException(410, "Este enlace ha caducado. Pide otro en el centro.")
    return sol


# Código por SMS para firmar por enlace: se guarda (con hash) en memoria, por enlace. Si el servidor se reinicia,
# se pide otro. 10 minutos de vida, 5 intentos, 45 s entre envíos y 4 envíos por hora.
CODIGO_VALE_S, CODIGO_INTENTOS, CODIGO_ESPERA_S, CODIGO_POR_HORA = 600, 5, 45, 4
_codigos_firma: dict[str, dict] = {}


def _pide_codigo(sol: SolicitudFirma) -> bool:
    return sol.metodo == "enlace" and sms_configurado()  # en la tablet del centro firma la clienta delante de nosotras


def _hash_codigo(token: str, codigo: str, sal: str) -> str:
    return hashlib.sha256(f"{sal}:{token}:{codigo}".encode()).hexdigest()


def _movil_oculto(tel: str) -> str:
    return "•••••• " + tel[-3:] if tel else ""


def _sesion_publica(n: Nucleo = Depends(nucleo_actual)):
    with n.sesiones() as s:
        yield s


@router.get("/firma/{token}")
def ver_para_firmar(token: str, s: Session = Depends(_sesion_publica)) -> dict:
    sol = _solicitud(s, token)
    v = sol.version
    return {"centro": "Selfie Beauty", "clienta": sol.clienta.nombre, "nombre_completo": sol.clienta.nombre_completo,
            "consentimiento": v.plantilla.nombre,
            "version": v.numero, "texto": v.texto, "pide_cuestionario": v.plantilla.pide_cuestionario,
            "casillas": v.casillas or [], "condiciones": CONDICIONES_SALUD, "metodo": sol.metodo,
            "pide_codigo": _pide_codigo(sol), "movil": _movil_oculto(sol.clienta.movil_normalizado)}


@router.post("/firma/{token}/codigo")
def pedir_codigo_firma(token: str, canal: str = "sms", s: Session = Depends(_sesion_publica)) -> dict:
    """Manda un código de 6 cifras al móvil de la ficha, para comprobar que firma su dueña: por SMS (por defecto)
    o, como segunda opción (?canal=whatsapp), por WhatsApp con la plantilla de códigos."""
    sol = _solicitud(s, token)
    if not _pide_codigo(sol):
        raise HTTPException(400, "Este consentimiento no necesita código")
    tel = sol.clienta.movil_normalizado
    if not tel:
        raise HTTPException(409, "No tenemos tu móvil en la ficha: pide que lo firmes en el centro")
    ahora_m = time.monotonic()
    previo = _codigos_firma.get(token)
    if previo and ahora_m - previo["enviado"] < CODIGO_ESPERA_S:
        raise HTTPException(429, "Espera unos segundos antes de pedir otro código")
    envios = [t for t in (previo or {}).get("envios", []) if ahora_m - t < 3600]
    if len(envios) >= CODIGO_POR_HORA:
        raise HTTPException(429, "Ya te hemos enviado varios códigos; prueba más tarde o llámanos al 954 42 48 13")
    codigo = f"{secrets.randbelow(10**6):06d}"
    por_wa = canal == "whatsapp"
    try:
        if por_wa:
            from .. import reservas
            reservas.get_whatsapp().enviar_codigo(tel, reservas._plantilla_codigo(), codigo)
        else:
            enviar_sms(tel, f"Tu código para firmar en Selfie Beauty es {codigo}. Caduca en {CODIGO_VALE_S // 60} minutos.")
    except Exception:  # noqa: BLE001
        log.exception("No se pudo mandar el código de firma por %s", "WhatsApp" if por_wa else "SMS")
        raise HTTPException(503, "No hemos podido mandarte el código; llámanos al 954 42 48 13 o fírmalo en el centro") from None
    sal = secrets.token_hex(8)
    _codigos_firma[token] = {"hash": _hash_codigo(token, codigo, sal), "sal": sal, "caduca": ahora_m + CODIGO_VALE_S,
                             "fallos": 0, "enviado": ahora_m, "envios": envios + [ahora_m]}
    return {"ok": True, "movil": _movil_oculto(tel), "vale_s": CODIGO_VALE_S, "canal": "whatsapp" if por_wa else "sms"}


def _comprobar_codigo_firma(token: str, codigo: str) -> None:
    c = _codigos_firma.get(token)
    if not c or time.monotonic() > c["caduca"]:
        raise HTTPException(400, "Pide un código para poder firmar")
    if c["fallos"] >= CODIGO_INTENTOS:
        _codigos_firma.pop(token, None)
        raise HTTPException(400, "Demasiados intentos; pide un código nuevo")
    if not hmac.compare_digest(c["hash"], _hash_codigo(token, codigo.strip(), c["sal"])):
        c["fallos"] += 1
        raise HTTPException(400, "El código no es correcto")


@router.post("/firma/{token}")
def firmar(token: str, datos: Firma, request: Request, n: Nucleo = Depends(nucleo_actual),
           s: Session = Depends(_sesion_publica)) -> dict:
    sol = _solicitud(s, token)
    if not datos.acepta:
        raise HTTPException(400, "Tienes que marcar que has leído y aceptas el consentimiento")
    if not datos.firma_png.startswith("data:image/png;base64,") or len(datos.firma_png) < 200:
        raise HTTPException(400, "Falta la firma")
    if _pide_codigo(sol):
        _comprobar_codigo_firma(token, datos.codigo)
    cuando = ahora()  # la fecha y la hora las pone el servidor en el momento de firmar
    v = sol.version
    marcadas = sorted(set(datos.casillas))
    pedidas = v.casillas or []
    if any(i < 0 or i >= len(pedidas) for i in marcadas):
        raise HTTPException(400, "Casilla desconocida")
    if any(c.get("obligatoria", True) and i not in marcadas for i, c in enumerate(pedidas)):
        raise HTTPException(400, "Marca todas las casillas obligatorias para poder firmar")
    f = FirmaConsentimiento(
        clienta_id=sol.clienta_id, version_id=v.id, nombre_firmante=datos.nombre.strip(), firma_png=datos.firma_png,
        metodo=sol.metodo, recogida_por=sol.creada_por if sol.metodo == "tablet" else "",
        ip=(request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else ""))[:64],
        navegador=request.headers.get("user-agent", "")[:300], firmada=cuando,
        casillas_marcadas=marcadas if pedidas else None,
        sms_movil=sol.clienta.movil_normalizado if _pide_codigo(sol) else "",
        sms_verificado_en=cuando if _pide_codigo(sol) else None,
        huella=huella_firma(v.texto + (f"\nCasillas marcadas: {marcadas}" if pedidas else ""), datos.firma_png, datos.nombre.strip(), cuando.isoformat()))
    s.add(f)
    sol.usada_en = cuando
    _codigos_firma.pop(token, None)
    if v.plantilla.pide_cuestionario:
        try:
            guardar_condiciones(n.cifrador, sol.clienta, datos.condiciones)
        except ValueError:
            log.error("Firma guardada sin las casillas de salud: falta NUCLEO_CLAVE_CIFRADO")
    s.commit()
    return {"ok": True}
