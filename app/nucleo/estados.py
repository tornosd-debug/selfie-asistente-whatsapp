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
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from ..config import Settings
from .api import permiso
from . import anuncios

log = logging.getLogger("selfie.nucleo.estados")
router = APIRouter(prefix="/api/v1/marketing/estados", tags=["marketing"])


class EstadoDatos(BaseModel):
    gancho: str = Field(default="", max_length=160)
    subtitulo: str = Field(default="", max_length=200)
    oferta: str = Field(default="", max_length=120)
    foto: str = Field(default="centro-salon", max_length=40)
    foto_b64: str | None = Field(default=None, max_length=16_000_000)


def _para_anuncio(d: EstadoDatos) -> dict:
    if not d.gancho.strip():
        raise HTTPException(422, "Escribe el titular del estado")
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


@router.post("/imagen", dependencies=[Depends(permiso("marketing"))])
def imagen(d: EstadoDatos) -> Response:
    cuerpo, tipo, _ = anuncios.imagen(_para_anuncio(d), "story")
    return Response(cuerpo, media_type=tipo)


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
