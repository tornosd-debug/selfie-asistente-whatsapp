"""Imagen de una tarjeta regalo: el diseño de fondo (PNG con esquinas transparentes) con importe, código y datos
escritos encima, para enseñarla, imprimirla o enviarla a quien la recibe."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ACTIVOS = Path(__file__).parent / "activos"
MARRON = (74, 47, 18, 255)


def _fuente(nombre: str, tam: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ACTIVOS / nombre), tam)


def _ajustar(d: ImageDraw.ImageDraw, texto: str, nombre: str, tam: int, ancho: int) -> ImageFont.FreeTypeFont:
    while tam > 14:
        f = _fuente(nombre, tam)
        if d.textlength(texto, font=f) <= ancho:
            return f
        tam -= 2
    return _fuente(nombre, 14)


def _euros(x) -> str:
    n = float(x)
    return (f"{n:,.0f}" if n == int(n) else f"{n:,.2f}").replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def dibujar(importe, saldo, codigo: str, servicio: str = "", para: str = "", de: str = "", caduca=None) -> bytes:
    im = Image.open(ACTIVOS / "tarjeta-regalo-fondo.png").convert("RGBA")
    d = ImageDraw.Draw(im)
    ancho = 700  # a la izquierda de la cinta inferior derecha
    principal = servicio.strip() or _euros(importe)
    tam = 96 if not servicio.strip() else 52  # el servicio puede ser largo: letra menor
    d.text((60, 395), principal, font=_ajustar(d, principal, "Inter-SemiBold.otf", tam, ancho), fill=MARRON)
    extra = ""
    if servicio.strip():
        extra = f"valor {_euros(importe)}"
    elif float(saldo) != float(importe):
        extra = f"le quedan {_euros(saldo)}"
    if extra:
        d.text((60, 478), extra, font=_fuente("Inter-Regular.otf", 30), fill=MARRON)
    linea = " · ".join(x for x in (f"Para {para.strip()}" if para.strip() else "", f"De {de.strip()}" if de.strip() else "") if x)
    if linea:
        d.text((60, 525), linea, font=_ajustar(d, linea, "Inter-Regular.otf", 32, ancho), fill=MARRON)
    codigo_txt = f"Código {codigo}" + (f"  ·  válida hasta el {caduca.strftime('%d/%m/%Y')}" if caduca else "")
    d.text((60, 585), codigo_txt, font=_ajustar(d, codigo_txt, "Inter-SemiBold.otf", 28, ancho), fill=MARRON)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
