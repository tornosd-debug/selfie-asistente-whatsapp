"""Clientas que ya fallaron (recibieron un aviso de falta o de anulación tardía): al reservar se les manda un enlace
de pago Redsys por adelantado (david, 2026-12-28: importe completo; 2026-12-29 18:38: el 50 %, REINCIDENCIA_PORCENTAJE).

Umbral: REINCIDENCIA_AVISOS avisos previos (por defecto 1, coherente con «si vuelve a ocurrir»; 0 lo apaga).
Hace falta el TPV virtual configurado (REDSYS_FUC y REDSYS_CLAVE); si no, la cita se reserva igual y no hay enlace.
La cita queda reservada sin liberarse sola si no se paga (eso aún no existe): lo ve el equipo en Pagos.
"""

from __future__ import annotations

import logging
import os
import secrets

from sqlalchemy import select

log = logging.getLogger("selfie.pago_reincidentes")


def umbral() -> int:
    try:
        return int(os.environ.get("REINCIDENCIA_AVISOS", "1"))
    except ValueError:
        return 1


def porcentaje() -> int:
    """% de la cita que paga por adelantado la reincidente (david 2026-12-29: 50). Entre 1 y 100."""
    try:
        return min(100, max(1, int(os.environ.get("REINCIDENCIA_PORCENTAJE", "50"))))
    except ValueError:
        return 50


def importe_adelanto(precio_eur: float) -> float:
    return round(float(precio_eur or 0) * porcentaje() / 100, 2)


def es_reincidente(store, telefono: str) -> bool:
    u = umbral()
    return u > 0 and not telefono.startswith("ig:") and store.avisos_cita_previos(telefono) >= u


def enlace_de_pago(telefono: str, importe_eur: float, concepto: str) -> str | None:
    """Crea el pago pendiente y devuelve su enlace. None si no se puede (TPV sin configurar, importe 0…). Nunca lanza."""
    try:
        from .nucleo.modelos import Clienta, PagoRedsys
        from .nucleo.nucleo import nucleo_global
        from .nucleo.redsys import MAX_CENT, Config
        cfg, n = Config(), nucleo_global()
        cent = round(float(importe_eur) * 100)
        if n is None or not cfg.lista or not cfg.cobro_clientas or cent <= 0 or cent > MAX_CENT:
            log.warning("Clienta reincidente %s sin enlace de pago (TPV configurado: %s, importe %s)",
                        telefono, cfg.lista, importe_eur)
            return None
        with n.sesiones() as s:
            clienta = s.scalar(select(Clienta).where(Clienta.movil_normalizado == telefono, Clienta.activa.is_(True))
                               .order_by(Clienta.id).limit(1))
            p = PagoRedsys(token=secrets.token_urlsafe(24), pedido=f"tmp{secrets.token_hex(4)}"[:12], importe_cent=cent,
                           concepto=concepto[:120], tipo="senal", clienta_id=clienta.id if clienta else None,
                           entorno=cfg.entorno, creado_por="OlivIA (clienta reincidente)")
            s.add(p)
            s.flush()
            p.pedido = f"{p.id:012d}"
            s.commit()
            return f"{cfg.url_publica}/pagar/{p.token}"
    except Exception:  # noqa: BLE001 - nunca debe estropear una reserva ya hecha
        log.exception("No se pudo crear el enlace de pago de %s", telefono)
        return None


def texto_pago(enlace: str) -> str:
    return ("\n\n💳 Como en otra ocasión no pudiste asistir, esta cita se confirma pagando por adelantado el "
            f"{porcentaje()} %. Paga aquí: {enlace}")
