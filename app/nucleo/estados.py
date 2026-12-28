"""Estados de WhatsApp: imagen o vídeo vertical (1080×1920) listo para publicar como estado.

La API oficial de WhatsApp Business no permite publicar estados (solo la app del móvil), así que OlivIA prepara el
material con la marca del centro y la persona lo comparte desde el móvil (hoja de compartir → WhatsApp → Mi estado) o
lo descarga. No se guarda nada: cada petición genera la pieza al momento.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os

import anthropic
from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image, ImageDraw, ImageOps
from pydantic import BaseModel, Field

from ..config import Settings
from .api import permiso
from . import anuncios

log = logging.getLogger("selfie.nucleo.estados")
router = APIRouter(prefix="/api/v1/marketing/estados", tags=["marketing"])


LOGOS = {"web": "El de la web (blanco)", "selfie-beauty-blanco": "Selfie Beauty (blanco)", "selfie-beauty-negro": "Selfie Beauty (negro)",
         "sb-blanco": "SB (blanco)", "sb-negro": "SB (negro)", "cuadrado": "Cuadrado con fondo", "ninguno": "Sin logo"}
ELEMENTOS = ("logo", "gancho", "subtitulo", "oferta", "pie")


class Elemento(BaseModel):
    oculto: bool = False
    x: float | None = Field(default=None, ge=-0.5, le=1.5)  # esquina superior izquierda, fracción del ancho
    y: float | None = Field(default=None, ge=-0.5, le=1.5)  # ... y del alto


class EstadoDatos(BaseModel):
    pie: str = Field(default="Reserva en Selfie Beauty  ·  954 424 813", max_length=120)
    logo: str = Field(default="web", max_length=30)
    escala_logo: float = Field(default=1.0, ge=0.3, le=2.5)
    escala_texto: float = Field(default=1.0, ge=0.4, le=1.8)
    elementos: dict[str, Elemento] = Field(default_factory=dict)
    gancho: str = Field(default="", max_length=160)
    subtitulo: str = Field(default="", max_length=200)
    oferta: str = Field(default="", max_length=120)
    foto: str = Field(default="centro-salon", max_length=40)
    foto_b64: str | None = Field(default=None, max_length=16_000_000)


def _para_anuncio(d: EstadoDatos) -> dict:
    propia = None
    if d.foto_b64:
        try:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(d.foto_b64)))).convert("RGB")
        except Exception:
            raise HTTPException(422, "Eso no parece una foto (usa JPG, PNG o WebP)")
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        propia = buf.getvalue()
    foto = d.foto if d.foto in anuncios.FOTOS else "centro-salon"
    return {"titulo": "", "gancho": d.gancho.strip(), "subtitulo": d.subtitulo.strip(), "foco": "", "oferta": d.oferta.strip(),
            "foto": foto, "foto_bytes": propia}


@router.get("/fotos", dependencies=[Depends(permiso("marketing"))])
def fotos() -> list[dict]:
    return [{"clave": k, "nombre": anuncios.NOMBRES_FOTO.get(k, k)} for k in anuncios.FOTOS]


def _abrir_logo(clave: str) -> Image.Image | None:
    if clave == "ninguno":
        return None
    ruta = anuncios.WEB / "marca" / "logo-blanco.png" if clave not in LOGOS or clave == "web" else anuncios.ACTIVOS / "logos" / f"{clave}.png"
    return Image.open(ruta).convert("RGBA")


def componer(d: EstadoDatos) -> tuple[Image.Image, dict]:
    """Story 1080×1920 con cada elemento colocable. Devuelve la imagen y la caja de cada elemento (fracciones)."""
    c = _para_anuncio(d)
    w, h = anuncios.FORMATOS["story"]
    im = anuncios._fondo(c["foto"], w, h, propia=c["foto_bytes"])
    dib = ImageDraw.Draw(im)
    m = int(w * 0.075)
    ancho_total = w - 2 * m
    e = {k: d.elementos.get(k, Elemento()) for k in ELEMENTOS}
    et = d.escala_texto
    piezas: dict[str, dict] = {}

    def ancho_en(k: str) -> int:
        x = e[k].x
        return max(240, int(w - (x * w if x is not None else m) - m))

    # 1) medir cada elemento visible
    if not e["pie"].oculto and d.pie.strip():
        f, l = anuncios._bloque(dib, d.pie.strip(), True, int(w * 0.036 * et), ancho_en("pie"), 1)
        piezas["pie"] = {"f": f, "l": l, "alto": int(f.size * 1.3)}
    if not e["oferta"].oculto and c["oferta"]:
        tam = int(w * 0.048 * et)
        f = anuncios._fuente(True, tam)
        piezas["oferta"] = {"tam": tam, "ancho": int(dib.textlength(c["oferta"], font=f)) + tam, "alto": int(tam * 1.9)}
    if not e["subtitulo"].oculto and c["subtitulo"]:
        f, l = anuncios._bloque(dib, c["subtitulo"], False, int(w * 0.044 * et), ancho_en("subtitulo"), 3)
        piezas["subtitulo"] = {"f": f, "l": l, "paso": int(f.size * 1.3), "alto": int(f.size * 1.3) * len(l)}
    if not e["gancho"].oculto and c["gancho"]:
        f, l = anuncios._bloque(dib, c["gancho"], True, int(w * 0.105 * et), ancho_en("gancho"), 4, serif=True)
        piezas["gancho"] = {"f": f, "l": l, "paso": int(f.size * 1.12), "alto": int(f.size * 1.12) * len(l)}
    logo = None if e["logo"].oculto else _abrir_logo(d.logo)
    if logo is not None:
        base = 0.30 if logo.width / logo.height > 1.2 else 0.20
        lw = max(40, int(w * base * d.escala_logo))
        logo = logo.resize((lw, max(1, int(logo.height * lw / logo.width))), Image.LANCZOS)

    # 2) posición automática (como el anuncio de campaña) y manual si la han movido
    pos: dict[str, tuple[int, int]] = {}
    y = h - 380
    if "pie" in piezas:
        pos["pie"] = (m, y)
    y -= int(w * 0.05)
    if "oferta" in piezas:
        y -= piezas["oferta"]["alto"]
        pos["oferta"] = (m, y)
        y -= int(w * 0.04)
    if "subtitulo" in piezas:
        y -= piezas["subtitulo"]["alto"]
        pos["subtitulo"] = (m, y)
        y -= int(w * 0.035)
    if "gancho" in piezas:
        y -= piezas["gancho"]["alto"]
        pos["gancho"] = (m, y)
    if logo is not None:
        pos["logo"] = (m, 250)
    for k in list(pos):
        if e[k].x is not None:
            pos[k] = (int(e[k].x * w), pos[k][1])
        if e[k].y is not None:
            pos[k] = (pos[k][0], int(e[k].y * h))

    # 3) dibujar y anotar las cajas
    cajas: dict[str, list[float]] = {}
    for k, (x, yy) in pos.items():
        if k == "logo":
            im.alpha_composite(logo, (x, yy)) if logo.mode == "RGBA" and 0 <= x < w and 0 <= yy < h else None
            cajas[k] = [x / w, yy / h, logo.width / w, logo.height / h]
            continue
        p = piezas[k]
        if k == "pie":
            dib.text((x, yy), p["l"][0], font=p["f"], fill=anuncios.BLANCO)
            ancho = int(dib.textlength(p["l"][0], font=p["f"]))
        elif k == "oferta":
            anuncios._pildora(dib, c["oferta"], x, yy, p["tam"])
            ancho = p["ancho"]
        else:
            color = anuncios.BLANCO if k == "gancho" else (240, 226, 232)
            for i, linea in enumerate(p["l"]):
                dib.text((x, yy + i * p["paso"]), linea, font=p["f"], fill=color)
            ancho = max(int(dib.textlength(linea, font=p["f"])) for linea in p["l"])
        cajas[k] = [x / w, yy / h, ancho / w, p["alto"] / h]
    return im.convert("RGB"), cajas


@router.get("/logos", dependencies=[Depends(permiso("marketing"))])
def logos() -> list[dict]:
    return [{"clave": k, "nombre": n} for k, n in LOGOS.items()]


@router.post("/imagen", dependencies=[Depends(permiso("marketing"))])
def imagen(d: EstadoDatos) -> Response:
    im, cajas = componer(d)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"X-Cajas": json.dumps(cajas), "Access-Control-Expose-Headers": "X-Cajas"})


@router.post("/video", dependencies=[Depends(permiso("marketing"))])
def video(d: EstadoDatos) -> Response:
    try:
        cuerpo = anuncios.video(_para_anuncio(d), "story")
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    return Response(cuerpo, media_type="video/mp4")


class IdeaDatos(BaseModel):
    idea: str = Field(default="", max_length=400)


INSTRUCCIONES = (
    "Eres la community manager de Selfie Beauty, centro de estética y peluquería en Nervión (Sevilla). Escribes para un ESTADO "
    "de WhatsApp: español de España, tuteando, cercana y elegante, muy corto, sin promesas médicas (nada de «elimina», «cura», "
    "«garantizado») y sin inventar precios, descuentos ni datos que no te den. Responde SOLO un JSON con tres claves: «gancho» "
    "(titular de 3 a 8 palabras, sin punto final), «subtitulo» (una línea de menos de 60 caracteres) y «texto» (pie del estado: "
    "una o dos frases con algún emoji y una llamada a reservar; sin teléfono ni web, que se añaden aparte)."
)


@router.post("/redactar", dependencies=[Depends(permiso("marketing"))])
def redactar(d: IdeaDatos) -> dict:
    """Propone titular, subtítulo y texto con IA (unos céntimos). No guarda nada."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "Falta ANTHROPIC_API_KEY en el servidor")
    modelo = os.environ.get("CLAUDE_MODEL", Settings.claude_model)
    peticion = f"Idea o tema del estado: {d.idea.strip() or 'algo atractivo para las clientas del centro, sin inventar ofertas'}"
    try:
        r = anthropic.Anthropic().messages.create(model=modelo, max_tokens=500, system=INSTRUCCIONES,
                                                  messages=[{"role": "user", "content": peticion}])
        bruto = "".join(b.text for b in r.content if b.type == "text")
        x = json.loads(bruto[bruto.index("{"):bruto.rindex("}") + 1])
    except (anthropic.APIError, ValueError, KeyError) as e:
        log.exception("Redactar estado: %s", e)
        raise HTTPException(502, "La IA no pudo redactarlo; inténtalo otra vez")
    return {"gancho": str(x.get("gancho", ""))[:160], "subtitulo": str(x.get("subtitulo", ""))[:200],
            "texto": str(x.get("texto", "")).strip()[:600]}
