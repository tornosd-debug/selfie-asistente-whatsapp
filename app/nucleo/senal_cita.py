"""Señal de una cita por enlace de pago (david, 2026-12-31): al reservar un servicio de más de 50 min se crea un enlace
Redsys por el 50 % y la cita queda «Pendiente de pago» con el hueco guardado SENAL_RETENCION_MIN minutos (30 por
defecto). Si se paga, la cita vuelve a «Pendiente» (confirmada); si no, pasa a «Perdida (señal sin pagar)», el hueco
queda libre y el enlace caduca. Ese estado NO es «Anulada», para que no salga el aviso de anulación tardía.

El camino automático (al reservar) solo funciona con COBRO_CLIENTAS=si. El manual (botón en la cita y en el Chat)
lo usa el equipo cuando quiere y no depende de ese interruptor.
"""

from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from . import condiciones_pago
from .modelos import Cita, EstadoCita, PagoRedsys

log = logging.getLogger("selfie.senal_cita")

ESTADO_PENDIENTE_PAGO = "Pendiente de pago"
ESTADO_LIBERADA = "Perdida (señal sin pagar)"
ESTADO_NORMAL = "Pendiente"


def retencion_min() -> int:
    try:
        return min(24 * 60, max(5, int(os.environ.get("SENAL_RETENCION_MIN", "30"))))
    except ValueError:
        return 30


def _estado(s, nombre: str) -> EstadoCita:
    e = s.scalar(select(EstadoCita).where(func.lower(EstadoCita.nombre) == nombre.lower()).limit(1))
    if e is None:
        e = EstadoCita(nombre=nombre)
        s.add(e)
        s.flush()
    return e


def senal_cent_de_cita(cita: Cita, descuento_pct: int = 0) -> int:
    """Suma de la señal de cada servicio de la cita que pasa de la duración mínima (sobre el precio ya rebajado)."""
    total = 0
    for sv in cita.servicios:
        cent = condiciones_pago.senal_cent(sv.precio or 0, sv.duracion_min or 0)
        total += cent
    if descuento_pct:
        total = round(total * (100 - descuento_pct) / 100)
    return total


def _nuevo_pago(s, cfg, *, cent: int, concepto: str, clienta_id, cita_id: int | None, libera_en, creado_por: str) -> PagoRedsys:
    p = PagoRedsys(token=secrets.token_urlsafe(24), pedido=f"tmp{secrets.token_hex(4)}"[:12], importe_cent=cent,
                   concepto=concepto[:120], tipo="senal", clienta_id=clienta_id, entorno=cfg.entorno,
                   creado_por=creado_por, cita_id=cita_id, libera_en=libera_en)
    s.add(p)
    s.flush()
    p.pedido = f"{p.id:012d}"
    return p


def crear_senal(s, cfg, cita_id: int, *, retener: bool, creado_por: str, importe_cent: int | None = None,
                descuento_pct: int = 0, concepto: str | None = None) -> PagoRedsys | None:
    """Crea el pago de señal de una cita de OlivIA. Con `retener`, la cita pasa a «Pendiente de pago» y se libera sola
    pasado el plazo. None si la cita no existe o no lleva señal (y no se dio importe). No hace commit."""
    cita = s.get(Cita, cita_id)
    if cita is None or cita.bloqueo:
        return None
    cent = importe_cent if importe_cent else senal_cent_de_cita(cita, descuento_pct)
    if cent <= 0:
        return None
    libera = datetime.now(timezone.utc) + timedelta(minutes=retencion_min()) if retener else None
    texto = concepto or f"Señal cita {cita.fecha.strftime('%d/%m')} {cita.hora_inicio.strftime('%H:%M') if cita.hora_inicio else ''}: {cita.titulo or ''}".strip()
    p = _nuevo_pago(s, cfg, cent=cent, concepto=texto, clienta_id=cita.clienta_id, cita_id=cita.id,
                    libera_en=libera, creado_por=creado_por)
    if retener:
        cita.estado_id = _estado(s, ESTADO_PENDIENTE_PAGO).id
    return p


def crear_senal_automatica(n, cita_id, *, descuento_pct: int = 0) -> tuple[str, int] | None:
    """Al reservar: (enlace, minutos de retención) o None. Solo con el TPV listo y COBRO_CLIENTAS=si. Nunca lanza."""
    try:
        from .redsys import Config
        cfg = Config()
        if not (cfg.lista and cfg.cobro_clientas and cita_id):
            return None
        with n.sesiones() as s:
            p = crear_senal(s, cfg, int(cita_id), retener=True, creado_por="OlivIA (señal automática)",
                            descuento_pct=descuento_pct)
            if p is None:
                return None
            s.commit()
            return f"{cfg.url_publica}/pagar/{p.token}", retencion_min()
    except Exception:  # noqa: BLE001 - nunca debe estropear una reserva ya hecha
        log.exception("No se pudo crear la señal de la cita %s", cita_id)
        return None


def texto_senal(enlace: str, minutos: int, importe: str = "") -> str:
    return ("\n\n💳 Para confirmar esta cita hace falta una señal" + (f" de {importe}" if importe else "") +
            f" (el 50 %). Te guardamos el hueco {minutos} minutos: paga aquí y queda confirmada. "
            f"Pasado ese tiempo el hueco se libera.\n{enlace}")


def al_pagar(s, p: PagoRedsys) -> None:
    """Pago de señal cobrado: la cita deja de estar «Pendiente de pago»."""
    if p.tipo != "senal" or not p.cita_id:
        return
    cita = s.get(Cita, p.cita_id)
    if cita is None or cita.estado is None or cita.estado.nombre != ESTADO_PENDIENTE_PAGO:
        if cita is not None and cita.estado is not None and cita.estado.nombre == ESTADO_LIBERADA:
            log.warning("Señal %s cobrada cuando la cita %s ya estaba liberada: revisar a mano", p.id, cita.id)
        return
    cita.estado_id = _estado(s, ESTADO_NORMAL).id
    s.commit()


def liberar_vencidas(n) -> int:
    """Libera las citas «Pendiente de pago» cuyo plazo pasó sin cobrar. No manda nada a la clienta. Nunca lanza."""
    liberadas = 0
    try:
        with n.sesiones() as s:
            ahora = datetime.now(timezone.utc)
            for p in s.scalars(select(PagoRedsys).where(PagoRedsys.estado == "pendiente", PagoRedsys.libera_en.is_not(None),
                                                       PagoRedsys.libera_en < ahora, PagoRedsys.cita_id.is_not(None))):
                cita = s.get(Cita, p.cita_id)
                if cita is not None and cita.estado is not None and cita.estado.nombre == ESTADO_PENDIENTE_PAGO:
                    cita.estado_id = _estado(s, ESTADO_LIBERADA).id
                    liberadas += 1
                p.estado = "anulado"
            s.commit()
    except Exception:  # noqa: BLE001
        log.exception("Falló la liberación de citas sin señal")
    return liberadas


# --- Plantilla de WhatsApp (fuera de las 24 h) -----------------------------------------------------

PLANTILLA_PAGO = "enlace_pago_senal"
CUERPO_PLANTILLA = ("Hola {{1}}, para confirmar tu cita en Selfie Beauty necesitamos una señal: {{2}} ({{3}}). "
                    "Pulsa el botón para pagarla con tarjeta. Si no la recibimos a tiempo, el hueco se libera. "
                    "Antes de pagar verás nuestra política de cancelaciones.")


def definicion_plantilla() -> dict:
    """Cuerpo para crear la plantilla en Meta (POST /{waba}/message_templates). Utilidad, español, botón URL con el final variable."""
    from ..url_publica import url_publica
    return {"name": PLANTILLA_PAGO, "language": "es", "category": "UTILITY", "components": [
        {"type": "BODY", "text": CUERPO_PLANTILLA,
         "example": {"body_text": [["Ana", "Señal cita 07/01 10:00 Cuerpo firme", "35,00 €"]]}},
        {"type": "BUTTONS", "buttons": [
            {"type": "URL", "text": "Pagar señal", "url": url_publica() + "/pagar/{{1}}",
             "example": [url_publica() + "/pagar/abc123EJEMPLO"]}]}]}
