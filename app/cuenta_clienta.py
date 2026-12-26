"""Cuenta de la clienta en la web (/reservar/cuenta.html): crear la cuenta, ver y corregir sus datos,
gestionar la publicidad y ejercer sus derechos de protección de datos (RGPD).

La «cuenta» es la ficha de la clienta en OlivIA, verificada con su móvil (código por WhatsApp): no hay
contraseñas que guardar ni olvidar. Reglas:
- Crear cuenta = abrir ficha con nombre, apellidos, correo y fecha de nacimiento, aceptando la política de
  privacidad. La publicidad es una casilla aparte, desmarcada por defecto (RGPD: consentimiento libre y expreso).
- El móvil no se cambia desde aquí (es lo que la identifica): lo cambia recepción.
- Descargar mis datos (art. 15 y 20) entrega ficha, citas, bonos y firmas. Los datos de salud y el DNI no salen
  por la web: se entregan en persona con identificación.
- Borrar la cuenta no es automático: hay obligaciones de conservación (facturas, consentimientos firmados,
  historia clínica). La petición va como tarea al equipo, que contesta en un mes.
"""

from __future__ import annotations

import logging
import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import reservas
from .assistant import _EMAIL, Asistente
from .koibox import KoiboxError
from .mis_citas import _clienta, _ficha_ok, _fichas, _firmar, get_nucleo, sesion
from .nucleo.api import _consulta_citas
from .nucleo.bonos import _bono, _consulta as _consulta_bonos, _nombres
from .nucleo.modelos import BonoVendido, Cita, Clienta, FirmaConsentimiento, Tarea, ahora
from .nucleo.nucleo import Nucleo
from .reservas import get_asistente, get_whatsapp, normalizar_movil
from .whatsapp import WhatsAppClient

log = logging.getLogger("selfie.cuenta")
router = APIRouter(prefix="/api/clienta", tags=["clienta"])

TIPOS_SOLICITUD = {
    "borrar": "Borrar mi cuenta y mis datos",
    "datos_salud": "Recibir mis datos de salud y DNI",
    "limitar": "Limitar o oponerme al uso de mis datos",
}


@router.get("/info")
def info() -> dict:
    import os
    return {"privacidad_url": reservas._url_privacidad(),
            "whatsapp_enlace": "https://wa.me/" + os.environ.get("RESERVA_WA_NUMERO", "34954709934").strip()
                               + "?text=Quiero%20entrar"}


class Telefono(BaseModel):
    telefono: str = Field(min_length=9, max_length=20)
    web: str = ""  # trampa para robots


@router.post("/codigo-alta")
def codigo_alta(p: Telefono, request: Request, wa: WhatsAppClient = Depends(get_whatsapp)) -> dict:
    """Código por SMS (o WhatsApp si falla) para crear la cuenta. Se manda tenga ficha o no; no revela nada."""
    if p.web:
        return {"ok": True, "vale_s": reservas.CODIGO_VALE_S}
    reservas._limitar("ca:" + reservas._ip(request), (10, 3600))
    canal = reservas.mandar_codigo(normalizar_movil(p.telefono), wa)
    return {"ok": True, "vale_s": reservas.CODIGO_VALE_S, "canal": canal}


class Alta(BaseModel):
    telefono: str = Field(min_length=9, max_length=20)
    codigo: str = Field(min_length=4, max_length=10)
    nombre: str = Field(min_length=1, max_length=60)
    apellido1: str = Field(min_length=1, max_length=60)
    apellido2: str = Field(default="", max_length=60)
    email: str = Field(max_length=120)
    fecha_nacimiento: str
    acepta_privacidad: bool
    acepta_publicidad: bool = False
    web: str = ""


def _fecha_nacimiento(texto: str) -> date:
    try:
        d = date.fromisoformat(texto.strip())
    except ValueError:
        raise HTTPException(400, "La fecha de nacimiento no es válida") from None
    if not (1900 <= d.year <= date.today().year) or d > date.today():
        raise HTTPException(400, "Esa fecha de nacimiento no parece correcta")
    return d


def _email(texto: str) -> str:
    texto = texto.strip()
    if not _EMAIL.match(texto):
        raise HTTPException(400, "Ese correo electrónico no parece válido")
    return texto


def _marcar_consentimientos(n: Nucleo, ficha: int, *, rgpd: bool | None, publicidad: bool | None, nota: str = "") -> None:
    """Guarda en la copia del núcleo lo que la clienta ha aceptado, con la fecha."""
    with n.sesiones() as s:
        c = _clienta(s, ficha, n)
        if c is None:
            return
        if rgpd is not None:
            c.acepta_rgpd = rgpd
        if publicidad is not None:
            c.acepta_email = publicidad
            c.acepta_sms = publicidad
        if nota:
            c.notas = (c.notas + "\n" if c.notas else "") + nota
        s.commit()


@router.post("/alta", status_code=201)
def alta(d: Alta, request: Request, a: Asistente = Depends(get_asistente), wa: WhatsAppClient = Depends(get_whatsapp)) -> dict:
    if d.web:
        return {"ok": True}
    reservas._limitar("al:" + reservas._ip(request), (10, 3600))
    if not d.acepta_privacidad:
        raise HTTPException(400, "Hay que aceptar la política de privacidad")
    tel = normalizar_movil(d.telefono)
    reservas.comprobar_codigo(tel, d.codigo)
    nombre = d.nombre.strip()
    if not nombre or not d.apellido1.strip():
        raise HTTPException(400, "Escribe tu nombre y tu primer apellido")
    nacimiento = _fecha_nacimiento(d.fecha_nacimiento)
    email = _email(d.email)
    if _fichas(a, tel):
        raise HTTPException(409, "Ya tienes cuenta con este móvil: entra con el código")
    try:
        cliente = a.agenda.crear_cliente(telefono=tel, nombre=nombre, apellido1=d.apellido1.strip(),
                                         apellido2=d.apellido2.strip(), email=email,
                                         fecha_nacimiento=nacimiento.isoformat(), origen="Cuenta web")
        a._alta_en_nucleo(tel, cliente)
    except KoiboxError:
        log.exception("No se pudo crear la cuenta")
        raise HTTPException(503, "No hemos podido crear tu cuenta; llámanos al 954 42 48 13") from None
    reservas._codigos.pop(tel, None)
    from .nucleo.nucleo import nucleo_global
    n = nucleo_global()
    if n is not None:
        _marcar_consentimientos(n, int(cliente["id"]), rgpd=True, publicidad=d.acepta_publicidad,
                                nota=f"Cuenta web: aceptó la política de privacidad el {ahora():%Y-%m-%d %H:%M}"
                                     f" y {'sí' if d.acepta_publicidad else 'no'} aceptó publicidad.")
    return {"pase": _firmar(a, tel), "fichas": _fichas(a, tel)}


# --- Perfil -----------------------------------------------------------------------------------------

def _perfil(c: Clienta) -> dict:
    return {"nombre": c.nombre, "apellido1": c.apellido1, "apellido2": c.apellido2, "email": c.email,
            "fecha_nacimiento": c.fecha_nacimiento.isoformat() if c.fecha_nacimiento else "",
            "movil": c.movil, "acepta_publicidad": bool(c.acepta_email or c.acepta_sms),
            "acepta_privacidad": bool(c.acepta_rgpd)}


def _ficha_nucleo(s, n: Nucleo, ficha: int) -> Clienta:
    c = _clienta(s, ficha, n)
    if c is None:
        raise HTTPException(404, "No encontramos tu ficha; llámanos al 954 42 48 13")
    return c


@router.get("/perfil")
def perfil(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
           n: Nucleo = Depends(get_nucleo)) -> dict:
    _ficha_ok(a, tel, ficha)
    with n.sesiones() as s:
        return _perfil(_ficha_nucleo(s, n, ficha))


class CambioPerfil(BaseModel):
    ficha: int
    nombre: str = Field(min_length=1, max_length=60)
    apellido1: str = Field(min_length=1, max_length=60)
    apellido2: str = Field(default="", max_length=60)
    email: str = Field(max_length=120)
    fecha_nacimiento: str
    acepta_publicidad: bool


@router.put("/perfil")
def cambiar_perfil(p: CambioPerfil, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
                   n: Nucleo = Depends(get_nucleo)) -> dict:
    _ficha_ok(a, tel, p.ficha)
    nacimiento = _fecha_nacimiento(p.fecha_nacimiento)
    email = _email(p.email)
    if not p.nombre.strip() or not p.apellido1.strip():
        raise HTTPException(400, "Escribe tu nombre y tu primer apellido")
    cambios = {"nombre": p.nombre.strip(), "apellido1": p.apellido1.strip(), "apellido2": p.apellido2.strip(),
               "email": email, "fecha_nacimiento": nacimiento.isoformat()}
    try:
        a.agenda.actualizar_cliente(p.ficha, cambios)
    except KoiboxError:
        log.exception("No se pudo guardar el perfil")
        raise HTTPException(503, "No hemos podido guardar tus datos; llámanos al 954 42 48 13") from None
    with n.sesiones() as s:
        c = _ficha_nucleo(s, n, p.ficha)
        c.nombre, c.apellido1, c.apellido2 = cambios["nombre"], cambios["apellido1"], p.apellido2.strip()
        c.email, c.fecha_nacimiento = email, nacimiento
        if p.acepta_publicidad != bool(c.acepta_email or c.acepta_sms):
            c.acepta_email = c.acepta_sms = p.acepta_publicidad
            c.notas = (c.notas + "\n" if c.notas else "") + (
                f"Web: {'aceptó' if p.acepta_publicidad else 'retiró'} la publicidad el {ahora():%Y-%m-%d %H:%M}.")
        s.commit()
        return _perfil(c)


# --- Mis datos (RGPD) --------------------------------------------------------------------------------

@router.get("/datos")
def descargar_datos(ficha: int, tel: str = Depends(sesion), a: Asistente = Depends(get_asistente),
                    n: Nucleo = Depends(get_nucleo)) -> dict:
    """Copia de sus datos en JSON (derechos de acceso y portabilidad). Sin salud ni DNI."""
    _ficha_ok(a, tel, ficha)
    with n.sesiones() as s:
        c = _ficha_nucleo(s, n, ficha)
        citas = list(s.scalars(_consulta_citas().where(Cita.clienta_id == c.id, Cita.borrada_en_koibox.is_(False))
                               .order_by(Cita.fecha.desc())))
        bonos = list(s.scalars(_consulta_bonos().where(BonoVendido.clienta_id == c.id)))
        nombres = _nombres(s, bonos)
        hoy = date.today()
        firmas = list(s.scalars(select(FirmaConsentimiento).where(FirmaConsentimiento.clienta_id == c.id)
                                .order_by(FirmaConsentimiento.firmada)))
        return {
            "generado": ahora().isoformat(),
            "ficha": {**_perfil(c), "alta": c.fecha_alta, "fecha_ultima_cita": c.fecha_ultima_cita},
            "citas": [{"fecha": x.fecha.isoformat(), "hora": x.hora_inicio.strftime("%H:%M") if x.hora_inicio else "",
                       "titulo": x.titulo, "profesional": x.profesional.nombre if x.profesional else ""} for x in citas],
            "bonos": [{k: f[k] for k in ("nombre", "caducidad", "sesiones_restantes")}
                      for f in (_bono(b, nombres, hoy) for b in bonos)],
            "consentimientos_firmados": [{"consentimiento": f.version.plantilla.nombre, "firmado": f.firmada.isoformat(),
                                          "firmante": f.nombre_firmante} for f in firmas],
            "nota": "Los datos de salud y el DNI no se envían por la web: pídelos en el centro con tu documento de identidad.",
        }


class Solicitud(BaseModel):
    ficha: int
    tipo: str
    comentario: str = Field(default="", max_length=500)


@router.post("/solicitud-privacidad", status_code=201)
def solicitud_privacidad(p: Solicitud, request: Request, tel: str = Depends(sesion),
                         a: Asistente = Depends(get_asistente), n: Nucleo = Depends(get_nucleo)) -> dict:
    """Deja una tarea al equipo (borrar cuenta, datos de salud, limitar). Una abierta por tipo y clienta."""
    reservas._limitar("sp:" + reservas._ip(request), (10, 3600))
    if p.tipo not in TIPOS_SOLICITUD:
        raise HTTPException(400, "Solicitud no válida")
    _ficha_ok(a, tel, p.ficha)
    with n.sesiones() as s:
        c = _ficha_nucleo(s, n, p.ficha)
        titulo = f"Privacidad: {TIPOS_SOLICITUD[p.tipo]} ({c.nombre_completo}, móvil {tel})"
        abierta = s.scalar(select(Tarea).where(Tarea.clienta_id == c.id, Tarea.tipo == "privacidad_" + p.tipo,
                                               Tarea.hecha_en.is_(None)))
        if abierta is None:
            if p.comentario.strip():
                titulo += " — " + re.sub(r"\s+", " ", p.comentario.strip())
            s.add(Tarea(tipo="privacidad_" + p.tipo, titulo=titulo[:300], clienta_id=c.id))
            s.commit()
            log.info("Solicitud de privacidad %s de la ficha %s", p.tipo, p.ficha)
    return {"ok": True, "mensaje": "Hemos recibido tu solicitud. Te contestamos en un máximo de 30 días."}
