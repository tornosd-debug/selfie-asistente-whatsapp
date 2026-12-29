"""Cláusula de devoluciones de pagos por adelantado (señales, bonos, tarjetas regalo).

Señal: texto de david (2026-12-20), pendiente de revisión legal. Bonos y tarjetas regalo: borrador mío, david debe confirmarlo
y un abogado o la gestoría revisarla (desistimiento en contratos a distancia, caducidad de bonos y tarjetas). Cambia el
texto aquí y sube VERSION: la versión aceptada se guarda con cada pago.
"""

import os
from decimal import ROUND_HALF_UP, Decimal

VERSION = "david-1"


def reglas() -> dict:
    """Regla de la señal (david 2026-12-19): % del precio en los tratamientos largos. Duración mínima 50 min (david, 2026-12-20); falta que david
    confirme desde qué duración y con cuántas horas de antelación se puede anular. Se ajustan en Railway."""
    e = os.environ
    return {"porcentaje": int(e.get("SENAL_PORCENTAJE", "50")), "duracion_min": int(e.get("SENAL_DURACION_MIN", "50")),
            "horas": int(e.get("SENAL_HORAS", "24"))}


def senal_cent(precio: Decimal, duracion_min: int) -> int:
    """Céntimos de señal para un servicio: 0 si no dura más que la duración mínima."""
    r = reglas()
    if duracion_min <= r["duracion_min"] or precio <= 0:
        return 0
    return int((Decimal(precio) * r["porcentaje"] / 100 * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))

COMUNES = [
    "Las devoluciones se hacen al mismo medio de pago (la tarjeta con la que pagaste), en un máximo de 14 días desde que la aceptamos.",
    "Para pedir una devolución escríbenos por WhatsApp o ven al centro indicando tu nombre y el pago.",
    "Si somos nosotras quienes no podemos prestar el servicio, te devolvemos el importe íntegro o lo cambiamos por otra fecha, como prefieras.",
]

POR_TIPO = {
    "senal": [
        f"Reserva con señal: las citas de duración superior a {reglas()['duracion_min']} minutos o los servicios especiales requieren pagar por adelantado una señal del {reglas()['porcentaje']} % para confirmar la reserva. La señal se deduce del precio final del tratamiento.",
        f"Plazo de modificación: cualquier cambio o anulación debe notificarse con un mínimo de {reglas()['horas']} horas de antelación.",
        "Pérdida de la señal: las cancelaciones fuera de plazo o la no asistencia a la cita conllevan la pérdida íntegra de la señal entregada.",
        "Garantía del centro: si por causas internas el centro debe cancelar la cita, tendrás derecho a la devolución inmediata de la señal o a su reubicación prioritaria.",
        "La formalización de la reserva (el pago de la señal) implica la aceptación de estas normas.",
    ],
    "bono": [
        "Tienes 14 días naturales desde la compra para desistir y recibir el importe íntegro, siempre que no hayas usado ninguna sesión.",
        "Pasado ese plazo, o si ya has usado sesiones, devolvemos las sesiones sin usar al precio de la sesión suelta (no al precio del bono), restando lo ya disfrutado.",
    ],
    "tarjeta_regalo": [
        "Tienes 14 días naturales desde la compra para desistir y recibir el importe íntegro, siempre que la tarjeta no se haya usado.",
        "Pasado ese plazo la tarjeta no se reembolsa en dinero, pero puede canjearse por servicios o productos del centro.",
    ],
    "otro": [
        "Si cambias de idea, tienes 14 días naturales desde el pago para pedir la devolución, siempre que el servicio aún no se haya prestado.",
    ],
}


# Solo para la página pública /condiciones-pago (no entra en la casilla de pago de la señal, que no cambia: VERSION sigue igual).
# Texto de Claude a partir de lo hablado con david (2026-12-29, avisos de falta y anulación tardía); pendiente de revisión legal.
FALTAS = [
    "Si no asistes a una cita sin avisar, o la anulas con menos de 24 horas de antelación, te lo comunicaremos por WhatsApp como aviso.",
    "Si después de ese aviso vuelve a ocurrir, para reservar de nuevo tendrás que pagar por adelantado el importe completo del servicio. Es el precio del servicio, no una sanción adicional: se descuenta íntegramente del importe de tu cita.",
    "El pago por adelantado se solicita al reservar, con un enlace de pago seguro, y se te informa antes de pagar.",
    "Las condiciones de cambio y anulación de ese pago son las mismas que las de la señal: cualquier cambio o anulación debe notificarse con un mínimo de 24 horas de antelación; fuera de plazo o sin asistir, se pierde el importe pagado.",
    "Si por causas internas el centro debe cancelar la cita, tendrás derecho a la devolución inmediata del importe o a su reubicación prioritaria.",
    "Las causas de fuerza mayor debidamente justificadas (por ejemplo, una urgencia médica) no se consideran falta ni anulación tardía; escríbenos y lo valoramos.",
]


def clausula(tipo: str) -> list[str]:
    if tipo == "senal":  # la política de la señal (texto de david) va sola, sin los plazos de devolución generales
        return POR_TIPO["senal"]
    return POR_TIPO.get(tipo, POR_TIPO["otro"]) + COMUNES
