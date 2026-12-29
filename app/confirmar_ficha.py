"""Ficha creada durante una llamada: sus datos se mandan al WhatsApp de la clienta para que los confirme o corrija.

Se considera «creada en una llamada» la ficha que se dio de alta hace poco (VENTANA_ALTA_H) con un móvil del que hay una
llamada atendida (o saliente) de la centralita en las horas anteriores a su alta. Cada ficha se avisa una sola vez
(tabla confirmar_ficha del asistente). La clienta contesta por WhatsApp y OlivIA aplica lo que diga (herramienta
corregir_ficha, solo mientras la confirmación sigue abierta).

Fuera de las 24 h de WhatsApp solo se puede iniciar el chat con una plantilla aprobada por Meta: FICHA_PLANTILLA
(ver docs/plantilla-ficha.md). Sin plantilla se intenta como texto normal, que solo llega si ella escribió hace menos
de 24 h. FICHA_CONFIRMAR_ACTIVO=no lo apaga.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta

from sqlalchemy import select

from .nucleo.modelos import Clienta, Llamada, ahora

log = logging.getLogger("selfie.confirmar_ficha")
VENTANA_ALTA_H = 12      # solo fichas dadas de alta en las últimas horas (no se avisa a las antiguas al desplegar)
HORAS_LLAMADA_ANTES = 6  # la llamada pudo ser hasta estas horas antes del alta
MINUTOS_LLAMADA_DESPUES = 60


def _fecha(c: Clienta) -> str:
    return c.fecha_nacimiento.strftime("%d/%m/%Y") if c.fecha_nacimiento else "sin indicar"


def datos_ficha(c: Clienta) -> list[tuple[str, str]]:
    return [("👤 Nombre", c.nombre_completo or "sin indicar"), ("📱 Móvil", c.movil or "sin indicar"),
            ("✉️ Correo", c.email or "sin indicar"), ("🎂 Nacimiento", _fecha(c))]


def texto_confirmacion(c: Clienta) -> str:
    pila = (c.nombre or "").strip()
    lineas = "\n".join(f"{k}: *{v}*" for k, v in datos_ficha(c))
    return (f"¡Hola{', ' + pila if pila else ''}! 👋 Soy OlivIA, de Selfie Beauty. Tras tu llamada te hemos abierto ficha "
            f"con estos datos:\n{lineas}\n\n¿Está todo bien? Si algo no es correcto, escríbeme el dato bueno y lo "
            "corrijo ✏️")


def parametros_plantilla(c: Clienta) -> list[str]:
    """Las variables de una plantilla no admiten saltos de línea: los datos van en una sola línea."""
    return [(c.nombre or "").strip() or "hola", " · ".join(f"{k.split(' ', 1)[1]}: {v}" for k, v in datos_ficha(c))]


def pendientes(sesion, desde: datetime | None = None) -> list[Clienta]:
    """Fichas recientes con una llamada del mismo móvil justo antes de abrirse."""
    desde = desde or ahora() - timedelta(hours=VENTANA_ALTA_H)
    salida = []
    for c in sesion.scalars(select(Clienta).where(
            Clienta.creado >= desde, Clienta.movil_normalizado != "", Clienta.activa.is_(True),
            Clienta.baja_manual.is_(False), Clienta.es_anonima.is_(False), Clienta.unida_a_id.is_(None))
            .order_by(Clienta.id)):
        alta = c.creado if c.creado.tzinfo else c.creado.replace(tzinfo=ahora().tzinfo)
        llamada = sesion.scalar(select(Llamada.id).where(
            Llamada.telefono == c.movil_normalizado,
            Llamada.inicio >= alta - timedelta(hours=HORAS_LLAMADA_ANTES),
            Llamada.inicio <= alta + timedelta(minutes=MINUTOS_LLAMADA_DESPUES),
            (Llamada.estado == "atendida") | (Llamada.sentido == "saliente")).limit(1))
        if llamada is not None:
            salida.append(c)
    return salida


def ciclo(n, store, wa, plantilla: str | None = None) -> int:
    """Manda la confirmación de las fichas que toquen. Devuelve cuántas. Nunca lanza."""
    from .whatsapp import envios_automaticos
    if not envios_automaticos():
        return 0
    if os.environ.get("FICHA_CONFIRMAR_ACTIVO", "si").strip().lower() == "no":
        return 0
    plantilla = os.environ.get("FICHA_PLANTILLA", "").strip() if plantilla is None else plantilla
    enviadas = 0
    try:
        with n.sesiones() as s:
            for c in pendientes(s):
                ident = n._id_clienta(c)
                if not ident or store.confirmacion_enviada(ident):
                    continue
                telefono = c.movil_normalizado
                try:
                    if plantilla:
                        wa.enviar_plantilla(telefono, plantilla, parametros_plantilla(c))
                        texto = texto_confirmacion(c)
                    else:
                        texto = texto_confirmacion(c)
                        wa.enviar_texto(telefono, texto)
                except Exception:  # noqa: BLE001 - se reintenta en la siguiente vuelta, sin duplicar si llegó
                    log.exception("No se pudo mandar la confirmación de ficha a %s", telefono)
                    continue
                store.marcar_confirmacion(ident, telefono)
                n.registrar_whatsapp(telefono=telefono, sentido="saliente", autor="asistente", texto=texto)
                enviadas += 1
    except Exception:  # noqa: BLE001
        log.exception("Falló el repaso de fichas por confirmar")
    return enviadas
