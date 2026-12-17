"""Plantilla del recordatorio de cita para Meta (categoría Utilidad).

Las plantillas las revisa y aprueba Meta antes de poder usarlas. Este módulo:

    python -m app.plantillas ver                 # muestra la plantilla (no toca Meta)
    python -m app.plantillas estado              # pregunta a Meta si está aprobada (solo lectura)
    python -m app.plantillas crear --confirmo    # la manda a revisión de Meta (una sola vez)

"estado" y "crear" usan WA_TOKEN y WA_WABA_ID del entorno. "crear" no hace nada sin --confirmo.
"""

from __future__ import annotations

import json
import os
import sys

import httpx

NOMBRE = "recordatorio_cita"
IDIOMA = "es_ES"

# Estilo del salón (estilo/estilo.md): corto, de tú, "Muy buenas, X 👋", máximo dos frases.
# Sin enlaces ni ofertas, para que Meta la acepte como Utilidad (≈0,017 €) y no Marketing (≈0,06 €).
CUERPO = ("Muy buenas, {{1}} 👋 Te recordamos tu cita en Selfie Beauty el {{2}} a las {{3}} ({{4}}). "
          "¿Nos confirmas que vienes?")
PIE = "Si no quieres recibir recordatorios, responde BAJA"
# El orden importa: el código manda el payload de cada botón por su posición.
BOTONES = ("Confirmo", "No puedo ir")
EJEMPLO = ["María", "martes 13 de enero", "17:30", "Láser piernas completas"]


def definicion(nombre: str = NOMBRE, idioma: str = IDIOMA) -> dict:
    """Cuerpo de POST /{WABA_ID}/message_templates."""
    return {
        "name": nombre,
        "language": idioma,
        "category": "UTILITY",
        "components": [
            {"type": "BODY", "text": CUERPO, "example": {"body_text": [EJEMPLO]}},
            {"type": "FOOTER", "text": PIE},
            {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": b} for b in BOTONES]},
        ],
    }


def texto_final(parametros: list[str]) -> str:
    """El mensaje tal como lo verá la clienta (para el historial y las pruebas)."""
    texto = CUERPO
    for i, p in enumerate(parametros, start=1):
        texto = texto.replace("{{%d}}" % i, p)
    return texto


def _graph(ruta: str) -> tuple[str, dict]:
    version = os.environ.get("GRAPH_API_VERSION", "v25.0")
    waba = os.environ.get("WA_WABA_ID", "").strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not (waba and token):
        sys.exit("Faltan WA_WABA_ID o WA_TOKEN en el entorno")
    return f"https://graph.facebook.com/{version}/{waba}/{ruta}", {"Authorization": f"Bearer {token}"}


def estado(nombre: str = NOMBRE) -> list[dict]:
    url, cabeceras = _graph("message_templates")
    r = httpx.get(url, headers=cabeceras, params={"name": nombre, "fields": "name,language,status,category,"
                                                  "rejected_reason"}, timeout=20)
    r.raise_for_status()
    return r.json().get("data", [])


def crear(nombre: str = NOMBRE, idioma: str = IDIOMA) -> dict:
    url, cabeceras = _graph("message_templates")
    r = httpx.post(url, headers=cabeceras, json=definicion(nombre, idioma), timeout=20)
    if r.is_error:
        sys.exit(f"Meta rechazó la plantilla ({r.status_code}): {r.text[:500]}")
    return r.json()


def main(argv: list[str]) -> None:
    orden = argv[0] if argv else "ver"
    nombre = os.environ.get("RECORDATORIO_PLANTILLA", NOMBRE)
    idioma = os.environ.get("RECORDATORIO_IDIOMA", IDIOMA)
    if orden == "ver":
        print(json.dumps(definicion(nombre, idioma), ensure_ascii=False, indent=2))
        print("\nAsí la verá la clienta:\n" + texto_final(EJEMPLO))
        print(f"[{' | '.join(BOTONES)}]  ·  {PIE}")
    elif orden == "estado":
        print(json.dumps(estado(nombre), ensure_ascii=False, indent=2) or "No existe todavía")
    elif orden == "crear":
        if "--confirmo" not in argv:
            sys.exit("Esto manda la plantilla a revisión de Meta. Repite con --confirmo para hacerlo.")
        print(json.dumps(crear(nombre, idioma), ensure_ascii=False, indent=2))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
