"""Avisos por WhatsApp cuando la clienta no asiste a su cita o la anula con menos de 24 h de antelación.

Dos textos fijos de david (no los redacta la IA), que terminan preguntando si quiere otra cita; si contesta, OlivIA
sigue la conversación normal de reserva (ver Asistente._nota_aviso_cita).

- «falta»: la cita está en un estado «No asistió» y han pasado HORAS_FALTA h desde su hora de inicio (david, 2026-12-28:
  «a las 4 horas de no asistir»). Si las 4 h caen después de las 21:00 sale a las 21:00; de noche no se manda (lo marcado tarde sale a las 9:00).
- «tardia»: la cita está en estado «Anulada», todavía no ha empezado y faltan menos de HORAS_AVISO h. Se detecta en el
  repaso (cada pocos minutos), venga la anulación de donde venga (app del equipo, WhatsApp, web o Koibox).

Se mira el estado de la copia del núcleo, así que no hay que tocar cada sitio donde se cambia una cita. Cada aviso
sale una sola vez por clienta y día (las citas partidas no mandan varios). Al activarlo por primera vez se
descartan, sin avisar, las citas que ya estaban en esos estados. Dentro de las 24 h desde el último mensaje de la
clienta va como texto; fuera hace falta plantilla aprobada por Meta (docs/plantilla-avisos-cita.md).
AVISOS_CITA_ACTIVO=no lo apaga.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .nucleo.modelos import Cita, Clienta, Conversacion, EstadoCita, Mensaje, ahora

log = logging.getLogger("selfie.avisos_cita")
TZ = ZoneInfo("Europe/Madrid")
HORAS_AVISO = 24
HORAS_FALTA = 4          # david: el aviso de falta sale 4 h después de la hora de la cita
HORA_TOPE = 21           # si las 4 h caen más tarde, sale a las 21:00 (david, 2026-12-28)
HORA_DESDE, HORA_HASTA = 9, 22  # no se escribe de noche (a las 21:00 queda una hora de margen)
DIAS_FALTA = 2  # solo citas de hoy o de los dos días anteriores (el equipo marca «No asistió» el mismo día o al siguiente)
ES_FALTA = re.compile(r"no\s*asist|no\s*acud|no\s*vino|no\s*se\s*present", re.I)
ES_ANULADA = re.compile(r"anulad", re.I)

TEXTO_FALTA = (
    "Esperamos que te encuentres bien. Notamos que no asististe a tu cita programada con nosotros. Entendemos que "
    "pueden surgir imprevistos, sin embargo, cuando no se asiste a una cita sin previo aviso, no podemos ofrecer ese "
    "espacio a otros clientes que también desean atención. Esto puede afectar la calidad de nuestro servicio y tener "
    "un *impacto económico* en nuestro centro.\n\n"
    "Te agradeceríamos que, en el futuro, si necesitas *cancelar o reprogramar tu cita*, lo hagas con al menos "
    "*24 horas de anticipación*. Esto nos ayudará a seguir brindando la mejor atención posible a todos nuestros "
    "clientes.\n\n"
    "Gracias por tu comprensión y esperamos poder atenderte en otra ocasión. _¿Te gustaría reprogramar tu cita?_\n\n"
    "Si en el futuro vuelve a ocurrir, tendrás que *pagar el servicio por adelantado* para poder reservar. Puedes "
    "consultar nuestra política de cancelaciones aquí: {enlace}\n\n"
    "Saludos cordiales.")

TEXTO_TARDIA = (
    "Entendemos que pueden surgir cambios de última hora y *agradecemos que nos lo hayas comunicado*.\n\n"
    "Queremos recordarte que las *cancelaciones realizadas con poca antelación dificultan la reorganización de "
    "nuestra agenda* y pueden impedir que otros clientes aprovechen ese horario disponible.\n\n"
    "Por ello, te agradeceríamos que, siempre que sea posible, las *cancelaciones o cambios de cita* se realicen con "
    "al *menos 24 horas de antelación*. De esta forma, podremos seguir ofreciendo un servicio de calidad y una mejor "
    "organización para todos nuestros clientes.\n\n"
    "Gracias por tu comprensión. Si lo deseas, estaremos encantados de ayudarte a programar una nueva cita en el "
    "momento que mejor te convenga.\n"
    "_¿Te gustaría reservar una nueva fecha?_\n\n"
    "Si en el futuro vuelve a ocurrir, tendrás que *pagar el servicio por adelantado* para poder reservar. Puedes "
    "consultar nuestra política de cancelaciones aquí: {enlace}\n\n"
    "Saludos cordiales.")

TEXTOS = {"falta": TEXTO_FALTA, "tardia": TEXTO_TARDIA}  # llevan {enlace}: la política de cancelaciones


def enlace_politica() -> str:
    from .url_publica import url_publica
    return url_publica() + "/condiciones-pago"

PLANTILLAS = {"falta": ("AVISO_FALTA_PLANTILLA", "aviso_falta_cita"),
              "tardia": ("AVISO_ANULACION_PLANTILLA", "aviso_anulacion_tardia")}
# Versión con botón URL «Política de cancelaciones» (sin variable): se prueba primero; si Meta aún no la ha aprobado
# (o falla), se manda la plantilla vieja con el enlace en el texto, que sigue funcionando.
PLANTILLAS_BOTON = {"falta": ("AVISO_FALTA_PLANTILLA_BOTON", "aviso_falta_cita_boton"),
                    "tardia": ("AVISO_ANULACION_PLANTILLA_BOTON", "aviso_anulacion_tardia_boton")}
TEXTO_BOTON = "Puedes consultar nuestra política de cancelaciones en el botón de abajo."
TEXTO_BOTON_ETIQUETA = "Política de cancelaciones"


def texto_plantilla_boton(tipo: str) -> str:
    """Cuerpo de la plantilla nueva: el mismo texto, pero la política va en el botón y no como enlace."""
    return TEXTOS[tipo].replace("Puedes consultar nuestra política de cancelaciones aquí: {enlace}", TEXTO_BOTON)


def definicion_plantilla_boton(tipo: str) -> dict:
    """Cuerpo para crear la plantilla en Meta (POST /{waba}/message_templates)."""
    return {
        "name": PLANTILLAS_BOTON[tipo][1], "language": "es", "category": "UTILITY",
        "components": [
            {"type": "BODY", "text": texto_plantilla_boton(tipo)},
            {"type": "BUTTONS", "buttons": [
                {"type": "URL", "text": TEXTO_BOTON_ETIQUETA, "url": enlace_politica()}]},
        ]}


def _inicio(c: Cita) -> datetime | None:
    if c.hora_inicio is None:
        return None
    return datetime.combine(c.fecha, c.hora_inicio, tzinfo=TZ)


def candidatas(sesion, ahora_: datetime | None = None) -> list[tuple[str, Cita, Clienta]]:
    """[(tipo, cita, clienta)] de las citas que piden aviso ahora, una por clienta, día y tipo."""
    ahora_ = ahora_ or datetime.now(TZ)
    hoy = ahora_.date()
    filas = sesion.execute(
        select(Cita, EstadoCita.nombre, Clienta).join(EstadoCita, Cita.estado_id == EstadoCita.id)
        .join(Clienta, Cita.clienta_id == Clienta.id)
        .where(Cita.fecha >= hoy - timedelta(days=DIAS_FALTA), Cita.fecha <= hoy + timedelta(days=1),
               Cita.bloqueo.is_(False), Cita.borrada_en_koibox.is_(False), Clienta.activa.is_(True),
               Clienta.baja_manual.is_(False), Clienta.es_anonima.is_(False), Clienta.unida_a_id.is_(None),
               Clienta.movil_normalizado != "")
        .order_by(Cita.fecha, Cita.hora_inicio, Cita.id)).all()
    vistas, salida = set(), []
    for cita, estado, clienta in filas:
        inicio = _inicio(cita)
        if inicio is None:
            continue
        if ES_FALTA.search(estado or "") and ahora_ >= min(
                inicio + timedelta(hours=HORAS_FALTA),
                datetime.combine(cita.fecha, time(HORA_TOPE), tzinfo=TZ)) and HORA_DESDE <= ahora_.hour < HORA_HASTA:
            tipo = "falta"
        elif ES_ANULADA.search(estado or "") and ahora_ < inicio <= ahora_ + timedelta(hours=HORAS_AVISO):
            tipo = "tardia"
        else:
            continue
        clave = f"{tipo}:{clienta.id}:{cita.fecha.isoformat()}"
        if clave in vistas:
            continue
        vistas.add(clave)
        salida.append((clave, tipo, cita, clienta))
    return [(clave, tipo, clienta) for clave, tipo, _, clienta in salida]


def _dentro_de_24h(sesion, telefono: str) -> bool:
    ultimo = sesion.scalar(
        select(Mensaje.creado).join(Conversacion, Mensaje.conversacion_id == Conversacion.id)
        .where(Conversacion.canal == "whatsapp", Conversacion.contacto == telefono, Mensaje.sentido == "entrante")
        .order_by(Mensaje.id.desc()).limit(1))
    if ultimo is None:
        return False
    if ultimo.tzinfo is None:
        ultimo = ultimo.replace(tzinfo=ahora().tzinfo)
    return ahora() - ultimo < timedelta(hours=24)


def _enviar_plantilla(wa, telefono: str, tipo: str, enlace: str) -> None:
    """Plantilla con botón si ya está aprobada; si no, la de siempre con el enlace como variable."""
    if os.environ.get("AVISOS_BOTON", "si").strip().lower() != "no":
        variable, por_defecto = PLANTILLAS_BOTON[tipo]
        try:
            wa.enviar_plantilla(telefono, os.environ.get(variable, "").strip() or por_defecto, [])
            return
        except Exception:  # noqa: BLE001 - sin aprobar aún (o fallo): se usa la vieja
            log.info("Plantilla con botón no disponible para %s; se usa la vieja", tipo)
    variable, por_defecto = PLANTILLAS[tipo]
    wa.enviar_plantilla(telefono, os.environ.get(variable, "").strip() or por_defecto, [enlace])


def ciclo(n, store, wa) -> int:
    """Manda los avisos que toquen. Devuelve cuántos. Nunca lanza."""
    from .whatsapp import envios_automaticos
    if not envios_automaticos():
        return 0
    if os.environ.get("AVISOS_CITA_ACTIVO", "si").strip().lower() == "no":
        return 0
    enviados = 0
    try:
        primera = not store.hay_avisos_cita()
        with n.sesiones() as s:
            for clave, tipo, clienta in candidatas(s):
                if store.aviso_cita_hecho(clave):
                    continue
                telefono = clienta.movil_normalizado
                if primera:  # al activarlo no se avisa de lo que ya estaba así
                    store.marcar_aviso_cita(clave, tipo, telefono, enviado=False)
                    continue
                enlace = enlace_politica()
                texto = TEXTOS[tipo].replace("{enlace}", enlace)
                try:
                    if _dentro_de_24h(s, telefono):
                        wa.enviar_texto(telefono, texto)
                    else:
                        _enviar_plantilla(wa, telefono, tipo, enlace)
                except Exception:  # noqa: BLE001 - se reintenta en la siguiente vuelta mientras siga vigente
                    log.exception("No se pudo mandar el aviso %s a %s", tipo, telefono)
                    continue
                store.marcar_aviso_cita(clave, tipo, telefono)
                n.registrar_whatsapp(telefono=telefono, sentido="saliente", autor="asistente", texto=texto)
                enviados += 1
        if primera and not store.hay_avisos_cita():
            store.marcar_aviso_cita("base", "base", enviado=False)  # sin nada que descartar: ya está activado
    except Exception:  # noqa: BLE001
        log.exception("Falló el repaso de avisos por faltas y anulaciones")
    return enviados
