"""Anuncios de una campaña, hechos con Pillow (gratis, sin IA de imágenes): foto del centro + titular + oferta +
datos de reserva, en los formatos que se necesitan (feed, story, cartel 70×50 cm, TV, banner web) y un vídeo corto para
stories/reels con ffmpeg. Todo sale de la foto y el texto de la campaña, así que cada anuncio es repetible."""
from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

log = logging.getLogger("selfie.nucleo.anuncios")

ACTIVOS = Path(__file__).parent / "activos"
WEB = Path(__file__).resolve().parent.parent.parent / "web" / "site"
CIRUELA = (45, 26, 36)
ROSA = (201, 58, 98)
BLANCO = (255, 255, 255)
TELEFONO = "954 424 813"
WEB_URL = "selfie-beauty.com"

# Clave de foto → archivo base de web/site/img (se elige el tamaño más grande que haya)
FOTOS = {
    "estetica-facial": "estetica-facial", "estetica-corporal": "estetica-corporal", "depilacion-laser": "depilacion-laser",
    "peluqueria": "peluqueria", "unas": "unas", "cejas-y-pestanas": "cejas-y-pestanas",
    "centro-salon": "centro-salon", "centro-sala": "centro-sala", "centro-fachada": "centro-fachada",
}
NOMBRES_FOTO = {
    "estetica-facial": "Facial", "estetica-corporal": "Corporal", "depilacion-laser": "Depilación láser",
    "peluqueria": "Peluquería", "unas": "Uñas", "cejas-y-pestanas": "Cejas y pestañas",
    "centro-salon": "El centro (salón)", "centro-sala": "El centro (sala)", "centro-fachada": "Fachada",
}
FORMATOS = {  # nombre → (ancho, alto)
    "feed": (1080, 1350), "story": (1080, 1920), "web": (1600, 520), "tv": (1920, 1080),
    "cartel": (3307, 2362),  # 700 × 500 mm horizontal a 120 ppp (imprenta: 70 × 50 cm)
}


def foto_para(clave: str, propia: bytes | None = None) -> Image.Image:
    if propia:
        try:
            return ImageOps.exif_transpose(Image.open(io.BytesIO(propia))).convert("RGB")
        except Exception:
            log.warning("Foto propia ilegible; se usa la del centro")
    base = FOTOS.get(clave) or "centro-salon"
    candidatos = sorted((WEB / "img").glob(f"{base}-*.webp"), key=lambda p: int(p.stem.rsplit("-", 1)[1]), reverse=True)
    if not candidatos:
        return Image.new("RGB", (1200, 1600), CIRUELA)
    return Image.open(candidatos[0]).convert("RGB")


def _fuente(semi: bool, tam: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ACTIVOS / ("Inter-SemiBold.otf" if semi else "Inter-Regular.otf")), tam)


def _serif(tam: int) -> ImageFont.FreeTypeFont:
    """Playfair Display (OFL): tipografía de contraste alto, como el «Selfie» del logo."""
    f = ImageFont.truetype(str(ACTIVOS / "PlayfairDisplay.ttf"), tam)
    f.set_variation_by_name("SemiBold")
    return f


def _script(tam: int) -> ImageFont.FreeTypeFont:
    """Allura (OFL): caligráfica, como el «Beauty» del logo. Solo para frases cortas."""
    return ImageFont.truetype(str(ACTIVOS / "Allura-Regular.ttf"), tam)


def _lineas(d: ImageDraw.ImageDraw, texto: str, f: ImageFont.FreeTypeFont, ancho: int) -> list[str]:
    salida, actual = [], ""
    for palabra in texto.split():
        prueba = f"{actual} {palabra}".strip()
        if d.textlength(prueba, font=f) <= ancho or not actual:
            actual = prueba
        else:
            salida.append(actual)
            actual = palabra
    if actual:
        salida.append(actual)
    return salida


def _bloque(d, texto: str, semi: bool, tam: int, ancho: int, max_lineas: int, minimo: int = 28, serif: bool = False):
    """Texto que se achica hasta caber en `max_lineas` líneas: (fuente, líneas)."""
    while True:
        f = _serif(tam) if serif else _fuente(semi, tam)
        lineas = _lineas(d, texto, f, ancho)
        if len(lineas) <= max_lineas or tam <= minimo:
            return f, lineas[:max_lineas]
        tam -= 4


def _fondo(clave_foto: str, w: int, h: int, oscuro: float = 0.0, propia: bytes | None = None) -> Image.Image:
    im = ImageOps.fit(foto_para(clave_foto, propia), (w, h), Image.LANCZOS, centering=(0.5, 0.4)).convert("RGBA")
    degradado = Image.new("L", (1, h))
    for y in range(h):
        t = y / (h - 1)
        a = 0.18 + 0.78 * max(0.0, (t - 0.28) / 0.72) ** 1.2 + oscuro
        degradado.putpixel((0, y), int(255 * min(a, 0.94)))
    capa = Image.new("RGBA", (w, h), CIRUELA + (255,))
    capa.putalpha(degradado.resize((w, h)))
    return Image.alpha_composite(im, capa)


def _logo(im: Image.Image, ancho: int, x: int, y: int):
    logo = Image.open(WEB / "marca" / "logo-blanco.png").convert("RGBA")
    logo = logo.resize((ancho, int(logo.height * ancho / logo.width)), Image.LANCZOS)
    im.alpha_composite(logo, (x, y))


def _pildora(d: ImageDraw.ImageDraw, texto: str, x: int, y: int, tam: int):
    f = _fuente(True, tam)
    w = int(d.textlength(texto, font=f))
    d.rounded_rectangle((x, y, x + w + tam, y + int(tam * 1.9)), radius=int(tam * 0.95), fill=ROSA)
    d.text((x + tam // 2, y + int(tam * 0.38)), texto, font=f, fill=BLANCO)
    return y + int(tam * 1.9)


def _vertical(c: dict, w: int, h: int, *, margen_sup: int, margen_inf: int, escena: str = "todo",
              foto: str | None = None, propia: bytes | None = None) -> Image.Image:
    """Feed, story y cartel: logo arriba, titular grande abajo, oferta y datos de reserva."""
    pb = propia if propia is not None else (c.get("foto_bytes") if foto is None else None)
    im = _fondo(foto or c["foto"], w, h, propia=pb)
    d = ImageDraw.Draw(im)
    m = int(w * 0.075)
    _logo(im, int(w * 0.30), m, margen_sup)
    ancho = w - 2 * m
    y_pie = h - margen_inf
    pie = f"Reserva en {WEB_URL}  ·  {TELEFONO}"
    f_pie, l_pie = _bloque(d, pie, True, int(w * 0.036), ancho, 1)
    d.text((m, y_pie), l_pie[0], font=f_pie, fill=BLANCO)
    y = y_pie - int(w * 0.05)
    if escena in ("todo", "oferta") and c.get("oferta"):
        f_of = _fuente(True, int(w * 0.048))
        alto = int(w * 0.048 * 1.9)
        y -= alto
        _pildora(d, c["oferta"], m, y, int(w * 0.048))
        y -= int(w * 0.04)
    if escena in ("todo", "oferta") and c.get("foco") and escena == "oferta":
        f_f, l_f = _bloque(d, c["foco"], False, int(w * 0.06), ancho, 3)
        y -= int(f_f.size * 1.25) * len(l_f)
        for i, l in enumerate(l_f):
            d.text((m, y + i * int(f_f.size * 1.25)), l, font=f_f, fill=BLANCO)
        y -= int(w * 0.03)
    if escena in ("todo", "gancho"):
        sub = c.get("subtitulo") or ""
        if sub:
            f_s, l_s = _bloque(d, sub, False, int(w * 0.044), ancho, 3)
            y -= int(f_s.size * 1.3) * len(l_s)
            for i, l in enumerate(l_s):
                d.text((m, y + i * int(f_s.size * 1.3)), l, font=f_s, fill=(240, 226, 232))
            y -= int(w * 0.035)
        f_g, l_g = _bloque(d, c.get("gancho") or c.get("titulo") or "", True, int(w * 0.105), ancho, 4, serif=True)
        paso = int(f_g.size * 1.12)
        y -= paso * len(l_g)
        for i, l in enumerate(l_g):
            d.text((m, y + i * paso), l, font=f_g, fill=BLANCO)
        # nombre de la fecha en caligrafía, como el «Beauty» del logo
        acento = (c.get("titulo") or "").strip()
        if acento and acento.lower() != (c.get("gancho") or "").strip().lower() and len(acento) <= 32:
            f_c = _script(int(w * 0.11))
            d.text((m, y - int(f_c.size * 1.05)), acento, font=f_c, fill=(255, 190, 207))
    if escena == "cierre":
        f_g, l_g = _bloque(d, "Te esperamos", True, int(w * 0.11), ancho, 2, serif=True)
        y -= int(f_g.size * 1.15)
        d.text((m, y), l_g[0], font=f_g, fill=BLANCO)
    return im.convert("RGB")


def _apaisado(c: dict, w: int, h: int, *, escena: str = "todo", foto: str | None = None,
              propia: bytes | None = None) -> Image.Image:
    """Cartel 70×50 y pantalla de TV: foto a pantalla completa, texto a la izquierda sobre un degradado ciruela."""
    pb = propia if propia is not None else (c.get("foto_bytes") if foto is None else None)
    im = ImageOps.fit(foto_para(foto or c["foto"], pb), (w, h), Image.LANCZOS, centering=(0.6, 0.4)).convert("RGBA")
    degradado = Image.new("L", (w, 1))
    for x in range(w):
        t = x / (w - 1)
        degradado.putpixel((x, 0), int(255 * min(0.93, 0.93 - 0.80 * min(1.0, t / 0.75) ** 1.1 + 0.0)))
    capa = Image.new("RGBA", (w, h), CIRUELA + (255,))
    capa.putalpha(degradado.resize((w, h)))
    im = Image.alpha_composite(im, capa)
    d = ImageDraw.Draw(im)
    m = int(h * 0.09)
    ancho = int(w * 0.52)
    _logo(im, int(h * 0.30), m, m)
    pie = f"Reserva en {WEB_URL}  ·  {TELEFONO}"
    f_pie, l_pie = _bloque(d, pie, True, int(h * 0.042), ancho, 1)
    y = h - m - f_pie.size
    d.text((m, y), l_pie[0], font=f_pie, fill=BLANCO)
    y -= int(h * 0.05)
    if escena == "cierre":
        f_g, l_g = _bloque(d, "Te esperamos", True, int(h * 0.15), ancho, 2, serif=True)
        y -= int(f_g.size * 1.2)
        d.text((m, y), l_g[0], font=f_g, fill=BLANCO)
        return im.convert("RGB")
    limite = m + int(h * 0.30 * 283 / 520) + int(h * 0.05)  # por debajo del logo
    y0 = y
    for k in (1.0, 0.88, 0.76, 0.66, 0.56):
        y = y0
        ops = []  # (x, y, texto, fuente, color) o ("pildora", y, texto, tam)
        if escena in ("todo", "oferta") and c.get("oferta"):
            tam = int(h * 0.05 * k)
            y -= int(tam * 1.9)
            ops.append(("pildora", y, c["oferta"], tam))
            y -= int(h * 0.04 * k)
        if escena == "oferta" and c.get("foco"):
            f_f, l_f = _bloque(d, c["foco"], False, int(h * 0.075 * k), ancho, 2)
            y -= int(f_f.size * 1.25) * len(l_f)
            ops += [(m, y + i * int(f_f.size * 1.25), l, f_f, BLANCO) for i, l in enumerate(l_f)]
            y -= int(h * 0.035 * k)
        if escena in ("todo", "gancho"):
            sub = c.get("subtitulo") or ""
            if sub:
                f_s, l_s = _bloque(d, sub, False, int(h * 0.045 * k), ancho, 2)
                y -= int(f_s.size * 1.3) * len(l_s)
                ops += [(m, y + i * int(f_s.size * 1.3), l, f_s, (240, 226, 232)) for i, l in enumerate(l_s)]
                y -= int(h * 0.035 * k)
            f_g, l_g = _bloque(d, c.get("gancho") or c.get("titulo") or "", True, int(h * 0.125 * k), ancho, 3, serif=True)
            paso = int(f_g.size * 1.12)
            y -= paso * len(l_g)
            ops += [(m, y + i * paso, l, f_g, BLANCO) for i, l in enumerate(l_g)]
            acento = (c.get("titulo") or "").strip()
            if acento and acento.lower() != (c.get("gancho") or "").strip().lower() and len(acento) <= 32:
                f_c = _script(int(h * 0.10 * k))
                y -= int(f_c.size * 1.05)
                ops.append((m, y, acento, f_c, (255, 190, 207)))
        if y >= limite:
            break
    for op in ops:
        if op[0] == "pildora":
            _pildora(d, op[2], m, op[1], op[3])
        else:
            d.text((op[0], op[1]), op[2], font=op[3], fill=op[4])
    return im.convert("RGB")


def _banner(c: dict, w: int, h: int) -> Image.Image:
    im = _fondo(c["foto"], w, h, oscuro=0.25, propia=c.get("foto_bytes"))
    d = ImageDraw.Draw(im)
    m = int(h * 0.12)
    _logo(im, int(h * 0.48), m, m)
    ancho = int(w * 0.62)
    f_g, l_g = _bloque(d, c.get("gancho") or c.get("titulo") or "", True, int(h * 0.15), ancho, 2, serif=True)
    paso = int(f_g.size * 1.12)
    pildora = int(h * 0.075 * 1.9)
    y = h - m - paso * len(l_g) - ((pildora + int(h * 0.05)) if c.get("oferta") else 0)
    for i, l in enumerate(l_g):
        d.text((m, y + i * paso), l, font=f_g, fill=BLANCO)
    if c.get("oferta"):
        _pildora(d, c["oferta"], m, h - m - pildora, int(h * 0.075))
    f_p = _fuente(True, int(h * 0.062))
    texto = f"{WEB_URL}  ·  {TELEFONO}"
    d.text((w - m - d.textlength(texto, font=f_p), h - m - f_p.size), texto, font=f_p, fill=BLANCO)
    return im.convert("RGB")


def imagen(c: dict, formato: str) -> tuple[bytes, str, str]:
    """(bytes, tipo MIME, extensión). `c`: gancho, subtitulo, foco, oferta, foto, titulo."""
    if formato not in FORMATOS:
        raise ValueError(formato)
    w, h = FORMATOS[formato]
    if formato == "web":
        im = _banner(c, w, h)
    elif formato == "story":
        im = _vertical(c, w, h, margen_sup=250, margen_inf=380)
    elif formato in ("cartel", "tv"):
        im = _apaisado(c, w, h)
    else:
        im = _vertical(c, w, h, margen_sup=70, margen_inf=110)
    buf = io.BytesIO()
    if formato == "cartel":
        im.save(buf, "PDF", resolution=120.0)  # 3307×2362 px a 120 ppp = 700×500 mm
        return buf.getvalue(), "application/pdf", "pdf"
    if formato == "web":
        im.save(buf, "WEBP", quality=88)
        return buf.getvalue(), "image/webp", "webp"
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue(), "image/jpeg", "jpg"


def _ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def video(c: dict, formato: str = "story") -> bytes:
    """MP4 de ~9 s: gancho → oferta → cierre, con un barrido lento sobre la foto. «story» = vertical para stories y
    reels; «tv» = horizontal 1920×1080 para la pantalla del centro."""
    exe = _ffmpeg()
    if exe is None:
        raise RuntimeError("Este servidor no tiene ffmpeg")
    tv = formato == "tv"
    w, h = FORMATOS["tv"] if tv else FORMATOS["story"]
    escenas = ["gancho", "oferta" if (c.get("oferta") or c.get("foco")) else "cierre", "cierre"]
    # cada escena con una foto distinta: la de la campaña (o la propia), el interior del centro y la fachada
    segunda = "centro-sala" if c["foto"] == "centro-salon" else "centro-salon"
    fotos = [c["foto"], segunda, "centro-fachada"]
    with tempfile.TemporaryDirectory() as tmp:
        entradas = []
        for i, e in enumerate(escenas):
            ruta = os.path.join(tmp, f"e{i}.jpg")
            pb = c.get("foto_bytes") if i == 0 else None
            im = (_apaisado(c, w, h, escena=e, foto=fotos[i], propia=pb) if tv else
                  _vertical(c, w, h, margen_sup=250, margen_inf=380, escena=e, foto=fotos[i], propia=pb))
            im.save(ruta, "JPEG", quality=90)
            entradas += ["-loop", "1", "-t", "3.5", "-framerate", "25", "-i", ruta]
        # Cada escena: ampliada un 8 % y barrida despacio; las tres se funden entre sí medio segundo
        ex, ey = round(w * 0.08), round(h * 0.08)
        zoom = [f"[{i}:v]scale={w + ex}:{h + ey},crop={w}:{h}:x='{ex}*t/3.5':y='{ey}-{ey}*t/3.5',setsar=1,format=yuv420p[v{i}]"
                for i in range(3)]
        mezcla = ("[v0][v1]xfade=transition=fade:duration=0.5:offset=3[x1];"
                  "[x1][v2]xfade=transition=fade:duration=0.5:offset=6[v]")
        salida = os.path.join(tmp, "anuncio.mp4")
        orden = [exe, "-y", "-loglevel", "error", *entradas, "-filter_complex", ";".join(zoom) + ";" + mezcla,
                 "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", "-t", "9.5", salida]
        r = subprocess.run(orden, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            log.error("ffmpeg: %s", r.stderr[-600:])
            raise RuntimeError("No se pudo crear el vídeo")
        return Path(salida).read_bytes()
