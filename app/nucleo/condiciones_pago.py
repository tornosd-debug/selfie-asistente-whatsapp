"""Cláusula de devoluciones de pagos por adelantado (señales, bonos, tarjetas regalo).

BORRADOR PENDIENTE DE REVISIÓN LEGAL: plazos y casos son una propuesta; david debe confirmar la política real del centro
y un abogado o la gestoría revisarla (desistimiento en contratos a distancia, caducidad de bonos y tarjetas). Cambia el
texto aquí y sube VERSION: la versión aceptada se guarda con cada pago.
"""

VERSION = "borrador-1"

COMUNES = [
    "Las devoluciones se hacen al mismo medio de pago (la tarjeta con la que pagaste), en un máximo de 14 días desde que la aceptamos.",
    "Para pedir una devolución escríbenos por WhatsApp o ven al centro indicando tu nombre y el pago.",
    "Si somos nosotras quienes no podemos prestar el servicio, te devolvemos el importe íntegro o lo cambiamos por otra fecha, como prefieras.",
]

POR_TIPO = {
    "senal": [
        "La señal se descuenta del precio del servicio el día de tu cita.",
        "Si anulas o cambias la cita con al menos 24 horas de antelación, te devolvemos la señal completa o la pasamos a la nueva fecha.",
        "Si anulas con menos de 24 horas o no te presentas, la señal no se devuelve.",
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
