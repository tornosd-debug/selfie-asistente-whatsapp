"""Cláusula de devoluciones de pagos por adelantado (señales, bonos, tarjetas regalo).

BORRADOR PENDIENTE DE REVISIÓN LEGAL: plazos y casos son una propuesta; david debe confirmar la política real del centro
y un abogado o la gestoría revisarla (desistimiento en contratos a distancia, caducidad de bonos y tarjetas). Cambia el
texto aquí y sube VERSION: la versión aceptada se guarda con cada pago.
"""

import os
from decimal import ROUND_HALF_UP, Decimal

VERSION = "borrador-3"


def reglas() -> dict:
    """Regla de la señal (david 2026-12-19): % del precio en los tratamientos largos. Duración mínima 50 min (david, 2026-12-20); falta que david
    confirme desde qué duración y con cuántas horas de antelación se puede anular. Se ajustan en Railway."""
    e = os.environ
    return {"porcentaje": int(e.get("SENAL_PORCENTAJE", "50")), "duracion_min": int(e.get("SENAL_DURACION_MIN", "50")),
            "horas": int(e.get("SENAL_HORAS", "24"))}


def senal_cent(precio: Decimal, duracion_min: int) -> int:
    """Céntimos de señal para un servicio: 0 si dura menos que la duración mínima."""
    r = reglas()
    if duracion_min < r["duracion_min"] or precio <= 0:
        return 0
    return int((Decimal(precio) * r["porcentaje"] / 100 * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))

COMUNES = [
    "Las devoluciones se hacen al mismo medio de pago (la tarjeta con la que pagaste), en un máximo de 14 días desde que la aceptamos.",
    "Para pedir una devolución escríbenos por WhatsApp o ven al centro indicando tu nombre y el pago.",
    "Si somos nosotras quienes no podemos prestar el servicio, te devolvemos el importe íntegro o lo cambiamos por otra fecha, como prefieras.",
]

POR_TIPO = {
    "senal": [
        "La señal es una cantidad que pagas por adelantado para reservar tu hueco y se descuenta del precio del servicio el día de tu cita.",
        f"Si anulas o cambias la cita con al menos {reglas()['horas']} horas de antelación, te devolvemos la señal completa o la pasamos a la nueva fecha.",
        f"Si anulas con menos de {reglas()['horas']} horas o no te presentas, pierdes la señal: es lo que cuesta mantener reservado tu tiempo y el de la profesional, que ya no podemos ofrecer a otra clienta. No se te cobra nada más.",
        "Si somos nosotras quienes anulamos la cita, te ofrecemos otra fecha y realizamos el servicio completo, con la señal ya pagada. Si ninguna fecha te viene bien, te devolvemos la señal y además otra cantidad igual (el doble).",
        "En caso de fuerza mayor (enfermedad grave o accidente justificados, cierre por causa ajena, etc.), ya sea tuya o nuestra, nadie pierde nada: la señal se mantiene y el servicio se realiza completo en otra fecha.",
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


def clausula(tipo: str) -> list[str]:
    return POR_TIPO.get(tipo, POR_TIPO["otro"]) + COMUNES
