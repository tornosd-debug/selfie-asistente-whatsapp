"""Estados de WhatsApp: imagen o vídeo vertical (1080×1920) listo para publicar como estado.

La API oficial de WhatsApp Business no permite publicar estados (solo la app del móvil), así que OlivIA prepara el
material con la marca del centro y la persona lo comparte desde el móvil (hoja de compartir → WhatsApp → Mi estado) o
lo descarga. No se guarda nada: cada petición genera la pieza al momento.
"""
from __future__ import annotations

import base64
import io

from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from .api import permiso
from . import anuncios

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
