"""Conversaciones, llamadas y tareas: la bandeja unificada del equipo."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .modelos import CANALES, Clienta, Conversacion, Llamada, Mensaje, Tarea, ahora
from .sync import normalizar_movil

# El texto de privacidad de la web promete borrar los mensajes a los 90 días
DIAS_CONSERVAR_MENSAJES = 90
# Chat que OlivIA pasó al equipo: si una compañera lo abre y no contesta, vuelve a parpadear pasado este tiempo
MINUTOS_REAVISO = 30


def pide_atencion(conv: Conversacion, momento: datetime | None = None) -> bool:
    """True si el chat debe parpadear: OlivIA lo pasó al equipo y nadie lo ha abierto, o se abrió
    hace más de MINUTOS_REAVISO sin que nadie contestara."""
    if conv.pasada_al_equipo_en is None:
        return False
    if conv.pasada_vista_en is None:
        return True
    visto = conv.pasada_vista_en
    if visto.tzinfo is None:  # SQLite no guarda la zona
        visto = visto.replace(tzinfo=timezone.utc)
    return (momento or ahora()) - visto >= timedelta(minutes=MINUTOS_REAVISO)


def clientas_por_telefono(sesion: Session, telefono: str, maximo: int = 10) -> list[Clienta]:
    """Fichas activas con ese móvil (una familia puede compartir número)."""
    numero = normalizar_movil(telefono)
    if not numero:
        return []
    return list(sesion.scalars(select(Clienta).where(Clienta.movil_normalizado == numero,
                                                     Clienta.activa.is_(True), Clienta.baja_manual.is_(False),
                                                     Clienta.unida_a_id.is_(None))
                               .order_by(Clienta.ficha_leida_en.desc().nulls_last(), Clienta.id).limit(maximo)))


def clienta_por_telefono(sesion: Session, telefono: str) -> Clienta | None:
    """La ficha de ese móvil solo si es una; con varias no se adivina."""
    fichas = clientas_por_telefono(sesion, telefono, maximo=2)
    return fichas[0] if len(fichas) == 1 else None


def enlazar_clienta(sesion: Session, conv: Conversacion) -> None:
    """Une la conversación a la ficha de su teléfono. Si el número está en varias fichas, la deja
    sin ficha hasta que el equipo o la clienta (preguntada por OlivIA) diga quién es."""
    if conv.clienta_confirmada or conv.canal not in ("whatsapp", "telefono"):
        return
    clienta = clienta_por_telefono(sesion, conv.contacto)
    conv.clienta_id = clienta.id if clienta else None


def reenlazar_conversaciones(sesion: Session, clienta: Clienta) -> int:
    """Una ficha nueva (o con móvil nuevo) pasa a ser la de los chats de ese número que aún no tienen
    ficha confirmada. Con el número en varias fichas no se adivina: el chat queda como estaba."""
    numero = clienta.movil_normalizado
    if not numero or not clienta.activa or clienta.baja_manual or clienta.id is None:
        return 0
    n = 0
    for conv in sesion.scalars(select(Conversacion).where(Conversacion.canal.in_(("whatsapp", "telefono")),
                                                          Conversacion.contacto == numero,
                                                          Conversacion.clienta_confirmada.is_(False))):
        antes = conv.clienta_id
        enlazar_clienta(sesion, conv)
        n += conv.clienta_id != antes
    return n


PRIORIDAD_CANAL = {"whatsapp": 0, "instagram": 1, "telefono": 2, "web": 3}


def hermanas(sesion: Session, conv: Conversacion) -> list[Conversacion]:
    """Todas las conversaciones de la misma persona (WhatsApp, Instagram, llamadas, web), la propia incluida.
    Con ficha, son las de esa ficha; sin ficha, solo WhatsApp y llamadas del mismo número."""
    filas: dict[int, Conversacion] = {}
    compartida = bool(conv.clienta and (conv.clienta.es_anonima or conv.clienta.unida_a_id))
    if conv.clienta_id and not compartida:
        for f in sesion.scalars(select(Conversacion).where(Conversacion.clienta_id == conv.clienta_id)):
            filas[f.id] = f
    if conv.canal in ("whatsapp", "telefono"):  # el mismo número, tenga o no ficha
        for f in sesion.scalars(select(Conversacion).where(Conversacion.canal.in_(("whatsapp", "telefono")),
                                                           Conversacion.contacto == conv.contacto)):
            filas[f.id] = f
    filas = list(filas.values())
    if all(f.id != conv.id for f in filas):
        filas.append(conv)
    return filas


def principal(grupo: list[Conversacion]) -> Conversacion:
    """La conversación que da la cara al grupo: el canal en que se puede contestar, y dentro de él la más reciente."""
    return min(grupo, key=lambda c: (PRIORIDAD_CANAL.get(c.canal, 9), -c.ultimo_mensaje_en.timestamp()))


def confirmar_clienta(sesion: Session, conv: Conversacion, clienta: Clienta | None) -> None:
    conv.clienta_id = clienta.id if clienta else None
    conv.clienta_confirmada = clienta is not None


def conversacion(sesion: Session, canal: str, contacto: str, nombre: str = "") -> Conversacion:
    if canal not in CANALES:
        raise ValueError(f"Canal desconocido: {canal}")
    if canal in ("whatsapp", "telefono"):
        contacto = normalizar_movil(contacto) or contacto
    conv = sesion.scalar(select(Conversacion).where(Conversacion.canal == canal, Conversacion.contacto == contacto))
    if conv is None:
        conv = Conversacion(canal=canal, contacto=contacto, nombre_contacto=nombre)
        sesion.add(conv)
        sesion.flush()
    if nombre and not conv.nombre_contacto:
        conv.nombre_contacto = nombre
    enlazar_clienta(sesion, conv)
    return conv


def registrar_mensaje(sesion: Session, *, canal: str, contacto: str, sentido: str, autor: str, texto: str,
                      id_externo: str | None = None, nombre: str = "", cuando: datetime | None = None) -> Mensaje | None:
    """Guarda un mensaje. Devuelve None si ya estaba (mismo id_externo)."""
    if sentido not in ("entrante", "saliente") or autor not in ("clienta", "asistente", "equipo", "sistema"):
        raise ValueError("sentido o autor no válidos")
    if id_externo and sesion.scalar(select(Mensaje.id).where(Mensaje.id_externo == id_externo)):
        return None
    conv = conversacion(sesion, canal, contacto, nombre)
    cuando = cuando or ahora()
    mensaje = Mensaje(conversacion_id=conv.id, sentido=sentido, autor=autor, texto=texto,
                      id_externo=id_externo, creado=cuando)
    sesion.add(mensaje)
    conv.ultimo_mensaje_en = cuando
    if sentido == "entrante":
        conv.no_leidos += 1
        conv.estado = "abierta"
    elif autor == "equipo":
        conv.no_leidos = 0
        conv.pasada_al_equipo_en = conv.pasada_vista_en = None
    elif autor == "asistente":
        conv.no_leidos = 0  # OlivIA ya lo ha contestado
    try:
        sesion.flush()
    except IntegrityError:  # el mismo mensaje llegó dos veces a la vez
        sesion.rollback()
        return None
    return mensaje


def marcar_pasada(sesion: Session, telefono: str, cuando: datetime | None = None,
                  canal: str = "whatsapp") -> Conversacion:
    """OlivIA pasó el chat al equipo: queda abierta y parpadeando hasta que una compañera la abra."""
    conv = conversacion(sesion, canal, telefono)
    conv.pasada_al_equipo_en = cuando or ahora()
    conv.pasada_vista_en = None
    conv.estado = "abierta"
    return conv


VENTANA_INSISTE = timedelta(minutes=60)  # llamadas perdidas del mismo número que cuentan como «insiste»
VECES_INSISTE = 3


def registrar_llamada(sesion: Session, *, telefono: str, sentido: str, estado: str, duracion_seg: int = 0,
                      atendida_por: str = "", inicio: datetime | None = None,
                      id_externo: str | None = None) -> Llamada | None:
    """Guarda una llamada que avisa la centralita. Si es una perdida entrante, crea la tarea
    de devolverla (una sola por número mientras esté pendiente)."""
    if sentido not in ("entrante", "saliente") or estado not in ("atendida", "perdida"):
        raise ValueError("sentido o estado no válidos")
    if id_externo and sesion.scalar(select(Llamada.id).where(Llamada.id_externo == id_externo)):
        return None
    conv = conversacion(sesion, "telefono", telefono)
    inicio = inicio or ahora()
    llamada = Llamada(conversacion_id=conv.id, clienta_id=conv.clienta_id, telefono=conv.contacto,
                      sentido=sentido, estado=estado, duracion_seg=duracion_seg, atendida_por=atendida_por,
                      inicio=inicio, id_externo=id_externo)
    sesion.add(llamada)
    conv.ultimo_mensaje_en = inicio
    sesion.flush()
    pendiente = sesion.scalar(select(Tarea).where(Tarea.tipo == "devolver_llamada", Tarea.conversacion_id == conv.id,
                                                  Tarea.hecha_en.is_(None)))
    if sentido == "entrante" and estado == "perdida":
        conv.no_leidos += 1
        conv.estado = "abierta"
        nombre = conv.clienta.nombre_completo if conv.clienta else f"+{conv.contacto}"
        if pendiente is None:
            sesion.add(Tarea(tipo="devolver_llamada", titulo=f"Devolver llamada a {nombre}",
                             clienta_id=conv.clienta_id, conversacion_id=conv.id, llamada_id=llamada.id))
        else:
            # Si llama varias veces seguidas sin que nadie conteste, la tarea lo dice (es más urgente)
            veces = sesion.scalar(select(func.count(Llamada.id)).where(
                Llamada.telefono == conv.contacto, Llamada.sentido == "entrante", Llamada.estado == "perdida",
                Llamada.inicio >= inicio - VENTANA_INSISTE)) or 0
            if veces >= VECES_INSISTE:
                pendiente.titulo = f"Devolver llamada a {nombre} (ha llamado {veces} veces seguidas)"
    elif pendiente is not None and estado == "atendida":
        # Ya se habló con ella: la tarea de devolver la llamada queda hecha
        pendiente.hecha_en = inicio
    return llamada


def purgar_mensajes(sesion: Session, dias: int = DIAS_CONSERVAR_MENSAJES) -> int:
    limite = ahora() - timedelta(days=dias)
    resultado = sesion.execute(delete(Mensaje).where(Mensaje.creado < limite))
    return resultado.rowcount or 0


AUDIO_LLAMADA = re.compile(r" · Audio: https?://\S+")
DIAS_AUDIO_LLAMADA = 30


def purgar_audios_llamadas(sesion: Session, dias: int = DIAS_AUDIO_LLAMADA) -> int:
    """Quita el enlace al audio de las llamadas atendidas por la IA de voz con más de un mes (el texto se queda)."""
    limite = ahora() - timedelta(days=dias)
    n = 0
    for m in sesion.scalars(select(Mensaje).where(Mensaje.id_externo.like("retell:%"), Mensaje.creado < limite,
                                                  Mensaje.texto.like("% · Audio: http%"))):
        nuevo = AUDIO_LLAMADA.sub(" · Audio borrado (más de un mes)", m.texto, count=1)
        if nuevo != m.texto:
            m.texto = nuevo
            n += 1
    return n
