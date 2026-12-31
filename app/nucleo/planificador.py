"""Tareas periódicas del núcleo, dentro del propio servidor (sin cron aparte).

- Cada 15 minutos: repaso corto de citas (hoy a 14 días), si SYNC_KOIBOX=si.
- Cada noche a las 03:30: repaso largo (catálogo, horarios, bloqueos y citas de
  -30 a +120 días), si SYNC_KOIBOX=si; y borrado de mensajes de más de 90 días.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .comunicacion import purgar_audios_llamadas, purgar_mensajes
from .modelos import Sincronizacion, ahora
from .nucleo import Nucleo

log = logging.getLogger("selfie.nucleo.planificador")
MINUTOS_REPASO_CORTO = 15
HORA_REPASO_LARGO = (3, 30)


def proxima_noche(ahora: datetime) -> datetime:
    h, m = HORA_REPASO_LARGO
    objetivo = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    return objetivo if objetivo > ahora else objetivo + timedelta(days=1)


def tareas_nocturnas(nucleo: Nucleo) -> None:
    with nucleo.sesiones() as sesion:
        borrados = purgar_mensajes(sesion)
        audios = purgar_audios_llamadas(sesion)
        sesion.commit()
    log.info("Mensajes de más de 90 días borrados: %s; audios de llamadas de más de un mes quitados: %s",
             borrados, audios)
    if nucleo.sync_activo and nucleo.sync:
        nucleo.sync.repaso_largo()


def copia_larga_reciente(nucleo: Nucleo, horas: int = 20) -> bool:
    """True si ya hubo una copia larga buena hace poco (así un despliegue no la repite)."""
    with nucleo.sesiones() as sesion:
        ultima = sesion.scalar(select(Sincronizacion.inicio).where(Sincronizacion.tipo == "catalogo",
                                                                    Sincronizacion.ok.is_(True))
                               .order_by(Sincronizacion.id.desc()).limit(1))
    if ultima is None:
        return False
    if ultima.tzinfo is None:  # SQLite devuelve las fechas sin zona
        ultima = ultima.replace(tzinfo=ahora().tzinfo)
    return ahora() - ultima < timedelta(hours=horas)


def revision_notas_hecha(nucleo: Nucleo) -> bool:
    with nucleo.sesiones() as sesion:
        return sesion.scalar(select(Sincronizacion.id).where(Sincronizacion.tipo == "revision_notas",
                                                             Sincronizacion.ok.is_(True)).limit(1)) is not None


async def bucle(nucleo: Nucleo, zona: str = "Europe/Madrid") -> None:
    tz = ZoneInfo(zona)
    noche = proxima_noche(datetime.now(tz))
    if nucleo.sync_activo and nucleo.sync and not await asyncio.to_thread(copia_larga_reciente, nucleo):
        # Primera vez (o tras mucho sin copiar): copia larga al arrancar, sin esperar a la noche
        noche = datetime.now(tz)
    revisar = completar = True
    while True:
        try:
            if revisar and nucleo.sync_activo and nucleo.sync and not await asyncio.to_thread(
                    revision_notas_hecha, nucleo):
                # Una sola vez: cifras de cuántas fichas tienen datos de salud (ver sync.revisar_notas)
                revisar = False  # si falla, no se repite en cada vuelta
                revisar = await asyncio.to_thread(nucleo.sync.revisar_notas) is None
            if completar and nucleo.sync_activo and nucleo.sync:
                # Una vez por arranque: fichas copiadas antes de poner la clave de cifrado
                completar = False
                await asyncio.to_thread(nucleo.sync.completar_privados)
            if datetime.now(tz) >= noche:
                await asyncio.to_thread(tareas_nocturnas, nucleo)
                noche = proxima_noche(datetime.now(tz))
            elif nucleo.sync_activo and nucleo.sync:
                await asyncio.to_thread(nucleo.sync.repaso_corto)
            from .copias import hacer_copia, toca_copia  # copia diaria cifrada a Dropbox (COPIAS_DROPBOX=si)
            if datetime.now(tz).hour >= 2 and await asyncio.to_thread(toca_copia, nucleo):
                # Tras las 2 de la mañana y sin copia buena en 25 h (también recupera una noche con el servidor caído)
                await asyncio.to_thread(hacer_copia, nucleo)
            from .dropbox import ciclo_en_segundo_plano  # carpetas de Dropbox: entrada → Buzón y Buzón → salida
            await asyncio.to_thread(ciclo_en_segundo_plano, nucleo)
            from .hoja_facturas import ciclo_en_segundo_plano as hoja_facturas  # hoja de la gestoría: facturas confirmadas
            await asyncio.to_thread(hoja_facturas, nucleo)
            from .llamadas_ia import ciclo_en_segundo_plano as resumenes_llamadas  # transcripción y resumen de llamadas
            await asyncio.to_thread(resumenes_llamadas, nucleo)
            if getattr(nucleo, "ciclo_fichas_por_llamada", None):  # fichas abiertas en una llamada → WhatsApp
                await asyncio.to_thread(nucleo.ciclo_fichas_por_llamada)
        except Exception:  # noqa: BLE001 - se registra y se reintenta en la siguiente vuelta
            log.exception("Falló una tarea periódica del núcleo")
        await asyncio.sleep(MINUTOS_REPASO_CORTO * 60)


MINUTOS_GOOGLE_CONTACTOS = 5


async def bucle_google_contactos(nucleo: Nucleo) -> None:
    """Clientas → Google Contactos en su propio bucle: el repaso de Koibox puede tardar casi una hora y retrasaba las pasadas."""
    from .google_contactos import ciclo_en_segundo_plano
    while True:
        try:
            await asyncio.to_thread(ciclo_en_segundo_plano, nucleo)
        except Exception:  # noqa: BLE001
            log.exception("Falló la pasada de Google Contactos")
        await asyncio.sleep(MINUTOS_GOOGLE_CONTACTOS * 60)


MINUTOS_AVISOS_CITA = 5


async def bucle_avisos_cita(nucleo: Nucleo) -> None:
    """Avisos por faltas y anulaciones tardías en su propio bucle (el repaso largo de Koibox retrasaría el aviso)."""
    while True:
        try:
            if getattr(nucleo, "ciclo_avisos_cita", None):
                await asyncio.to_thread(nucleo.ciclo_avisos_cita)
            from .senal_cita import liberar_vencidas
            await asyncio.to_thread(liberar_vencidas, nucleo)  # citas con señal sin pagar a tiempo
        except Exception:  # noqa: BLE001
            log.exception("Falló el repaso de avisos de citas")
        await asyncio.sleep(MINUTOS_AVISOS_CITA * 60)
