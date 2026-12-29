"""Endpoints de la app del equipo: entrar, gestionar usuarias y contestar desde la bandeja."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..sms import enviar_sms, sms_configurado
from .acceso import cifrar_clave, clave_correcta, emitir_pase
from .api import Quien, nucleo_actual, quien, sesion, solo_admin, permiso
from .comunicacion import clientas_por_telefono, confirmar_clienta, enlazar_clienta, hermanas, registrar_mensaje
from .permisos import AREAS, PERFILES, areas_de
from .modelos import (ROLES, AccesoDatos, Clienta, Conversacion, Llamada, Mensaje, Profesional, Tarea, Usuaria,
                      ahora)
from .nucleo import Nucleo, clave_de

log = logging.getLogger("selfie.nucleo.equipo")
router = APIRouter(prefix="/api/v1", tags=["equipo"])

# Freno a quien prueba claves: 10 fallos seguidos bloquean ese usuario 15 minutos
INTENTOS_MAX, BLOQUEO_SEG = 10, 15 * 60
_fallos: dict[str, tuple[int, float]] = {}
_cerrojo = threading.Lock()


class Entrada(BaseModel):
    usuario: str
    clave: str


class NuevaUsuaria(BaseModel):
    usuario: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9._-]+$")
    nombre: str = Field(min_length=1, max_length=80)
    clave: str | None = Field(default=None, min_length=8, max_length=200)  # sin clave: la crea ella con un SMS
    movil: str = Field(default="", max_length=20)
    rol: str = "empleada"
    profesional_id: int | None = None
    ve_datos_salud: bool = False


class CambioUsuaria(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=80)
    clave: str | None = Field(default=None, min_length=8, max_length=200)
    movil: str | None = Field(default=None, max_length=20)
    rol: str | None = None
    activa: bool | None = None
    profesional_id: int | None = None
    ve_datos_salud: bool | None = None


class Respuesta(BaseModel):
    texto: str = Field(min_length=1, max_length=4000)
    citado_id: int | None = None  # mensaje al que se responde (cita, como en WhatsApp)


def _usuaria(u: Usuaria) -> dict:
    return {"id": u.id, "usuario": u.usuario, "nombre": u.nombre, "rol": u.rol, "activa": u.activa,
            "profesional_id": u.profesional_id, "ve_datos_salud": u.ve_datos_salud, "movil": u.movil or "",
            "ultimo_acceso": u.ultimo_acceso.isoformat() if u.ultimo_acceso else None}


# --- Entrar --------------------------------------------------------------

@router.post("/acceso")
def entrar(datos: Entrada, request: Request, n: Nucleo = Depends(nucleo_actual)) -> dict:
    from .. import reservas
    ip_clave = "ac:" + reservas._ip(request)  # además del bloqueo por usuaria: 30 fallos por IP cada 15 minutos
    cola = reservas._golpes[ip_clave]
    while cola and time.monotonic() - cola[0] > 900:
        cola.popleft()
    if len(cola) >= 30:
        raise HTTPException(429, "Demasiados intentos. Espera 15 minutos.")
    if not n.api_token:
        raise HTTPException(503, "Falta NUCLEO_API_TOKEN en el servidor")
    usuario = datos.usuario.strip().lower()
    with _cerrojo:
        fallos, desde = _fallos.get(usuario, (0, 0.0))
        if fallos >= INTENTOS_MAX and time.time() - desde < BLOQUEO_SEG:
            raise HTTPException(429, "Demasiados intentos. Espera 15 minutos.")
    with n.sesiones() as s:
        u = s.scalar(select(Usuaria).where(Usuaria.usuario == usuario))
        if u is None or not u.activa or not clave_correcta(datos.clave, u.clave_hash):
            cola.append(time.monotonic())
            with _cerrojo:
                fallos, desde = _fallos.get(usuario, (0, 0.0))
                if time.time() - desde >= BLOQUEO_SEG:
                    fallos = 0
                _fallos[usuario] = (fallos + 1, time.time() if fallos == 0 else desde)
            raise HTTPException(401, "Usuario o clave incorrectos")
        with _cerrojo:
            _fallos.pop(usuario, None)
        u.ultimo_acceso = ahora()
        s.commit()
        return {"pase": emitir_pase(n.api_token, u.id), "usuaria": _usuaria(u)}


# --- Primera clave o clave olvidada: código por SMS al móvil de la cuenta -------------------

CODIGO_VALE_S, CODIGO_INTENTOS, CODIGO_ESPERA_S, CODIGO_POR_HORA = 600, 5, 45, 4
_codigos: dict[str, dict] = {}


class PedirCodigoClave(BaseModel):
    usuario: str = Field(min_length=1, max_length=60)


class NuevaClave(BaseModel):
    usuario: str = Field(min_length=1, max_length=60)
    codigo: str = Field(min_length=4, max_length=10)
    clave: str = Field(min_length=8, max_length=200)


def _hash_codigo(usuario: str, codigo: str, sal: str) -> str:
    return hashlib.sha256(f"{sal}:{usuario}:{codigo}".encode()).hexdigest()


def _movil_cuenta(texto: str) -> str:
    """Móvil de la cuenta normalizado (vacío si no se pone)."""
    if not texto.strip():
        return ""
    from ..reservas import normalizar_movil
    return normalizar_movil(texto)


@router.post("/acceso/codigo")
def pedir_codigo_clave(datos: PedirCodigoClave, request: Request, n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Manda por SMS un código de 6 cifras al móvil de la cuenta. La respuesta es la misma exista o no la cuenta,
    para no revelar quién tiene acceso."""
    from .. import reservas
    reservas._limitar("uc:" + reservas._ip(request), (10, 3600))
    usuario = datos.usuario.strip().lower()
    respuesta = {"ok": True, "vale_s": CODIGO_VALE_S}
    with n.sesiones() as s:
        u = s.scalar(select(Usuaria).where(Usuaria.usuario == usuario))
        movil = u.movil if u is not None and u.activa else ""
    if not movil:
        return respuesta
    ahora_m = time.monotonic()
    previo = _codigos.get(usuario)
    if previo and ahora_m - previo["enviado"] < CODIGO_ESPERA_S:
        raise HTTPException(429, "Espera unos segundos antes de pedir otro código")
    envios = [t for t in (previo or {}).get("envios", []) if ahora_m - t < 3600]
    if len(envios) >= CODIGO_POR_HORA:
        raise HTTPException(429, "Ya te hemos enviado varios códigos; prueba más tarde o pídeselo a administración")
    codigo = f"{secrets.randbelow(10**6):06d}"
    try:
        if not sms_configurado():
            raise RuntimeError("SMS sin configurar")
        enviar_sms(movil, f"Tu código de OlivIA es {codigo}. Caduca en {CODIGO_VALE_S // 60} minutos.")
    except Exception:  # noqa: BLE001
        log.exception("No se pudo mandar el código de clave por SMS")
        raise HTTPException(503, "No hemos podido mandar el SMS; pídele a administración que te dé una clave") from None
    sal = secrets.token_hex(8)
    _codigos[usuario] = {"hash": _hash_codigo(usuario, codigo, sal), "sal": sal, "caduca": ahora_m + CODIGO_VALE_S,
                         "fallos": 0, "enviado": ahora_m, "envios": envios + [ahora_m]}
    return respuesta


@router.post("/acceso/clave")
def crear_clave_con_codigo(datos: NuevaClave, request: Request, n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Con el código del SMS, la persona pone su propia clave y entra."""
    from .. import reservas
    if not n.api_token:
        raise HTTPException(503, "Falta NUCLEO_API_TOKEN en el servidor")
    reservas._limitar("un:" + reservas._ip(request), (30, 3600))
    usuario = datos.usuario.strip().lower()
    c = _codigos.get(usuario)
    if not c or time.monotonic() > c["caduca"]:
        raise HTTPException(400, "Pide un código por SMS primero (vale 10 minutos)")
    if c["fallos"] >= CODIGO_INTENTOS:
        _codigos.pop(usuario, None)
        raise HTTPException(400, "Demasiados intentos; pide un código nuevo")
    if not hmac.compare_digest(c["hash"], _hash_codigo(usuario, datos.codigo.strip(), c["sal"])):
        c["fallos"] += 1
        raise HTTPException(400, "El código no es correcto")
    with n.sesiones() as s:
        u = s.scalar(select(Usuaria).where(Usuaria.usuario == usuario))
        if u is None or not u.activa:
            raise HTTPException(400, "El código no es correcto")
        u.clave_hash = cifrar_clave(datos.clave)
        u.clave_cambiada_en = ahora() - timedelta(seconds=1)  # los pases anteriores dejan de valer
        u.ultimo_acceso = ahora()
        s.commit()
        _codigos.pop(usuario, None)  # de un solo uso
        with _cerrojo:
            _fallos.pop(usuario, None)
        return {"pase": emitir_pase(n.api_token, u.id), "usuaria": _usuaria(u)}


@router.get("/yo")
def yo(q: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual)) -> dict:
    profesional_id = None
    if q.usuaria_id:
        with n.sesiones() as s:
            u = s.get(Usuaria, q.usuaria_id)
            profesional_id = u.profesional_id if u else None
    return {"id": q.usuaria_id, "nombre": q.nombre, "rol": q.rol, "ve_salud": q.ve_salud,
            "permisos": sorted(AREAS) if q.rol == "admin" else sorted(areas_de(q.rol)),
            "profesional_id": profesional_id, "whatsapp_listo": n.enviar_whatsapp is not None,
            "instagram_listo": n.enviar_instagram is not None}


@router.get("/perfiles")
def perfiles(_: Quien = Depends(solo_admin)) -> dict:
    """Qué puede hacer cada perfil, para enseñarlo al crear cuentas."""
    return {"areas": AREAS, "perfiles": [{"rol": r, "nombre": d["nombre"], "areas": sorted(AREAS if r == "admin" else d["areas"])}
                                          for r, d in PERFILES.items()]}


class FotoPerfil(BaseModel):
    foto: str = Field("", max_length=300_000)  # data URL de una imagen pequeña; vacío = quitarla


FOTO_VALIDA = re.compile(r"^data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$")


@router.put("/profesionales/{profesional_id}/foto")
def poner_foto(profesional_id: int, datos: FotoPerfil, q: Quien = Depends(quien),
               s: Session = Depends(sesion)) -> dict:
    """La foto del perfil: la cambia ella misma (su cuenta lleva esa agenda) o administración."""
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "No existe")
    if q.rol != "admin":
        u = s.get(Usuaria, q.usuaria_id) if q.usuaria_id else None
        if not u or u.profesional_id != profesional_id:
            raise HTTPException(403, "Solo puedes cambiar tu propia foto")
    if datos.foto and not FOTO_VALIDA.match(datos.foto):
        raise HTTPException(400, "La foto debe ser una imagen JPEG, PNG o WebP")
    p.foto = datos.foto or None
    s.commit()
    return {"id": p.id, "foto": p.foto or ""}


class OrdenProfesionales(BaseModel):
    ids: list[int] = Field(..., max_length=200)


@router.put("/profesionales/orden")
def ordenar_profesionales(datos: OrdenProfesionales, _: Quien = Depends(solo_admin),
                          s: Session = Depends(sesion)) -> dict:
    """Orden de las columnas de la agenda para todo el centro (solo administración).
    Las que no vengan en la lista quedan detrás, por nombre."""
    vistos: set[int] = set()
    for pos, pid in enumerate(datos.ids, start=1):
        p = s.get(Profesional, pid)
        if p is None:
            raise HTTPException(404, f"No existe la profesional {pid}")
        if pid in vistos:
            raise HTTPException(400, "Una profesional aparece dos veces")
        vistos.add(pid)
        p.orden = pos
    for p in s.scalars(select(Profesional).where(Profesional.id.not_in(vistos or {0}))):
        p.orden = None
    s.commit()
    return {"ids": datos.ids}


# --- Usuarias (solo administración) ---------------------------------------

def _comprobar(s: Session, rol: str | None, profesional_id: int | None) -> None:
    if rol is not None and rol not in ROLES:
        raise HTTPException(400, f"Rol no válido: usa {', '.join(ROLES)}")
    if profesional_id is not None and s.get(Profesional, profesional_id) is None:
        raise HTTPException(400, "Esa profesional no existe")


def _comprobar_movil(texto: str) -> str:
    try:
        return _movil_cuenta(texto)
    except HTTPException as e:
        raise HTTPException(400, "El móvil no parece válido (9 cifras)") from e


@router.get("/usuarias")
def usuarias(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    return [_usuaria(u) for u in s.scalars(select(Usuaria).order_by(Usuaria.nombre))]


@router.post("/usuarias", status_code=201)
def crear_usuaria(datos: NuevaUsuaria, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    _comprobar(s, datos.rol, datos.profesional_id)
    if s.scalar(select(Usuaria.id).where(Usuaria.usuario == datos.usuario)):
        raise HTTPException(409, "Ese usuario ya existe")
    movil = _comprobar_movil(datos.movil)
    if not datos.clave and not movil:
        raise HTTPException(400, "Pon una clave o el móvil de la persona para que la cree ella con un SMS")
    # Sin clave se guarda una al azar que nadie conoce: entrará con el código del SMS
    u = Usuaria(usuario=datos.usuario, nombre=datos.nombre.strip(), rol=datos.rol, movil=movil,
                profesional_id=datos.profesional_id, clave_hash=cifrar_clave(datos.clave or secrets.token_urlsafe(32)),
                ve_datos_salud=datos.ve_datos_salud,
                clave_cambiada_en=ahora() - timedelta(seconds=1))
    s.add(u)
    s.commit()
    return _usuaria(u)


def _usuario_de(nombre: str, usados: set[str]) -> str:
    """Usuario a partir del primer nombre: minúsculas, sin tildes ni espacios; si ya existe, con número."""
    import unicodedata
    base = unicodedata.normalize("NFKD", nombre.strip().split(" ")[0] if nombre.strip() else "usuaria")
    base = re.sub(r"[^a-z0-9]", "", "".join(ch for ch in base if not unicodedata.combining(ch)).lower()) or "usuaria"
    usuario, i = base, 2
    while usuario in usados:
        usuario, i = f"{base}{i}", i + 1
    return usuario


class DesdeProfesionales(BaseModel):
    crear: bool = False  # False = solo enseña qué cuentas se crearían


@router.post("/usuarias/desde-profesionales")
def usuarias_desde_profesionales(datos: DesdeProfesionales, _: Quien = Depends(solo_admin),
                                 n: Nucleo = Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    """Una cuenta («Empleada», sin clave) por cada profesional activa que aún no tiene, con el móvil de su ficha de
    Personal para que cree ella su clave con un SMS. Con crear=False solo lista lo que haría."""
    from .modelos import PerfilPersonal
    from .personal import _datos
    ligadas = set(s.scalars(select(Usuaria.profesional_id).where(Usuaria.profesional_id.is_not(None))))
    usados = set(s.scalars(select(Usuaria.usuario)))
    salida = []
    for p in s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(Profesional.nombre)):
        if p.id in ligadas:
            continue
        perfil = s.scalar(select(PerfilPersonal).where(PerfilPersonal.profesional_id == p.id))
        movil = ""
        if perfil is not None:
            try:
                movil = _movil_cuenta(_datos(n, perfil).get("telefono", ""))
            except Exception:  # noqa: BLE001 - teléfono ilegible o sin clave de cifrado: se queda sin móvil
                movil = ""
        usuario = _usuario_de(p.nombre, usados)
        usados.add(usuario)
        salida.append({"profesional_id": p.id, "nombre": p.nombre, "usuario": usuario, "movil": movil})
        if datos.crear:
            s.add(Usuaria(usuario=usuario, nombre=p.nombre.strip(), rol="empleada", profesional_id=p.id, movil=movil,
                          clave_hash=cifrar_clave(secrets.token_urlsafe(32)),
                          clave_cambiada_en=ahora() - timedelta(seconds=1)))
    if datos.crear:
        s.commit()
    return {"creadas": datos.crear, "cuentas": salida}


@router.patch("/usuarias/{usuaria_id}")
def cambiar_usuaria(usuaria_id: int, datos: CambioUsuaria, q: Quien = Depends(solo_admin),
                    s: Session = Depends(sesion)) -> dict:
    u = s.get(Usuaria, usuaria_id)
    if u is None:
        raise HTTPException(404, "No existe")
    _comprobar(s, datos.rol, datos.profesional_id)
    if q.usuaria_id == u.id and (datos.activa is False or (datos.rol and datos.rol != "admin")):
        raise HTTPException(400, "No puedes quitarte a ti misma el acceso de administración")
    for campo in ("nombre", "rol", "activa", "profesional_id", "ve_datos_salud"):
        valor = getattr(datos, campo)
        if valor is not None:
            setattr(u, campo, valor)
    if datos.movil is not None:
        u.movil = _comprobar_movil(datos.movil)
    if datos.clave:
        u.clave_hash = cifrar_clave(datos.clave)
    if datos.clave or datos.activa is False:
        u.clave_cambiada_en = ahora()  # los pases anteriores dejan de valer
    s.commit()
    return _usuaria(u)


# --- Datos privados de la ficha ------------------------------------------------

@router.get("/clientas/{clienta_id}/privado")
def datos_privados(clienta_id: int, q: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual),
                   s: Session = Depends(sesion)) -> dict:
    """Información clínica y DNI, descifrados. Solo con permiso, y cada consulta queda registrada."""
    if not q.ve_salud:
        raise HTTPException(403, "No tienes permiso para ver los datos de salud")
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor")
    try:
        clinica = n.cifrador.descifrar(c.informacion_clinica_cifrada) if c.informacion_clinica_cifrada else None
        dni = n.cifrador.descifrar(c.dni_cifrado) if c.dni_cifrado else None
    except ValueError as e:
        raise HTTPException(500, str(e)) from e
    s.add(AccesoDatos(usuaria=q.nombre, clienta_id=c.id, que="informacion_clinica y dni"))
    s.commit()
    return {"informacion_clinica": clinica, "dni": dni, "leido_de_koibox": c.privados_leidos_en is not None}


@router.get("/clientas/{clienta_id}/dni")
def dni_de_clienta(clienta_id: int, q: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual),
                   s: Session = Depends(sesion)) -> dict:
    """El DNI, descifrado, para la ficha de la app del equipo. Cada consulta queda registrada.
    La información clínica no sale aquí: irá con los consentimientos de cada servicio."""
    c = s.get(Clienta, clienta_id)
    if c is None:
        raise HTTPException(404, "No existe")
    if not c.dni_cifrado:
        return {"dni": None}
    if n.cifrador is None:
        raise HTTPException(503, "Falta NUCLEO_CLAVE_CIFRADO en el servidor")
    try:
        dni = n.cifrador.descifrar(c.dni_cifrado)
    except ValueError as e:
        raise HTTPException(500, str(e)) from e
    s.add(AccesoDatos(usuaria=q.nombre, clienta_id=c.id, que="dni"))
    s.commit()
    return {"dni": dni}


# --- Contestar desde la bandeja --------------------------------------------

@router.post("/conversaciones/{conversacion_id}/responder", dependencies=[Depends(permiso("bandeja"))])
def responder(conversacion_id: int, datos: Respuesta, q: Quien = Depends(quien),
              n: Nucleo = Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    """Manda un WhatsApp a la clienta en nombre del equipo y pausa el asistente en ese chat.
    Solo dentro de las 24 h desde su último mensaje (regla de Meta para texto libre)."""
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    if v.canal not in ("whatsapp", "instagram"):
        raise HTTPException(400, f"Desde la app aún no se puede contestar por {v.canal}")
    ig = v.canal == "instagram"
    enviar = n.enviar_instagram if ig else n.enviar_whatsapp
    nombre_canal = "Instagram" if ig else "WhatsApp"
    if enviar is None:
        raise HTTPException(503, f"{nombre_canal} no está conectado todavía (faltan las claves de Meta)")
    ultimo = s.scalar(select(Mensaje.creado).where(Mensaje.conversacion_id == v.id, Mensaje.sentido == "entrante")
                      .order_by(Mensaje.id.desc()).limit(1))
    if ultimo is not None and ultimo.tzinfo is None:
        ultimo = ultimo.replace(tzinfo=ahora().tzinfo)
    if ultimo is None or ahora() - ultimo > timedelta(hours=24):
        raise HTTPException(409, "Han pasado más de 24 h desde su último mensaje: " + (
            "Instagram solo deja contestar dentro de ese plazo." if ig else
            "WhatsApp solo deja escribir con una plantilla aprobada."))
    texto = datos.texto.strip()
    citado = s.get(Mensaje, datos.citado_id) if datos.citado_id else None
    if citado is not None and citado.conversacion_id not in {g.id for g in hermanas(s, v)}:
        citado = None  # solo se cita un mensaje de este mismo chat
    try:
        # En WhatsApp la respuesta sale citando el mensaje original; en Instagram la cita solo se ve en OlivIA
        if citado is not None and not ig and (citado.id_externo or "").startswith("wamid."):
            wamid = enviar(v.contacto, texto, citado.id_externo)
        else:
            wamid = enviar(v.contacto, texto)
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo mandar el mensaje de %s desde la bandeja", nombre_canal)
        raise HTTPException(502, f"{nombre_canal} no aceptó el mensaje. Prueba otra vez o contesta desde el móvil.") from e
    m = registrar_mensaje(s, canal=v.canal, contacto=v.contacto, sentido="saliente", autor="equipo",
                          texto=texto, id_externo=wamid or None)
    if m is not None:
        m.usuaria = q.nombre
        if citado is not None:
            m.citado_id = citado.id
    if n.pausar_asistente:
        try:
            n.pausar_asistente(clave_de(v.canal, v.contacto))
        except Exception:  # noqa: BLE001
            log.exception("No se pudo pausar el asistente")
    s.commit()
    return {"ok": True, "mensaje_id": m.id if m else None}


# --- Menú de cada mensaje del Chat (botón derecho / pulsación larga) ---
# Meta (Cloud API) permite reaccionar y citar; NO permite borrar ni editar un mensaje ya enviado a la clienta:
# borrar y editar solo cambian lo que se ve en OlivIA.

class CambioMensaje(BaseModel):
    destacado: bool | None = None
    texto: str | None = Field(default=None, min_length=1, max_length=4000)


class Reaccion(BaseModel):
    emoji: str = Field(default="", max_length=16)  # vacío = quitar la reacción


def _mensaje_de(s: Session, mensaje_id: int) -> tuple[Mensaje, Conversacion]:
    m = s.get(Mensaje, mensaje_id)
    if m is None or m.borrado:
        raise HTTPException(404, "No existe")
    return m, s.get(Conversacion, m.conversacion_id)


@router.patch("/mensajes/{mensaje_id}", dependencies=[Depends(permiso("bandeja"))])
def cambiar_mensaje(mensaje_id: int, datos: CambioMensaje, s: Session = Depends(sesion)) -> dict:
    """Destacar o quitar la estrella; o corregir el texto de un mensaje del equipo/OlivIA (solo en OlivIA)."""
    m, _ = _mensaje_de(s, mensaje_id)
    if datos.destacado is not None:
        m.destacado = datos.destacado
    if datos.texto is not None:
        if m.sentido != "saliente" or m.autor not in ("equipo", "asistente"):
            raise HTTPException(400, "Solo se pueden editar los mensajes que ha escrito el equipo o OlivIA")
        nuevo = datos.texto.strip()
        if not nuevo:
            raise HTTPException(400, "El mensaje no puede quedar vacío")
        if nuevo != m.texto:
            m.texto = nuevo
            m.editado = True
    s.commit()
    return {"ok": True}


@router.delete("/mensajes/{mensaje_id}")
def borrar_mensaje(mensaje_id: int, s: Session = Depends(sesion), _: Quien = Depends(solo_admin)) -> dict:
    """Quita el mensaje de OlivIA (administración). Se conserva la fila sin texto para que un reenvío de Meta no lo
    vuelva a crear. En el móvil de la clienta sigue estando."""
    m, v = _mensaje_de(s, mensaje_id)
    m.borrado, m.texto, m.destacado, m.reaccion = True, "", False, ""
    s.commit()
    return {"ok": True}


@router.post("/mensajes/{mensaje_id}/reaccion", dependencies=[Depends(permiso("bandeja"))])
def reaccionar(mensaje_id: int, datos: Reaccion, n: Nucleo = Depends(nucleo_actual),
               s: Session = Depends(sesion)) -> dict:
    """Reacciona con un emoji. En WhatsApp la clienta lo ve (Meta: mensaje de menos de 30 días); si no se puede
    mandar, queda anotado solo en OlivIA y se dice."""
    m, v = _mensaje_de(s, mensaje_id)
    emoji = datos.emoji.strip()
    enviada, motivo = False, ""
    if v.canal != "whatsapp" or not (m.id_externo or "").startswith("wamid."):
        motivo = "Solo se ve en OlivIA: este mensaje no tiene identificador de WhatsApp."
    elif n.reaccionar_whatsapp is None:
        motivo = "Solo se ve en OlivIA: WhatsApp no está conectado."
    else:
        try:
            n.reaccionar_whatsapp(v.contacto, m.id_externo, emoji)
            enviada = True
        except Exception:  # noqa: BLE001
            log.exception("WhatsApp no aceptó la reacción")
            motivo = "Solo se ve en OlivIA: WhatsApp no aceptó la reacción (pasan de 30 días o el mensaje ya no existe allí)."
    m.reaccion = emoji
    s.commit()
    return {"ok": True, "enviada": enviada, "aviso": motivo}


@router.post("/conversaciones/{conversacion_id}/reabrir", dependencies=[Depends(permiso("bandeja"))])
def reabrir(conversacion_id: int, q: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual),
            s: Session = Depends(sesion)) -> dict:
    """Fuera de las 24 h: manda la plantilla de reapertura para que la clienta conteste y el chat quede abierto."""
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    if v.canal != "whatsapp":
        raise HTTPException(400, "Solo se puede reabrir un chat de WhatsApp")
    if n.reabrir_whatsapp is None:
        raise HTTPException(503, "WhatsApp no está conectado todavía (faltan las claves de Meta)")
    try:
        nombre = ((v.clienta.nombre if v.clienta else "") or v.nombre_contacto or "").strip().split(" ")[0] or "👋"
        wamid = n.reabrir_whatsapp(v.contacto, nombre)
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo mandar la plantilla de reapertura")
        raise HTTPException(502, "WhatsApp no aceptó la plantilla. ¿Está aprobada en Meta? (ver docs/plantilla-reabrir.md)") from e
    m = registrar_mensaje(s, canal=v.canal, contacto=v.contacto, sentido="saliente", autor="equipo",
                          texto=f"Hola {nombre}, te escribimos de Selfie Beauty sobre tu cita o consulta. Contéstanos por aquí y seguimos.",
                          id_externo=wamid or None)
    if m is not None:
        m.usuaria = q.nombre
    s.commit()
    return {"ok": True, "mensaje_id": m.id if m else None}


# --- OlivIA en cada conversación: ver si está en pausa, pausarla o devolverle el chat ---

class CambioAsistente(BaseModel):
    activo: bool


def _estado_asistente(n: Nucleo, v: Conversacion) -> dict:
    if v.canal not in ("whatsapp", "instagram") or n.estado_asistente is None:
        return {"disponible": False, "pausa": None, "hasta": None}
    try:
        por, hasta = n.estado_asistente(clave_de(v.canal, v.contacto))
    except Exception:  # noqa: BLE001
        log.exception("No se pudo leer el estado del asistente")
        return {"disponible": False, "pausa": None, "hasta": None}
    return {"disponible": True, "pausa": por,
            "hasta": datetime.fromtimestamp(hasta, timezone.utc).isoformat() if hasta else None}


@router.get("/conversaciones/{conversacion_id}/asistente", dependencies=[Depends(permiso("bandeja"))])
def ver_asistente(conversacion_id: int, _: Quien = Depends(quien), n: Nucleo = Depends(nucleo_actual),
                  s: Session = Depends(sesion)) -> dict:
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    return _estado_asistente(n, v)


@router.post("/conversaciones/{conversacion_id}/asistente", dependencies=[Depends(permiso("bandeja"))])
def cambiar_asistente(conversacion_id: int, datos: CambioAsistente, q: Quien = Depends(quien),
                      n: Nucleo = Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    """activo=false: el equipo se queda el chat (12 h). activo=true: OlivIA vuelve a contestar ya."""
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    if v.canal not in ("whatsapp", "instagram") or n.pausar_asistente is None or n.reanudar_asistente is None:
        raise HTTPException(503, "OlivIA no está conectada a este chat")
    (n.reanudar_asistente if datos.activo else n.pausar_asistente)(clave_de(v.canal, v.contacto))
    if datos.activo:
        v.pasada_al_equipo_en = v.pasada_vista_en = None
        s.commit()
    log.info("%s %s a OlivIA en la conversación %s", q.nombre, "devuelve el chat" if datos.activo else "pausa", v.id)
    return _estado_asistente(n, v)


@router.delete("/conversaciones/{conversacion_id}")
def borrar_conversacion(conversacion_id: int, q: Quien = Depends(solo_admin), n: Nucleo = Depends(nucleo_actual),
                        s: Session = Depends(sesion)) -> dict:
    """Solo administración. Borra la conversación de la app (mensajes y tareas ligadas) y, en WhatsApp, lo que
    OlivIA recuerda de ese número. En el móvil de la clienta los mensajes siguen estando: WhatsApp no deja
    borrarlos allí. Si la clienta vuelve a escribir, se crea una conversación nueva."""
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    asistente = False
    if v.canal in ("whatsapp", "instagram") and n.olvidar_asistente is not None:
        try:
            n.olvidar_asistente(clave_de(v.canal, v.contacto))
            asistente = True
        except Exception as e:  # noqa: BLE001
            log.exception("No se pudo borrar la memoria del asistente")
            raise HTTPException(502, "No se pudo borrar lo que OlivIA recuerda. No se ha borrado nada de la app.") from e
    mensajes = s.query(Mensaje).filter(Mensaje.conversacion_id == v.id).delete(synchronize_session=False)
    s.query(Tarea).filter(Tarea.conversacion_id == v.id).delete(synchronize_session=False)
    s.query(Llamada).filter(Llamada.conversacion_id == v.id).update({Llamada.conversacion_id: None})
    s.delete(v)
    s.commit()
    log.info("%s borra la conversación %s (%s, %d mensajes; asistente: %s)", q.nombre, conversacion_id, v.canal,
             mensajes, "olvidado" if asistente else "no aplica")
    return {"ok": True, "mensajes": mensajes, "asistente_borrado": asistente}


# --- ¿De quién es este chat? (número compartido por varias fichas) ---------------

class EleccionFicha(BaseModel):
    clienta_id: int | None = None  # None: volver al enlace automático por teléfono


def _fichas(s: Session, v: Conversacion) -> dict:
    posibles = clientas_por_telefono(s, v.contacto) if v.canal in ("whatsapp", "telefono") else []
    return {"clienta_id": v.clienta_id, "confirmada": v.clienta_confirmada,
            "posibles": [{"id": c.id, "nombre": c.etiqueta, "fecha_ultima_cita": c.fecha_ultima_cita or None}
                         for c in posibles]}


@router.get("/conversaciones/{conversacion_id}/fichas", dependencies=[Depends(permiso("bandeja"))])
def fichas_conversacion(conversacion_id: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    return _fichas(s, v)


@router.put("/conversaciones/{conversacion_id}/clienta", dependencies=[Depends(permiso("bandeja"))])
def elegir_clienta(conversacion_id: int, datos: EleccionFicha, q: Quien = Depends(quien),
                   s: Session = Depends(sesion)) -> dict:
    """El equipo dice de quién es el chat (cualquier ficha: también si escribe desde otro número)."""
    v = s.get(Conversacion, conversacion_id)
    if v is None:
        raise HTTPException(404, "No existe")
    if datos.clienta_id is None:
        v.clienta_confirmada = False
        if v.canal == "instagram":
            v.clienta_id = None  # no hay móvil con el que volver a enlazar solo
        else:
            enlazar_clienta(s, v)
    else:
        c = s.get(Clienta, datos.clienta_id)
        if c is None:
            raise HTTPException(404, "Esa ficha no existe")
        confirmar_clienta(s, v, c)
    s.commit()
    log.info("%s une la conversación %s a la ficha %s", q.nombre, v.id, v.clienta_id)
    return _fichas(s, v)


# --- Importar la exportación de clientas de Koibox (solo administración) ---------

MAX_ARCHIVO = 15 * 1024 * 1024
MAX_ARCHIVO_CITAS = 60 * 1024 * 1024


@router.post("/importar/clientas")
async def importar_clientas_archivo(archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                                    n: Nucleo = Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    """Sube el Excel o CSV que exporta Koibox. Devuelve solo cifras, nunca datos de clientas."""
    from .importar import importar_clientas, leer_tabla
    datos = await archivo.read(MAX_ARCHIVO + 1)
    if len(datos) > MAX_ARCHIVO:
        raise HTTPException(413, "El archivo pasa de 15 MB")
    try:
        filas = leer_tabla(archivo.filename or "", datos)
        resultado = importar_clientas(s, n.cifrador, filas)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo leer el archivo de clientas")
        raise HTTPException(400, "No se pudo leer el archivo. Prueba a guardarlo como .xlsx o CSV.") from e
    log.info("%s importó clientas", q.nombre)
    return resultado


@router.post("/importar/citas")
async def importar_citas_archivo(archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                                 s: Session = Depends(sesion)) -> dict:
    """Sube la exportación de la Agenda de Koibox (historial de citas). Devuelve solo cifras."""
    from .importar import importar_citas, leer_tabla
    datos = await archivo.read(MAX_ARCHIVO_CITAS + 1)
    if len(datos) > MAX_ARCHIVO_CITAS:
        raise HTTPException(413, "El archivo pasa de 60 MB: expórtalo por años")
    try:
        filas = leer_tabla(archivo.filename or "", datos, maximo=400_000)
        resultado = importar_citas(s, filas)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo leer el archivo de citas")
        raise HTTPException(400, "No se pudo leer el archivo. Prueba a guardarlo como .xlsx o CSV.") from e
    log.info("%s importó el historial de citas", q.nombre)
    return resultado


@router.post("/importar/ventas")
async def importar_ventas_archivo(archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                                  s: Session = Depends(sesion)) -> dict:
    """Sube la exportación de ventas de Koibox (hoja «General»). Devuelve solo cifras."""
    from .importar import importar_ventas, leer_tabla
    datos = await archivo.read(MAX_ARCHIVO_CITAS + 1)
    if len(datos) > MAX_ARCHIVO_CITAS:
        raise HTTPException(413, "El archivo pasa de 60 MB: expórtalo por años")
    try:
        filas = leer_tabla(archivo.filename or "", datos, maximo=400_000)
        resultado = importar_ventas(s, filas)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo leer el archivo de ventas")
        raise HTTPException(400, "No se pudo leer el archivo. Sube el Excel tal cual lo da Koibox.") from e
    log.info("%s importó ventas", q.nombre)
    return resultado


# --- Copia completa de Koibox en JSON (clientas → citas → ventas) -------------------
MAX_ARCHIVO_JSON = 600 * 1024 * 1024
_importando = threading.Lock()


def _importar_json_en_segundo_plano(n: Nucleo, tipo: str, ruta: str, quien_importa: str) -> None:
    import os

    from .importar_json import ImportadorJSON
    from .modelos import Sincronizacion
    with n.sesiones() as s:
        registro = Sincronizacion(tipo=f"json_{tipo}", resumen={"leidos": 0})
        s.add(registro)
        s.commit()
        rid = registro.id

    def avance(i: int) -> None:
        with n.sesiones() as s2:
            r = s2.get(Sincronizacion, rid)
            r.resumen, r.elementos = {"leidos": i}, i
            s2.commit()
    try:
        with open(ruta, "rb") as f:
            resultado = ImportadorJSON(n.sesiones, n.cifrador, avance).importar(tipo, f)
        with n.sesiones() as s:
            r = s.get(Sincronizacion, rid)
            r.ok, r.resumen, r.fin = True, resultado, ahora()
            r.elementos = resultado.get("leidas", resultado.get("leidos", 0))
            s.commit()
        log.info("%s importó la copia JSON de %s: %s", quien_importa, tipo, resultado)
    except Exception as e:  # noqa: BLE001
        log.exception("Falló la importación JSON de %s", tipo)
        with n.sesiones() as s:
            r = s.get(Sincronizacion, rid)
            r.error, r.fin = f"{type(e).__name__}: {e}"[:500], ahora()
            s.commit()
    finally:
        os.unlink(ruta)
        _importando.release()


@router.post("/importar/koibox-json/{tipo}")
async def importar_json(tipo: str, archivo: UploadFile = File(...), q: Quien = Depends(solo_admin),
                        n: Nucleo = Depends(nucleo_actual)) -> dict:
    """Sube un JSON de la copia completa de Koibox. Se importa en segundo plano; el avance se ve en
    GET /importar/koibox-json. Orden: clientas, luego citas, luego ventas."""
    import shutil
    import tempfile

    from .importar_json import TIPOS
    if tipo not in TIPOS:
        raise HTTPException(404, "Tipo desconocido: clientas, citas o ventas")
    if not _importando.acquire(blocking=False):
        raise HTTPException(409, "Ya hay una importación en marcha: espera a que termine")
    try:
        tmp = tempfile.NamedTemporaryFile(prefix=f"koibox-{tipo}-", suffix=".json", delete=False)
        with tmp:
            total = 0
            while bloque := await archivo.read(4 * 1024 * 1024):
                total += len(bloque)
                if total > MAX_ARCHIVO_JSON:
                    raise HTTPException(413, "El archivo pasa de 600 MB")
                tmp.write(bloque)
    except BaseException:
        _importando.release()
        try:
            import os
            os.unlink(tmp.name)
        except Exception:  # noqa: BLE001
            pass
        raise
    hilo = threading.Thread(target=_importar_json_en_segundo_plano, args=(n, tipo, tmp.name, q.nombre), daemon=True)
    hilo.start()
    log.info("%s sube la copia JSON de %s (%d MB)", q.nombre, tipo, total // (1024 * 1024))
    return {"ok": True, "tipo": tipo, "mb": round(total / 1024 / 1024, 1)}


@router.get("/importar/koibox-json")
def estado_importar_json(_: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> list[dict]:
    """Últimas importaciones JSON: solo cifras."""
    from .modelos import Sincronizacion
    filas = s.scalars(select(Sincronizacion).where(Sincronizacion.tipo.like("json_%"))
                      .order_by(Sincronizacion.id.desc()).limit(10))
    return [{"tipo": f.tipo[5:], "inicio": f.inicio.isoformat(), "fin": f.fin.isoformat() if f.fin else None,
             "ok": f.ok, "error": f.error, "resumen": f.resumen} for f in filas]


@router.get("/importar/plantilla/{tipo}")
def plantilla(tipo: str) -> Response:
    """Excel vacío con las columnas de cada importador (sin datos: no pide cuenta)."""
    from .importar import PLANTILLAS, plantilla_xlsx
    if tipo not in PLANTILLAS:
        raise HTTPException(404, "No existe")
    return Response(plantilla_xlsx(tipo),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="plantilla-{tipo}-olivia.xlsx"'})
