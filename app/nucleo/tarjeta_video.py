"""Vídeo personalizado de tarjeta regalo (mp4 vertical 1080×1920) con voz, música y los datos de la tarjeta.

Se genera solo, sin intervención de nadie, a partir de: para quién es, de parte de quién, qué servicios incluye, el
código canjeable de 5 cifras, la fecha y la caducidad.

Piezas:
 · Voz: Google Cloud Text-to-Speech (voz de mujer es-ES, WaveNet) con una cuenta de servicio en la variable
   GOOGLE_TTS_CREDENTIALS (JSON). Se genera por frases para conocer la duración exacta de cada una y ajustar el
   vídeo a la voz. Sin credenciales el vídeo sale sin locución (solo música) y con tiempos estimados.
 · Imagen: vídeo base (chica con la tarjeta), tarjetas roja y amarilla de Selfie Beauty, textos dibujados con Pillow.
 · Sonido: música original (sin derechos) a poco volumen y la voz encima.
Todo con ffmpeg, que en el servidor llega por imageio-ffmpeg.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

log = logging.getLogger("tarjeta_video")

ACTIVOS = Path(__file__).parent / "activos"
VIDEO_DIR = ACTIVOS / "tarjeta_video"
W, H, FPS = 1080, 1920, 30
SAL_W, SAL_H = 720, 1280  # tamaño del MP4 (se dibuja a 1080×1920 y se reduce: gasta menos memoria en el servidor)
HZ = 24000
VOZ_POR_DEFECTO = "es-ES-Wavenet-C"
SERVICIOS_MAX = 12

# ---------------------------------------------------------------- diseños (temas)
# «clasico» es el de siempre. Los otros son para regalar a la pareja (todo el año, no solo San Valentín): cambian el
# fondo de la pantalla final, los colores y los corazones que flotan sobre el vídeo.
TEMAS = {
    "clasico": {"nombre": "Clásico"},
    "pasion": {"nombre": "Pasión", "corazones": ((255, 70, 95), (255, 150, 120), (255, 210, 150)), "n": 16, "titulo": "Un regalo con amor",
               "fondo": ((128, 14, 36), (58, 5, 20)), "bokeh": ((255, 90, 115), (255, 170, 120), (255, 215, 150)),
               "tinta": (255, 241, 230), "oro": (246, 206, 140), "codigo": (255, 214, 150), "logo": (240, 196, 124),
               "capsula": (252, 238, 232, 238), "borde": (214, 92, 108, 255), "rotulo": (186, 30, 58), "nombre_tinta": (96, 22, 44)},
    "romantico": {"nombre": "Romántico", "corazones": ((255, 150, 180), (255, 205, 220), (255, 255, 255)), "n": 18, "titulo": "Un regalo con amor",
                  "fondo": ((253, 232, 236), (238, 186, 204)), "bokeh": ((255, 255, 255), (255, 170, 196), (255, 214, 226)),
                  "tinta": (112, 30, 62), "oro": (176, 92, 116), "codigo": (194, 40, 84), "logo": (178, 96, 116),
                  "capsula": (255, 244, 246, 238), "borde": (232, 150, 176, 255), "rotulo": (204, 56, 98), "nombre_tinta": (110, 34, 66)},
    "elegante": {"nombre": "Elegante", "corazones": ((232, 190, 112), (255, 226, 160), (214, 160, 80)), "n": 12, "titulo": "Un regalo con amor",
                 "fondo": ((30, 24, 36), (8, 6, 12)), "bokeh": ((232, 190, 112), (255, 222, 150), (190, 140, 72)),
                 "tinta": (247, 236, 212), "oro": (216, 176, 100), "codigo": (244, 206, 130), "logo": (222, 180, 104),
                 "capsula": (28, 22, 32, 228), "borde": (216, 176, 100, 255), "rotulo": (232, 190, 112), "nombre_tinta": (250, 240, 218)},
}
TEMA_POR_DEFECTO = "clasico"


def tema_valido(t: str) -> str:
    return t if t in TEMAS else TEMA_POR_DEFECTO


def _corazon(tam: int, color: tuple, alfa: int = 230, desenfoque: float = 0.0) -> Image.Image:
    """Corazón liso dibujado con la curva clásica; con `desenfoque` queda como una luz."""
    import math
    r = tam * 2
    im = Image.new("RGBA", (r, r), (0, 0, 0, 0))
    pts = []
    for k in range(240):
        a = 2 * math.pi * k / 240
        x = 16 * math.sin(a) ** 3
        y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
        pts.append((r / 2 + x * r / 40, r / 2 - y * r / 40 - r * 0.02))
    ImageDraw.Draw(im).polygon(pts, fill=tuple(color[:3]) + (alfa,))
    if desenfoque:
        im = im.filter(ImageFilter.GaussianBlur(desenfoque))
    return im


# ---------------------------------------------------------------- texto de la locución


def nombre_de_pila(nombre: str) -> str:
    """«Encarna López» → «Encarna». La voz nunca dice el apellido (regla de david)."""
    partes = (nombre or "").strip().split()
    return partes[0] if partes else ""


def _lista(items: list[str]) -> str:
    items = [i.strip() for i in items if i and i.strip()]
    if not items:
        return "una experiencia en Selfie Beauty"
    minus = [i[0].lower() + i[1:] if i[:2].lower() == i[:2] or not i[1:2].isupper() else i for i in items]
    if len(minus) == 1:
        return minus[0]
    return ", ".join(minus[:-1]) + " y " + minus[-1]


def _articulo(servicio: str) -> str:
    s = servicio.strip()
    return s if s else "una experiencia"


MUCHOS = 5  # desde aquí se resume por la familia que más se repite


def resumen(servicios: list[str], familia: str = "") -> list[str]:
    """Con muchos servicios se enseña la familia dominante (peluquería, depilación…) y cuántos son."""
    if len(servicios) < MUCHOS:
        return servicios
    if familia:
        return [f"Servicios de {familia}", f"{len(servicios)} servicios incluidos"]
    return [f"{len(servicios)} servicios a tu elección"]


def guion(para: str, de: str, servicios: list[str], familia: str = "") -> list[str]:
    """Cuatro frases de la locución (unos 20 s): para quién, quién regala, qué incluye y la despedida."""
    pila = nombre_de_pila(para)
    de = (de or "").strip() or "alguien que te quiere"
    if len(servicios) >= MUCHOS:
        vale = f"{len(servicios)} servicios de {familia[0].lower() + familia[1:]}" if familia else f"{len(servicios)} servicios a tu elección"
    else:
        vale = _lista([_articulo(s) for s in servicios])
    vale = vale if servicios else "una experiencia en Selfie Beauty"
    return [
        f"Para {pila}.",
        f"Hoy, alguien que te quiere mucho ha pensado en ti. {de[0].upper() + de[1:]} te regala un momento solo para ti, "
        "para que te mimes, te relajes y te sientas especial.",
        f"Vale por {vale}, en Selfie Beauty.",
        "Reserva tu cita cuando quieras, te estaremos esperando con muchísimo cariño. Disfrútalo.",
    ]


def duracion_estimada(frase: str) -> float:
    """Duración aproximada de una frase hablada (sin voz): unas 2,6 palabras por segundo."""
    return max(1.2, len(frase.split()) / 2.6)


# ---------------------------------------------------------------- voz (Google Cloud Text-to-Speech)

_token: dict = {"valor": "", "caduca": 0.0}


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _credenciales() -> dict | None:
    bruto = os.environ.get("GOOGLE_TTS_CREDENTIALS", "").strip()
    if not bruto:
        return None
    try:
        return json.loads(bruto)
    except ValueError:
        log.error("GOOGLE_TTS_CREDENTIALS no es un JSON válido")
        return None


def hay_voz() -> bool:
    return _credenciales() is not None


def _jwt(cred: dict, ahora: int) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    cab = _b64u(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    cuerpo = _b64u(json.dumps({
        "iss": cred["client_email"], "scope": "https://www.googleapis.com/auth/cloud-platform",
        "aud": "https://oauth2.googleapis.com/token", "iat": ahora, "exp": ahora + 3300}).encode())
    firmar = f"{cab}.{cuerpo}".encode()
    clave = serialization.load_pem_private_key(cred["private_key"].encode(), password=None)
    return f"{cab}.{cuerpo}.{_b64u(clave.sign(firmar, padding.PKCS1v15(), hashes.SHA256()))}"


def _acceso(cred: dict) -> str:
    if _token["valor"] and time.time() < _token["caduca"] - 60:
        return _token["valor"]
    r = httpx.post("https://oauth2.googleapis.com/token", timeout=20, data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": _jwt(cred, int(time.time()))})
    r.raise_for_status()
    j = r.json()
    _token.update(valor=j["access_token"], caduca=time.time() + int(j.get("expires_in", 3300)))
    return _token["valor"]


def sintetizar(texto: str) -> bytes:
    """WAV mono 24 kHz de la frase, con la voz de mujer elegida (variable GOOGLE_TTS_VOZ)."""
    cred = _credenciales()
    if cred is None:
        raise RuntimeError("Falta GOOGLE_TTS_CREDENTIALS")
    voz = os.environ.get("GOOGLE_TTS_VOZ", VOZ_POR_DEFECTO)
    r = httpx.post("https://texttospeech.googleapis.com/v1/text:synthesize", timeout=40,
                   headers={"Authorization": f"Bearer {_acceso(cred)}"},
                   json={"input": {"text": texto},
                         "voice": {"languageCode": "es-ES", "name": voz},
                         "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": HZ, "speakingRate": 0.96}})
    r.raise_for_status()
    return base64.b64decode(r.json()["audioContent"])  # WAV con cabecera


def _pcm(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        return w.readframes(w.getnframes())


def locucion(frases: list[str], pausa: float = 0.55, inicio: float = 0.8) -> tuple[bytes | None, list[tuple[float, float]]]:
    """Une las frases en un WAV y devuelve (wav, [(inicio, fin) de cada frase]). Sin voz: (None, tiempos estimados)."""
    tiempos: list[tuple[float, float]] = []
    if not hay_voz():
        t = inicio
        for f in frases:
            d = duracion_estimada(f)
            tiempos.append((t, t + d))
            t += d + pausa
        return None, tiempos
    pcm = bytearray(b"\x00\x00" * int(HZ * inicio))
    for f in frases:
        voz = _pcm(sintetizar(f))
        ini = len(pcm) / 2 / HZ
        pcm += voz
        tiempos.append((ini, len(pcm) / 2 / HZ))
        pcm += b"\x00\x00" * int(HZ * pausa)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(HZ)
        w.writeframes(bytes(pcm))
    return buf.getvalue(), tiempos


# ---------------------------------------------------------------- imagen

def _f(ruta: str, tam: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ACTIVOS / ruta), tam)


ALLURA, SANS, SANSB, PLAY = "Allura-Regular.ttf", "Inter-Regular.otf", "Inter-SemiBold.otf", "PlayfairDisplay.ttf"
_d0 = ImageDraw.Draw(Image.new("RGB", (8, 8)))


def _ajustar(texto: str, fuente: str, ancho: int, tam: int, minimo: int = 24) -> ImageFont.FreeTypeFont:
    while tam > minimo and _d0.textlength(texto, font=_f(fuente, tam)) > ancho:
        tam -= 2
    return _f(fuente, tam)


def _partir(texto: str, fuente: str, ancho: int, tam: int) -> list[str]:
    f = _f(fuente, tam)
    lineas, actual = [], ""
    for p in texto.split():
        prueba = (actual + " " + p).strip()
        if _d0.textlength(prueba, font=f) <= ancho:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = p
    if actual:
        lineas.append(actual)
    return lineas


def _suave(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def tarjeta_con_texto(base: Image.Image, ancho: int, servicios: list[str], y_virtual: float, y_vale: float,
                      y_lista0: float, y_lista1: float) -> Image.Image:
    """Tarjeta de Selfie Beauty (roja o amarilla) con «Virtual», «Vale por:» y los servicios, que se reparten en
    una o dos columnas y bajan de tamaño según cuántos sean."""
    c = base.resize((ancho, int(base.height * ancho / base.width)), Image.LANCZOS)
    d = ImageDraw.Draw(c)
    cw_, ch_ = c.size
    items = [s for s in servicios if s.strip()][:SERVICIOS_MAX] or ["Experiencia Selfie Beauty"]
    n = len(items)
    cols = 1 if n <= 3 else 2
    x0, x1 = int(cw_ * 0.10), int(cw_ * 0.94)
    ancho_col = (x1 - x0) // cols
    tam = int(ch_ * (0.14 if n <= 1 else 0.105 if n <= 2 else 0.085 if n <= 3 else 0.075))
    disponible = int(ch_ * (y_lista1 - y_lista0))
    while True:
        grupos = [items] if cols == 1 else [items[:(n + 1) // 2], items[(n + 1) // 2:]]
        res = []
        for g in grupos:
            ls: list[str] = []
            for it in g:
                ls += _partir(it if n == 1 else "• " + it, SANSB, ancho_col - 10, tam)
            res.append(ls)
        lh = int(tam * 1.2)
        if max(len(r) for r in res) * lh <= disponible or tam <= 14:
            break
        tam -= 2
    blanco = (255, 255, 255, 255)
    d.text((cw_ - int(cw_ * 0.08), int(ch_ * y_virtual)), "Virtual", font=_f(ALLURA, int(ch_ * 0.17)), fill=blanco, anchor="ra")
    d.text((x0, int(ch_ * y_vale)), "Vale por:", font=_f(SANS, int(ch_ * 0.085)), fill=blanco)
    y0 = int(ch_ * y_lista0)
    for ci, ls in enumerate(res):
        for k, linea in enumerate(ls):
            d.text((x0 + ci * ancho_col, y0 + k * lh), linea, font=_f(SANSB, tam), fill=blanco)
    return c


class Escenas:
    """Todo lo que se dibuja sobre el vídeo base, fotograma a fotograma."""

    def __init__(self, para: str, de: str, servicios: list[str], codigo: str, fecha: str, caducidad: str,
                 tiempos: list[tuple[float, float]], tema: str = TEMA_POR_DEFECTO):
        self.para, self.de, self.codigo, self.fecha, self.caducidad = para, de, codigo, fecha, caducidad
        self.tema = tema_valido(tema)
        self.T = TEMAS[self.tema]
        self.t_para = tiempos[0][0] - 0.2
        self.t_de = tiempos[1][0] - 0.1
        self.t_fin = tiempos[3][0] - 0.3
        self.roja = tarjeta_con_texto(Image.open(VIDEO_DIR / "card_red.png").convert("RGBA"), 620, servicios, 0.43, 0.50, 0.64, 0.95)
        self.dorada = tarjeta_con_texto(Image.open(VIDEO_DIR / "card_gold.png").convert("RGBA"), 700, servicios, 0.47, 0.55, 0.66, 0.95)
        logo = Image.open(ACTIVOS / "logos" / "selfie-beauty-blanco.png").convert("RGBA")
        lw = 420
        logo = logo.resize((lw, int(lw * logo.height / logo.width)))
        oro = Image.new("RGBA", logo.size, tuple(self.T.get("logo", (176, 128, 62))) + (255,))
        oro.putalpha(logo.getchannel("A"))
        self.logo = oro
        self.fondo = self._fondo_luces() if self.tema == "clasico" else self._fondo_enamorados()
        self._pila = self._capsula(1590, 110)
        self._depila = self._capsula(1730, 110)
        self._corazones = self._preparar_corazones() if self.tema != "clasico" else []

    @staticmethod
    def _fondo_luces() -> Image.Image:
        """Fondo de luces doradas desenfocadas (bokeh) sobre crema cálido; sin adornos florales."""
        import random
        rnd = random.Random(7)
        im = Image.new("RGB", (W, H))
        px = ImageDraw.Draw(im)
        for y in range(H):
            k = y / H
            px.line((0, y, W, y), fill=(int(226 - 28 * k), int(212 - 34 * k), int(190 - 40 * k)))
        luces = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dl = ImageDraw.Draw(luces)
        for _ in range(46):
            r = rnd.randint(16, 70)
            x, y = rnd.randint(0, W), rnd.randint(0, H)
            dl.ellipse((x - r, y - r, x + r, y + r), fill=(255, rnd.randint(205, 235), rnd.randint(120, 170), rnd.randint(40, 110)))
        luces = luces.filter(ImageFilter.GaussianBlur(9))
        base = im.convert("RGBA")
        base.alpha_composite(luces)
        return base

    def _fondo_enamorados(self) -> Image.Image:
        """Degradado del tema con luces y corazones desenfocados (bokeh)."""
        import random
        rnd = random.Random(11)
        (r0, g0, b0), (r1, g1, b1) = self.T["fondo"]
        im = Image.new("RGB", (W, H))
        px = ImageDraw.Draw(im)
        for y in range(H):
            k = y / H
            px.line((0, y, W, y), fill=(int(r0 + (r1 - r0) * k), int(g0 + (g1 - g0) * k), int(b0 + (b1 - b0) * k)))
        luces = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for n in range(34):
            tam = rnd.randint(30, 110)
            col = self.T["bokeh"][n % 3]
            cor = _corazon(tam, col, rnd.randint(50, 120), desenfoque=7) if n % 2 == 0 else None
            x, y = rnd.randint(-20, W), rnd.randint(-20, H)
            if cor is not None:
                luces.alpha_composite(cor, (x - cor.width // 2, y - cor.height // 2))
            else:
                d = ImageDraw.Draw(luces)
                d.ellipse((x - tam // 2, y - tam // 2, x + tam // 2, y + tam // 2), fill=tuple(col) + (rnd.randint(40, 100),))
        luces = luces.filter(ImageFilter.GaussianBlur(5))
        base = im.convert("RGBA")
        base.alpha_composite(luces)
        return base

    def _preparar_corazones(self) -> list[dict]:
        """Corazones que suben despacio sobre el vídeo; cada uno con su tamaño, ritmo y vaivén."""
        import random
        rnd = random.Random(5)
        res = []
        for n in range(self.T["n"]):
            tam = rnd.randint(26, 72)
            res.append({"img": _corazon(tam, self.T["corazones"][n % 3], rnd.randint(150, 225), desenfoque=0.6),
                        "x": rnd.randint(40, W - 40), "v": rnd.uniform(70, 150), "ph": rnd.uniform(0, 7),
                        "t0": rnd.uniform(0, 9), "amp": rnd.randint(18, 60)})
        return res

    def _capa_corazones(self, im: Image.Image, t: float) -> None:
        import math
        for c in self._corazones:
            ciclo = (H + 200) / c["v"]
            u = ((t + c["t0"]) % ciclo) / ciclo
            y = H + 100 - u * (H + 200)
            x = c["x"] + math.sin(t * 0.9 + c["ph"]) * c["amp"]
            a = min(1.0, u * 5, (1 - u) * 5)
            h = c["img"]
            im.alpha_composite(self._con_alfa(h, max(0.0, a)), (int(x - h.width // 2), int(y - h.height // 2)))

    def _capsula(self, y: int, h: int) -> Image.Image:
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        relleno = self.T.get("capsula", (250, 240, 225, 235))
        borde = self.T.get("borde", (201, 162, 96, 255))
        ImageDraw.Draw(im).rounded_rectangle((90, y, W - 90, y + h), h // 2, fill=relleno, outline=borde, width=3)
        return im

    @staticmethod
    def _texto(im: Image.Image, txt: str, fuente, x: int, y: int, color, alfa: float, ancla: str = "la") -> None:
        if alfa <= 0.01:
            return
        capa = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(capa).text((x, y), txt, font=fuente, fill=tuple(color[:3]) + (int(255 * alfa),), anchor=ancla)
        im.alpha_composite(capa)

    @staticmethod
    def _con_alfa(img: Image.Image, a: float) -> Image.Image:
        c = img.copy()
        c.putalpha(c.getchannel("A").point(lambda v: int(v * a)))
        return c

    def fotograma(self, i: int) -> Image.Image:
        t = i / FPS
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        a = _suave((t - 0.6) / 0.8)
        if a > 0:
            capa = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            capa.alpha_composite(self._con_alfa(self.roja, a), ((W - self.roja.width) // 2, 24 + int((1 - a) * -160)))
            im.alpha_composite(capa)
        a = _suave((t - self.t_para) / 0.8)
        if a > 0:
            im.alpha_composite(self._con_alfa(self._pila, a))
            self._texto(im, "Para:", _f(SANSB, 40), 130, 1645, self.T.get("rotulo", (190, 40, 60)), a, "lm")
            self._texto(im, self.para, _ajustar(self.para, ALLURA, W - 480, 110, 50), 290, 1655, self.T.get("nombre_tinta", (74, 32, 58)), a, "lm")
        a = _suave((t - self.t_de) / 0.8)
        if a > 0:
            im.alpha_composite(self._con_alfa(self._depila, a))
            self._texto(im, "De parte de:", _f(SANSB, 36), 130, 1785, self.T.get("rotulo", (190, 40, 60)), a, "lm")
            self._texto(im, self.de, _ajustar(self.de, ALLURA, W - 520, 100, 44), 385, 1795, self.T.get("nombre_tinta", (74, 32, 58)), a, "lm")
        if self._corazones:
            self._capa_corazones(im, t)
        fin = _suave((t - self.t_fin) / 0.9)
        if fin > 0:
            im.alpha_composite(self._pantalla_final(t, fin))
        return im

    def _pantalla_final(self, t: float, fin: float) -> Image.Image:
        im = self.fondo.copy()
        im.putalpha(int(255 * fin))
        d = ImageDraw.Draw(im)
        if self._corazones:
            self._capa_corazones(im, t)  # detrás de la tarjeta y de los textos
        im.alpha_composite(self._con_alfa(self.dorada, fin), ((W - self.dorada.width) // 2, 130))
        dt = t - (self.t_fin + 0.9)

        def tx(txt, fuente, y, color, retraso):
            self._texto(im, txt, fuente, W // 2, y, color, min(fin, _suave(dt / 0.8 - retraso)), "ma")

        ink, oro = self.T.get("tinta", (62, 48, 28)), self.T.get("oro", (120, 86, 36))
        cod = self.T.get("codigo", (176, 40, 60))
        tx(self.T.get("titulo", "Tienes un regalo"), _f(PLAY, 96), 640, ink, 0.0)
        tx("PARA CANJEARLO", _f(SANS, 40), 820, oro, 0.4)
        tx("Reserva tu cita escribiéndonos", _f(PLAY, 50), 890, ink, 0.6)
        tx("un WhatsApp al", _f(PLAY, 50), 955, ink, 0.6)
        tx("954 42 48 13", _f(SANSB, 84), 1030, ink, 0.9)
        tx("selfie-beauty.com", _f(SANS, 46), 1170, oro, 1.2)
        if self.codigo:
            tx("CÓDIGO", _f(SANS, 34), 1250, oro, 1.5)
            tx(" ".join(self.codigo), _f(SANSB, 92), 1290, cod, 1.5)
        if self.fecha:
            tx("Fecha: " + self.fecha, _f(SANS, 38), 1420, ink, 1.8)
        tx("Caducidad: 3 meses" + (f" ({self.caducidad})" if self.caducidad else ""), _f(SANS, 34), 1470, oro, 1.8)
        im.alpha_composite(self._con_alfa(self.logo, min(fin, _suave(dt / 0.8 - 1.2))), ((W - self.logo.width) // 2, 1560))
        return im


# ---------------------------------------------------------------- montaje

def _ffmpeg() -> str:
    from .anuncios import _ffmpeg as buscar
    exe = buscar()
    if exe is None:
        raise RuntimeError("Este servidor no tiene ffmpeg")
    return exe


def codigo_5() -> str:
    import secrets
    return f"{secrets.randbelow(90000) + 10000}"


_cerrojo = threading.Lock()  # un solo vídeo a la vez: el servidor tiene poca memoria


def generar(para: str, de: str, servicios: list[str], codigo: str = "", fecha: str = "", caducidad: str = "", familia: str = "",
            tema: str = TEMA_POR_DEFECTO) -> bytes:
    """Devuelve el MP4 de la tarjeta. `para` es el nombre completo (en pantalla; la voz solo dice el de pila)."""
    with _cerrojo:
        return _generar(para, de, servicios, codigo, fecha, caducidad, familia, tema)


def _generar(para: str, de: str, servicios: list[str], codigo: str, fecha: str, caducidad: str, familia: str = "",
             tema: str = TEMA_POR_DEFECTO) -> bytes:
    servicios = [s.strip() for s in servicios if s and s.strip()][:SERVICIOS_MAX]
    frases = guion(para, de, servicios, familia)
    wav, tiempos = locucion(frases)
    total = tiempos[-1][1] + 3.6
    esc = Escenas(para, de, resumen(servicios, familia), codigo, fecha, caducidad, tiempos, tema)
    exe = _ffmpeg()
    with tempfile.TemporaryDirectory() as tmp:
        entradas = ["-i", str(VIDEO_DIR / "base.mp4"), "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{SAL_W}x{SAL_H}", "-r", str(FPS), "-i", "-"]
        if wav is not None:
            voz = Path(tmp) / "voz.wav"
            voz.write_bytes(wav)
            entradas += ["-i", str(voz)]
        entradas += ["-stream_loop", "-1", "-i", str(VIDEO_DIR / "musica.m4a")]
        mus = 3 if wav is not None else 2
        vol_musica = 0.30 if wav is not None else 0.8
        fade = f"afade=t=in:d=1.5,afade=t=out:st={total - 2.5:.2f}:d=2.5"
        audio = (f"[2:a]apad,atrim=0:{total:.2f}[vz];[{mus}:a]volume={vol_musica},atrim=0:{total:.2f},{fade}[m];"
                 "[vz][m]amix=inputs=2:duration=longest:normalize=0[a]") if wav is not None else \
                (f"[{mus}:a]volume={vol_musica},atrim=0:{total:.2f},{fade}[a]")
        video = (f"[0:v]scale={SAL_W}:{SAL_H}:force_original_aspect_ratio=increase,crop={SAL_W}:{SAL_H},scale=iw/4:ih/4,gblur=sigma=5,scale={SAL_W}:{SAL_H}[bg];"
                 f"[0:v]scale={SAL_W * 5 // 6}:-2[fg];[bg][fg]overlay={SAL_W // 12}:H-h[b];"
                 f"[b]tpad=stop_mode=clone:stop_duration={int(total) + 2}[bp];[bp][1:v]overlay=0:0:format=auto[v]")
        salida = Path(tmp) / "tarjeta.mp4"
        orden = [exe, "-y", "-loglevel", "error", *entradas, "-filter_complex", video + ";" + audio,
                 "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "24", "-threads", "2", "-filter_threads", "1", "-x264-params", "rc-lookahead=8:sync-lookahead=0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(salida)]
        p = subprocess.Popen(orden, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for i in range(int(total * FPS)):
                p.stdin.write(esc.fotograma(i).resize((SAL_W, SAL_H), Image.LANCZOS).tobytes())
            p.stdin.close()
            err = p.stderr.read()
            p.wait(timeout=300)
        except BrokenPipeError:
            err = p.stderr.read()
            p.wait()
        if p.returncode != 0:
            log.error("ffmpeg: %s", err[-800:].decode(errors="replace"))
            raise RuntimeError(f"No se pudo crear el vídeo de la tarjeta (código {p.returncode}): " + err[-400:].decode(errors="replace"))
        return salida.read_bytes()


def fecha_es(d) -> str:
    return d.strftime("%d/%m/%Y")


_RE_COD = re.compile(r"^\d{5}$")


def codigo_valido(c: str) -> bool:
    return bool(_RE_COD.match(c or ""))


# ---------------------------------------------------------------- API (prueba para administración)

from fastapi import APIRouter, Depends, Response  # noqa: E402

from .api import solo_admin  # noqa: E402

router = APIRouter(prefix="/api/v1/marketing/tarjeta-video", tags=["marketing"])


@router.get("/estado")
def estado(_=Depends(solo_admin)) -> dict:
    return {"voz_configurada": hay_voz(), "voz": os.environ.get("GOOGLE_TTS_VOZ", VOZ_POR_DEFECTO)}


@router.get("/prueba")
def prueba(para: str = "Encarna López", de: str = "tu hermana Inmaculada",
           servicios: str = "Higiene hidra facial", tema: str = TEMA_POR_DEFECTO, _=Depends(solo_admin)) -> Response:
    """Vídeo de ejemplo con datos de muestra para revisar imagen, música y voz (no crea ninguna tarjeta)."""
    from datetime import date, timedelta
    hoy = date.today()
    try:
        mp4 = generar(para, de, [s for s in servicios.split("|") if s.strip()], codigo_5(), fecha_es(hoy),
                      fecha_es(hoy + timedelta(days=91)), tema=tema_valido(tema))
    except httpx.HTTPStatusError as e:  # error de Google: se muestra a administración para poder corregirlo
        log.error("TTS: %s", e.response.text[:500])
        return Response(f"Google TTS {e.response.status_code}: {e.response.text[:600]}", status_code=502, media_type="text/plain")
    except Exception as e:  # noqa: BLE001
        log.exception("tarjeta_video")
        return Response(f"{type(e).__name__}: {str(e)[:600]}", status_code=500, media_type="text/plain")
    return Response(mp4, media_type="video/mp4", headers={"Content-Disposition": 'inline; filename="tarjeta-prueba.mp4"'})
