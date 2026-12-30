"""Genera la web informativa de Selfie Beauty (HTML estático, sin cookies ni scripts de terceros).

Uso:  python web/build.py      → escribe web/site/
El contenido sale de web/contenido.json (tarifas, áreas y reseñas). La reserva real es /reservar/ de la app.
"""
from __future__ import annotations

import json
import re
from datetime import date
import shutil
from html import escape as e
from pathlib import Path
from urllib.parse import quote

AQUI = Path(__file__).parent
SALIDA = AQUI / "site"
DOMINIO = "https://selfie-beauty.com"
APP = "https://app.selfie-beauty.com"   # la app (reservas, traducciones, chat); cambiar al dominio propio (app.selfie-beauty.com) cuando exista
RESERVAR = APP + "/reservar/"
MIS_CITAS = RESERVAR + "mis-citas.html"
TEL, TEL_HUMANO, WA = "+34954424813", "954 424 813", "https://wa.me/34954424813"
MAPS = "https://maps.app.goo.gl/vmDatX7rhQ9mUHW79"
IG, FB = "https://www.instagram.com/selfiebeautysevilla/", "https://www.facebook.com/selfiebeautysevilla"
GOOGLE = "https://www.google.com/maps/place/Centro+de+Est%C3%A9tica+Selfie+Beauty+Sevilla/@37.3877374,-5.9818724,17z"
D = json.loads((AQUI / "contenido.json").read_text(encoding="utf-8"))
P, C, R, ICON = D["P"], D["C"], D["R"], D["ICON"]
T = json.loads((AQUI / "tratamientos.json").read_text(encoding="utf-8"))
SLUG = {"laser": "depilacion-laser", "facial": "estetica-facial", "corporal": "estetica-corporal",
        "bronceado": "bronceado", "peluqueria": "peluqueria", "mirada": "cejas-y-pestanas", "unas": "unas"}
NAV = [("/", "Inicio"), ("/tratamientos/", "Tratamientos"), ("/tarifas/", "Tarifas"), ("/tarjeta-regalo/", "Tarjeta regalo"), ("/centro/", "Centro")]


FOTOS = AQUI / "fotos"
ANCHOS = (480, 960, 1600)


def optimizar_fotos():
    """web/fotos/*.jpg|png|webp -> site/img/<nombre>-<ancho>.webp (3 tamaños, sin ampliar). Sin fotos no hace nada."""
    from PIL import Image, ImageOps
    alts = json.loads((FOTOS / "alt.json").read_text(encoding="utf-8")) if (FOTOS / "alt.json").exists() else {}
    meta = {}
    if not FOTOS.exists():
        return meta
    (SALIDA / "img").mkdir(exist_ok=True)
    for f in sorted(FOTOS.iterdir()):
        if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        im = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
        anchos = [w for w in ANCHOS if w < im.width] + [min(im.width, ANCHOS[-1])]
        for w in dict.fromkeys(anchos):
            r = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS) if w < im.width else im
            r.save(SALIDA / "img" / f"{f.stem}-{w}.webp", "WEBP", quality=78, method=6)
        meta[f.stem] = {"anchos": list(dict.fromkeys(anchos)), "w": anchos[-1], "h": round(im.height * anchos[-1] / im.width), "alt": alts.get(f.stem, "")}
    return meta


def imagen(nombre, sizes="(min-width: 900px) 50vw, 100vw", eager=False):
    """<img> con srcset WebP, tamaño fijo (sin saltos de maquetación) y carga diferida. '' si no hay foto."""
    m = FOTOS_META.get(nombre)
    if not m:
        return ""
    srcset = ", ".join(f"/img/{nombre}-{w}.webp {w}w" for w in m["anchos"])
    return (f'<img src="/img/{nombre}-{m["anchos"][-1]}.webp" srcset="{srcset}" sizes="{sizes}" width="{m["w"]}" height="{m["h"]}" '
            f'alt="{e(m["alt"])}" loading="{"eager" if eager else "lazy"}"{" fetchpriority=high" if eager else ""} decoding="async">')


FOTOS_META: dict = {}


def eur(n):
    return (str(int(n)) if float(n).is_integer() else f"{n:.2f}".replace(".", ",")) + " €"


def minimo(c):
    return min(r[1] for g in c["groups"] for r in P[g])


def wa(texto):
    return f"{WA}?text={quote(texto)}"


def tabla(g):
    filas = P[g]
    laser = len(filas[0]) == 3
    cab = "<th>Zona</th><th class=p>Sesión</th><th class=p>Bono 5 (por sesión)</th>" if laser else "<th>Servicio</th><th class=p>Precio</th>"
    cuerpo = "".join(
        f"<tr><td>{e(r[0])}</td><td class=p>{eur(r[1])}</td>" + (f"<td class=p>{eur(r[2])}</td>" if laser else "") + "</tr>" for r in filas)
    return f'<div class=scroll><table data-tabla><thead><tr>{cab}</tr></thead><tbody>{cuerpo}</tbody></table></div>'


def pagina(ruta, titulo, desc, cuerpo, schema="", indexar=True):
    url = DOMINIO + ruta
    migajas = re.findall(r'<a href="([^"]+)">([^<]+)</a> / ', cuerpo)
    ultima = re.search(r'<div class="crumb">.*? / ([^<]+)</div>', cuerpo)
    if migajas and ultima:
        elementos = [{"@type": "ListItem", "position": i, "name": t, "item": DOMINIO + h} for i, (h, t) in enumerate(migajas, 1)]
        elementos.append({"@type": "ListItem", "position": len(elementos) + 1, "name": ultima.group(1), "item": url})
        schema += '<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": elementos}, ensure_ascii=False) + "</script>"
    nav = "".join(f'<a href="{h}"{" aria-current=page" if (h == ruta or (h != "/" and ruta.startswith(h))) else ""}>{t}</a>' for h, t in NAV)
    fcats = "".join(f'<li><a href="/tratamientos/{SLUG[c["id"]]}/">{c["name"]}</a></li>' for c in C)
    html = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(titulo)}</title><meta name="description" content="{e(desc)}">
<link rel="canonical" href="{url}">{'<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">' if indexar else '<meta name="robots" content="noindex">'}
<meta property="og:type" content="website"><meta property="og:title" content="{e(titulo)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{url}"><meta property="og:locale" content="es_ES"><meta property="og:site_name" content="Selfie Beauty Sevilla"><meta property="og:image" content="{DOMINIO}/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="Selfie Beauty, centro de estética y peluquería en Nervión, Sevilla"><meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{e(titulo)}"><meta name="twitter:description" content="{e(desc)}"><meta name="twitter:image" content="{DOMINIO}/og.png">
<meta name="theme-color" content="#2d1a24"><link rel="icon" href="/marca/favicon-32.png" type="image/png" sizes="32x32"><link rel="apple-touch-icon" href="/marca/apple-touch-icon.png">
<link rel="stylesheet" href="/style.css">{schema}</head><body>
<a class="skip" href="#main">Ir al contenido</a>
<div class="promo">Nueva clienta: 10%<button type="button" class="cond" aria-controls="cond-globo" aria-expanded="false" aria-label="Ver condiciones">*</button> de descuento en tu primera visita. <a href="{RESERVAR}">Reserva online</a> o llama al <a href="tel:{TEL}">{TEL_HUMANO}</a></div>
<header><nav class="nav" aria-label="Principal"><a class="logo" href="/" aria-label="Selfie Beauty Sevilla, inicio"><img src="/marca/logo-negro.png" width="92" height="50" alt="Selfie Beauty"></a>
<button class="menu" id="menu" aria-expanded="false" aria-controls="links">Menú</button><div class="links" id="links">{nav}</div>
<a class="btn" href="{RESERVAR}">Reservar cita</a></nav></header>
<main id="main">{cuerpo}</main>
<footer class="band"><div class="in"><div class="cols">
<div><div class="logo"><img src="/marca/logo-blanco.png" width="110" height="60" alt="Selfie Beauty" loading="lazy"></div><p class="small">Centro de estética y peluquería en Nervión, Sevilla, desde 2003.</p></div>
<div><p class="fh">Tratamientos</p><ul>{fcats}</ul></div>
<div><p class="fh">Centro</p><ul><li><a href="/tecnologia/">Tecnología</a></li><li><a href="/nutricion/">Nutrición</a></li><li><a href="/tarifas/">Tarifas 2026</a></li><li><a href="/tarjeta-regalo/">Tarjeta regalo</a></li><li><a href="/centro/">Cómo llegar</a></li><li><a href="{MIS_CITAS}">Mis citas</a></li></ul></div>
<div><p class="fh">Contacto</p><ul><li><a href="tel:{TEL}">{TEL_HUMANO}</a></li><li><a href="{wa('Hola, quería información')}">WhatsApp {TEL_HUMANO}</a></li><li><a href="mailto:correo@selfie-beauty.com">correo@selfie-beauty.com</a></li><li>C/ Luis Montoto 24, 41018 Sevilla</li><li>L–V 10:00–20:30 · S 9:00–14:30</li></ul></div>
</div><p class="small legal-line">© 2026 Espacios Nervión S.L. · <a href="/aviso-legal/">Aviso legal</a> · <a href="/privacidad/">Privacidad</a> · <a href="/cookies/">Cookies</a> · <a href="{APP}/condiciones-pago">Política de cancelaciones</a></p><div class="redes-pie"><a href="{FB}" target="_blank" rel="noopener" aria-label="Facebook"><svg viewBox="0 0 24 24" width="66" height="66" fill="currentColor" aria-hidden="true"><path d="M13.5 22v-8.2h2.8l.5-3.3h-3.3V8.4c0-.9.4-1.7 1.8-1.7h1.6V3.8c-.3 0-1.3-.2-2.4-.2-2.5 0-4.1 1.5-4.1 4.2v2.7H7.6v3.3h2.8V22z"/></svg></a><a href="{IG}" target="_blank" rel="noopener" aria-label="Instagram"><svg viewBox="0 0 24 24" width="66" height="66" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4.2"/><circle cx="17.3" cy="6.7" r="1" fill="currentColor" stroke="none"/></svg></a></div></div></footer>
<a class="btn wa wafab" href="{wa('Hola, quería información')}" aria-label="Escríbenos por WhatsApp"><svg width="22" height="22" viewBox="0 0 24 24" fill="#fff" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2Zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8s-.4-.1-.6.1-.7.8-.8 1-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.3-.4.2-.4.6-1.3a.4.4 0 0 0 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.7 11.8 11.8 0 0 0 4.5 4c1.7.7 2.3.8 3.2.7a2.7 2.7 0 0 0 1.8-1.3 2.2 2.2 0 0 0 .1-1.3c0-.1-.2-.2-.4-.3Z"/></svg>WhatsApp</a>
<div id="cond-globo" class="cond-globo" role="note" hidden>*Solo para quien se da de alta por la web al reservar su primera cita y no tenía ficha con ese móvil. Se aplica una sola vez, automáticamente, a los servicios de esa primera visita. No válido para bonos. No acumulable con otras ofertas.</div>
<script src="/i18n.js" data-ambito="web" data-api="{APP}" defer></script><script src="/app.js" defer></script><script src="/temporada.js" defer></script><script src="/mascota.js" defer></script><script src="/chat.js" defer></script></body></html>"""
    ruta_fich = SALIDA / ruta.lstrip("/") / "index.html" if ruta != "/404.html" else SALIDA / "404.html"
    ruta_fich.parent.mkdir(parents=True, exist_ok=True)
    ruta_fich.write_text(html, encoding="utf-8")


def migas(*partes):
    pasos = "".join(f'<a href="{h}">{t}</a> / ' for h, t in partes[:-1]) + partes[-1][1]
    return f'<div class="crumb">{pasos}</div>'


SCHEMA_SALON = f"""<script type="application/ld+json">{json.dumps({
    "@context": "https://schema.org", "@type": "BeautySalon", "@id": DOMINIO + "/#salon", "name": "Selfie Beauty Sevilla", "description": "Centro de estética y peluquería en Nervión, Sevilla, desde 2003: depilación láser, estética facial y corporal, peluquería, cejas y pestañas, uñas y nutrición.", "hasMap": MAPS, "areaServed": "Sevilla", "url": DOMINIO + "/",
    "logo": DOMINIO + "/marca/logo-negro.png", "image": DOMINIO + "/og.png", "telephone": TEL, "email": "correo@selfie-beauty.com", "foundingDate": "2003",
    "address": {"@type": "PostalAddress", "streetAddress": "Calle Luis Montoto 24", "postalCode": "41018", "addressLocality": "Sevilla", "addressCountry": "ES"},
    "geo": {"@type": "GeoCoordinates", "latitude": 37.3877374, "longitude": -5.9818724},
    "openingHoursSpecification": [
        {"@type": "OpeningHoursSpecification", "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], "opens": "10:00", "closes": "20:30"},
        {"@type": "OpeningHoursSpecification", "dayOfWeek": "Saturday", "opens": "09:00", "closes": "14:30"}],
    "sameAs": [IG, FB], "priceRange": "€€"}, ensure_ascii=False)}</script>"""



def visita():
    return f"""<section class="band plum"><div class="in split"><div><h2>En el corazón de Nervión</h2>
<p><b>Calle Luis Montoto, 24 · 41018 Sevilla</b><br>Lunes a viernes de 10:00 a 20:30<br>Sábados de 9:00 a 14:30 · Domingo cerrado</p>
<p><a href="tel:{TEL}">{TEL_HUMANO}</a> · correo@selfie-beauty.com</p>
<div class="row"><a class="btn" href="{MAPS}">Cómo llegar</a><a class="btn ghost" href="tel:{TEL}">Llamar</a></div>
<div class="visita-foto">{imagen("centro-fachada", "(min-width: 900px) 540px, 100vw")}</div></div>
<div><iframe title="Mapa del centro" loading="lazy" referrerpolicy="no-referrer-when-downgrade" class="mapa" src="https://www.openstreetmap.org/export/embed.html?bbox=-5.9850%2C37.3860%2C-5.9790%2C37.3895&amp;layer=mapnik&amp;marker=37.3877374%2C-5.9818724"></iframe></div></div></section>"""


def tarjetas():
    return "".join(
        f'<a class="card" href="/tratamientos/{SLUG[c["id"]]}/">{imagen(SLUG[c["id"]], "(min-width: 900px) 280px, 90vw") or f'<div class="ic">{ICON[c["id"]]}</div>'}<h3>{c["name"]}</h3><p class="muted small">{c["short"]}</p><div class="from">Desde {eur(minimo(c))}</div></a>' for c in C)


# Testimonios en vídeo de clientas: lista de (titulo, url del .mp4 o .webm en web/assets). Vacía mientras no haya vídeos propios.
TESTI_VIDEOS: list = [("Testimonio 1", "/testimonios/cuerpo-firme-1.mp4"), ("Testimonio 2", "/testimonios/cuerpo-firme-2.mp4")]


def testimonios_video():
    if not TESTI_VIDEOS:
        return ""
    vids = "".join(f'<figure class="rev"><video controls preload="none" playsinline poster="{e(u[:-4])}.webp" src="{e(u)}"></video><figcaption class="muted small">{e(t)}</figcaption></figure>' for t, u in TESTI_VIDEOS)
    return f'<details class="testi"><summary class="btn ghost">Testimonios</summary><div class="revs">{vids}</div></details>'


def cuerpo_firme():
    tec = "".join(f"<li>{e(t)}</li>" for t in ["Body Sculpt", "Ondas de choque", "Cavitación", "Mesoterapia virtual", "Radiofrecuencia", "Criolipólisis", "Maderoterapia", "Presoterapia", "Metaloterapia"])
    faq = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in [
        ("¿Veré resultados inmediatos?", "Notarás mejoras desde las primeras sesiones, pero los resultados se aprecian de forma gradual a lo largo del programa. Dependen de cada persona."),
        ("¿El tratamiento es doloroso?", "Es prácticamente indoloro. Algunas tecnologías dan una ligera sensación de calor o de frío, pero en general es cómodo y relajante."),
        ("¿Puedo hacerlo si tengo alguna alergia?", "Antes de empezar hacemos una valoración personalizada para conocer tu historial y descartar contraindicaciones. Si tienes alguna alergia, cuéntanoslo para adaptar el tratamiento."),
        ("¿Puedo comer antes y después?", "Sí, no hay restricciones específicas. Te recomendamos una dieta equilibrada y ejercicio para potenciar los resultados.")])
    return f"""<section class="band" id="cuerpo-firme"><div class="in split top"><div><p class="kick-dark">Programa de 5 semanas</p><h2>Método Cuerpo Firme</h2>
<p>Un programa para tonificar y reafirmar glúteos, brazos, piernas y abdomen. Combinamos hasta cuatro tecnologías en la misma sesión y lo personalizamos según las zonas que quieras trabajar.</p>
<ul class="chips">{tec}</ul>
<h3>¿Quién puede hacerlo?</h3>
<ul class="list"><li>Mujeres y hombres mayores de 18 años</li><li>Que quieran tonificar y reafirmar la piel de glúteos, brazos, piernas y abdomen</li><li>Que busquen mejorar la apariencia de la celulitis</li><li>Con expectativas realistas y sin contraindicaciones médicas para las tecnologías</li></ul>
<div class="row"><a class="btn" href="{RESERVAR}">Reservar cita</a><a class="btn wa" href="{wa('Hola, quería información sobre el Método Cuerpo Firme')}">Pedir información</a></div>
{testimonios_video()}</div>
<div><div class="seccion-foto">{imagen("estetica-corporal", "(min-width: 900px) 560px, 100vw")}</div><h3>Preguntas frecuentes</h3>{faq}<p class="note">Los resultados varían de una persona a otra. Valoramos tu caso antes de empezar.</p></div></div></section>"""


def barros():
    mat = "".join(f"<li>{e(t)}</li>" for t in ["Marrón natural", "Rojo natural", "Extra rojo", "Mix nutritivo"])
    ing = "".join(f"<li>{e(t)}</li>" for t in ["Lawsonia inermis (henna)", "Nuez", "Árnica montana", "Glicina de soja", "Althea officinalis", "Medicago sativa", "Cebada", "Tilia"])
    return f"""<section class="band blush2" id="barros"><div class="in split top"><div><p class="kick-dark">Color vegetal · Peluquería</p><h2>Barros</h2>
<p>Iluminadores de origen vegetal y tratamiento de coloración. Es un tratamiento versátil para hacer color 100 % natural, que ilumina y reestructura el cabello, y que además permite servicios de bienestar para cuidar el cuero cabelludo y las manos, gracias a su textura de barro.</p>
<p>Trabajamos con la línea NYCE Cosmetics, una marca italiana de cosmética capilar con fórmulas eco-friendly e ingredientes naturales.</p>
<div class="row"><a class="btn" href="{RESERVAR}">Reservar cita</a><a class="btn ghost" href="/tratamientos/peluqueria/">Ver peluquería</a></div></div>
<div><div class="seccion-foto">{imagen("peluqueria", "(min-width: 900px) 560px, 100vw")}</div><h3>Matices</h3><ul class="chips">{mat}</ul><h3>Ingredientes</h3><ul class="chips">{ing}</ul></div></div>
</section>"""


def novedades():
    return f"""<section class="band" id="novedades"><div class="in"><h2>Novedades</h2>
<div class="grid">
<a class="card nov nov-foto" href="{wa('Hola, quería información sobre el láser LEAXER')}">{imagen("leaxer", "(min-width: 700px) 320px, 100vw")}<div class="nov-txt"><span class="tag">Nuevo</span><h3>Láser LEAXER</h3><p class="muted small">La nueva era del rejuvenecimiento facial. LEAXER es nuestra tecnología láser de nueva generación (fraccionado, no ablativo, de 1470 nm) para cuidar y mejorar el aspecto de la piel.</p><ul class="list small"><li>Rejuvenecimiento facial</li><li>Mejora de manchas y tono irregular</li><li>Marcas, cicatrices y estrías</li><li>Mejora de la textura y la firmeza de la piel</li></ul><div class="from">Pregúntanos por WhatsApp →</div></div></a>
</div></div></section>"""


def inicio():
    revs = "".join(
        f'<figure class="rev"><div class="stars" aria-label="5 estrellas">★★★★★</div><blockquote>{e(t)}</blockquote><figcaption class="muted small">{e(n)} · Google</figcaption></figure>' for n, t in R)
    cuerpo = f"""<section class="hero band"><div class="in grid2"><div><img class="hero-logo" src="/marca/logo-blanco.png" width="150" height="82" alt="Selfie Beauty">
<p class="kick">Centro de estética y peluquería · Nervión, Sevilla · desde 2003</p>
<h1>Tu centro de belleza de confianza en <span class="g">Nervión</span></h1>
<p>Depilación láser, estética facial y corporal, peluquería, mirada y uñas, en un mismo sitio y con más de 20 años de experiencia.</p>
<div class="row"><a class="btn" href="{RESERVAR}">Reservar cita</a><a class="btn wa" href="{wa('Hola, quería información')}">Escríbenos por WhatsApp</a></div>
<div class="facts"><div><b>2003</b><span>abrimos en Nervión</span></div><div><b>+700</b><span>reseñas en Google</span></div><div><b>7</b><span>áreas de tratamiento</span></div></div></div>
<div class="hero-foto"><img src="/marca/cara-portada.webp" width="1600" height="1067" alt="Mujer joven tocándose suavemente la mejilla, con la piel luminosa" fetchpriority="high" decoding="async"></div></div></section>
{novedades()}
<section class="band"><div class="in"><h2>Qué hacemos</h2><p class="muted">Elige un área para ver tratamientos, precios y preguntas frecuentes.</p><div class="grid">{tarjetas()}</div><p class="mt"><a href="/tarifas/">Ver todas las tarifas 2026 →</a></p></div></section>
{cuerpo_firme()}{barros()}
<section class="band blush"><div class="in split"><div><h2>Pregunta y reserva por WhatsApp</h2>
<p>Escríbenos al {TEL_HUMANO}. Te contesta el asistente de Selfie Beauty: te dice precios y huecos libres y te deja la cita hecha. Si hace falta, te pasa con el equipo.</p>
<ul class="list"><li>Precios y tratamientos al momento</li><li>Huecos reales de la agenda</li><li>Recordatorio de tu cita el día antes</li></ul>
<div class="row"><a class="btn wa" href="{wa('Hola, quiero pedir cita')}">Abrir WhatsApp</a><a class="btn ghost" href="{RESERVAR}">Prefiero reservar en la web</a></div></div>
<div class="phone"><div class="screen"><div class="wah"><i>S</i><div><b>Selfie Beauty</b><br><span>en línea</span></div></div><div class="msgs">
<div class="m c">Hola! tenéis hueco el jueves por la tarde para semipermanente?</div><div class="m a">¡Hola, Lucía! 👋 El jueves tengo a las 17:30 y a las 18:15. ¿Te reservo alguna?</div><div class="m c">17:30 perfecto</div><div class="m a">Hecho: jueves a las 17:30. Te escribo el día antes para recordártela.</div></div></div><p class="note">Conversación de ejemplo.</p></div></div></section>
<section class="band"><div class="in split"><div class="gift"><img src="/marca/tarjeta-regalo.webp" width="1004" height="650" alt="Tarjeta regalo Selfie Beauty" loading="lazy"></div>
<div><span class="badge">Nueva clienta</span><h2>10%<button type="button" class="cond" aria-controls="cond-globo" aria-expanded="false" aria-label="Ver condiciones">*</button> de descuento en tu primera visita</h2><p>Reserva online tu primera cita y date de alta.</p><div class="row"><a class="btn" href="{RESERVAR}">Reservar mi primera cita</a><a class="btn ghost" href="/tarjeta-regalo/">Regalar una tarjeta</a></div></div></div></section>
<section class="band blush2"><div class="in"><h2>Lo que dicen nuestras clientas</h2><p class="muted">Reseñas publicadas en Google.</p><div class="revs" id="revs" tabindex="0" aria-label="Reseñas">{revs}</div>
<div class="row"><button class="chip" id="rprev" aria-label="Reseña anterior">←</button><button class="chip" id="rnext" aria-label="Reseña siguiente">→</button><a href="{GOOGLE}">Ver todas en Google</a></div></div></section>{visita()}"""
    pagina("/", "Selfie Beauty Sevilla | Estética y peluquería en Nervión",
           "Centro de estética y peluquería en Nervión, Sevilla, desde 2003. Láser, facial, corporal, peluquería, cejas, pestañas y uñas. Reserva online o por WhatsApp.", cuerpo, SCHEMA_SALON)


def tratamientos():
    cuerpo = f'<section class="band"><div class="in">{migas(("/", "Inicio"), ("", "Tratamientos"))}<h1>Tratamientos</h1><p class="muted">Seis áreas, un mismo equipo. Entra en cada una para ver qué incluye y sus precios. ¿Curiosidad por los equipos? Mira la <a href="/tecnologia/">tecnología que usamos</a>.</p><div class="grid mt">{tarjetas()}</div></div></section>'
    pagina("/tratamientos/", "Tratamientos de estética y peluquería en Sevilla | Selfie Beauty",
           "Depilación láser, estética facial y corporal, peluquería, cejas y pestañas y uñas en Nervión, Sevilla. Consulta qué incluye cada tratamiento y sus precios.", cuerpo)
    for c in C:
        ruta = f"/tratamientos/{SLUG[c['id']]}/"
        faq = ""
        preguntas = list(c["faq"]) + T["faq_extra"].get(c["id"], [])
        if preguntas:
            faq = "<h2>Preguntas frecuentes</h2>" + "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in preguntas)
        area = T["areas"].get(c["id"], {"intro": "", "items": []})
        detalle = ""
        if area["items"]:
            detalle = "<h2>Qué hacemos</h2>" + (f"<p>{e(area['intro'])}</p>" if area["intro"] else "") + "".join(
                f"<details><summary>{e(n)}</summary><p>{e(t)}</p></details>" for n, t in area["items"])
        tablas = "".join(f"<h3>{e(g)}</h3>{tabla(g)}" for g in c["groups"])
        cuerpo = f"""<section class="band blush"><div class="in split"><div>{migas(("/", "Inicio"), ("/tratamientos/", "Tratamientos"), ("", c["name"]))}<h1>{e(c["title"])}</h1><p>{e(c["short"])}</p>
<div class="row"><a class="btn" href="{RESERVAR}">Reservar cita</a><a class="btn wa" href="{wa('Hola, quería información sobre ' + c['name'].lower())}">Preguntar por WhatsApp</a></div></div>
<div class="box"><h2 class="h3">Qué incluye</h2><ul class="list">{''.join(f'<li>{e(i)}</li>' for i in c['incl'])}</ul><p class="from">Desde {eur(minimo(c))}</p></div></div></section>
<section class="band"><div class="in split top"><div>{imagen(SLUG[c['id']], eager=False)}{''.join(f'<p>{e(p)}</p>' for p in c['body'])}{detalle}{faq}</div><div>{tablas}<p class="note">Precios con IVA incluido. Tarifas 2026.</p></div></div></section>{visita()}"""
        desc = f"{c['short'].rstrip('.')}. Precios y reserva en Selfie Beauty, Nervión (Sevilla)."
        if len(desc) > 160:
            desc = f"{c['short'].rstrip('.')}. Precios y reserva en Nervión, Sevilla."
        if len(desc) > 160:
            desc = c["short"]
        servicio = '<script type="application/ld+json">' + json.dumps({
            "@context": "https://schema.org", "@type": "Service", "name": c["title"], "serviceType": c["name"],
            "provider": {"@id": DOMINIO + "/#salon"}, "areaServed": "Sevilla", "url": DOMINIO + ruta,
            "offers": {"@type": "AggregateOffer", "lowPrice": minimo(c), "priceCurrency": "EUR"}}, ensure_ascii=False) + "</script>"
        pagina(ruta, f"{c['title']} | Selfie Beauty", desc, cuerpo, servicio)


def tecnologias():
    items = "".join(f"<details><summary>{e(n)}</summary><p>{e(t)}</p></details>" for n, t in T["tecnologias"])
    cuerpo = f'''<section class="band"><div class="in">{migas(("/", "Inicio"), ("", "Tecnología"))}<h1>Tecnología que usamos</h1>
<p class="muted">Combinamos aparatología y manos. Te explicamos qué es cada equipo y para qué sirve, y te proponemos el que encaja con tu caso tras valorarte.</p>
<div class="galeria dos">{imagen("depilacion-laser", "(min-width: 900px) 430px, 50vw")}{imagen("estetica-corporal", "(min-width: 900px) 430px, 50vw")}</div><h2 class="mt">Equipos y técnicas</h2><div>{items}</div>
<p class="note">Los resultados varían de una persona a otra. Esta información no sustituye una consulta médica.</p>
<div class="row mt"><a class="btn" href="{RESERVAR}">Reservar cita</a><a class="btn wa" href="{wa('Hola, quería información sobre vuestra tecnología')}">Preguntar por WhatsApp</a></div></div></section>{visita()}'''
    pagina("/tecnologia/", "Tecnología estética en Sevilla | Selfie Beauty",
           "Hydrafacial, Dermapen, radiofrecuencia, presoterapia, Body Sculpt y más. Qué es cada tecnología y para qué sirve, en Nervión, Sevilla.", cuerpo)


def nutricion():
    cuerpo = f"""<section class="band blush"><div class="in narrow">{migas(("/", "Inicio"), ("", "Nutrición"))}<h1>Nutricionista en Nervión, Sevilla</h1>
<p>Consulta de nutrición con Efrén Bergmann, dietista y farmacéutico. Una relación más sana con la comida, sin dietas milagro.</p>
<div class="row"><a class="btn wa" href="{wa('Hola, quería pedir cita de nutrición')}">Pedir cita por WhatsApp</a></div></div><div class="galeria">{imagen("centro-sala", "(min-width: 900px) 880px, 100vw")}</div></div></section>
<section class="band"><div class="in narrow"><h2>Cómo trabajamos</h2>
<p>Buscamos el equilibrio entre lo que te apetece comer y lo que tu cuerpo necesita. Todos los nutrientes cuentan, y la clave está en la proporción y en los hábitos.</p>
<p>No es solo bajar de peso. También acompañamos a quien quiere comer mejor con colesterol, azúcar o tensión altos, o con alergias e intolerancias. En estos casos el cambio de alimentación complementa siempre el seguimiento de tu médico.</p>
<p>Además desmontamos mitos habituales, como el miedo a las grasas o la prohibición de comer fruta después de cenar.</p>
<h2>Tarifas</h2>
<div class=scroll><table><thead><tr><th>Servicio</th><th>Precio</th></tr></thead><tbody><tr><td>Primera visita</td><td><b>15 €</b></td></tr><tr><td>Bono mensual</td><td><b>30 €</b></td></tr><tr><td>Bono trimestral</td><td><b>80 €</b></td></tr><tr><td>Bono semestral</td><td><b>150 €</b></td></tr></tbody></table></div>
<p class="note">Con los bonos, visitas cada dos semanas. IVA incluido.</p></div></section>{visita()}"""
    pagina("/nutricion/", "Nutricionista en Nervión, Sevilla | Selfie Beauty",
           "Consulta de nutrición con un dietista y farmacéutico en Nervión, Sevilla. Primera visita 15 €. Pide cita por WhatsApp.", cuerpo)


def tarifas():
    tabs = "".join(f'<button data-t="{e(g)}" aria-pressed="false">{e(g)}</button>' for g in P)
    secs = "".join(f'<section class="grupo" id="{e(g.lower().replace(" ", "-"))}" data-g="{e(g)}"><h2>{e(g)}</h2>{tabla(g)}</section>' for g in P)
    cuerpo = f"""<section class="band"><div class="in">{migas(("/", "Inicio"), ("", "Tarifas"))}<h1>Tarifas 2026: precios de estética y peluquería</h1><p class="muted">Vigentes desde octubre de 2026. IVA incluido.</p>
<div class="buscar"><label for="pq">Buscar un servicio</label><input id="pq" type="search" placeholder="Por ejemplo: ingles, balayage, lifting"></div>
<div class="tabs" id="tabs" role="group" aria-label="Categorías">{tabs}</div><div id="pout">{secs}</div><p id="sin" hidden>No encontramos ese servicio. <a href="{wa('Hola, ¿cuánto cuesta un servicio?')}">Pregúntanos por WhatsApp</a>.</p>
<div class="row mt"><a class="btn" href="{RESERVAR}">Reservar cita</a></div></div></section>"""
    pagina("/tarifas/", "Tarifas 2026 de estética y peluquería | Selfie Beauty", "Precios de depilación láser y con cera, estética facial y corporal, peluquería, mirada, uñas y bronceado en Selfie Beauty, Nervión (Sevilla).", cuerpo)


def regalo():
    cuerpo = f"""<section class="band"><div class="in split"><div>{migas(("/", "Inicio"), ("", "Tarjeta regalo"))}<h1>Regala un rato para ella</h1>
<p>Elige un importe o un tratamiento concreto. La recoges en el centro o te la mandamos por WhatsApp lista para regalar.</p>
<form id="gform" class="gform" novalidate>
<p class="fl">Importe</p><div class="row" id="gamt" role="group" aria-label="Importe">{''.join(f'<button type="button" class="chip" data-g="{v}" aria-pressed="{str(v == 100).lower()}">{v} €</button>' for v in (25, 50, 75, 100, 150, 200))}</div>
<details class="gsel" id="gsel"><summary id="gsum">Vale por: elige uno o varios servicios (opcional)</summary><input type="search" id="gq" class="gq" placeholder="Buscar un servicio (por ejemplo: láser, mechas, facial)" aria-label="Buscar un servicio"><div id="glist" class="glist">Cargando servicios…</div></details>
<div class="buscar"><label for="gto">Para quién es</label><input id="gto" name="para" autocomplete="off" required maxlength="120" placeholder="Nombre y apellidos de quien la recibe"></div>
<div class="buscar"><label for="gde">De parte de</label><input id="gde" name="de" autocomplete="off" required maxlength="120" placeholder="Por ejemplo: tu hermana Inmaculada"></div>
<div class="buscar"><label for="gmov">Tu móvil (danos tu número, te mandamos el vídeo y tú se lo envías)</label><input id="gmov" name="movil" type="tel" autocomplete="tel" required maxlength="20" placeholder="6XX XX XX XX"></div>
<input type="text" name="campo_trampa" id="gtrampa" tabindex="-1" autocomplete="off" aria-hidden="true" style="position:absolute;left:-9999px">
<div class="row"><button class="btn" id="gpay" type="submit">Pagar y regalar</button><a class="btn wa ghost" id="gbtn" href="{wa('Hola, quiero una tarjeta regalo de 100 €')}">Pedirla por WhatsApp</a></div>
<p class="note" id="gmsg" role="status">Una vez pagada, la tarjeta se manda por WhatsApp, con su vídeo personalizado con voz, al número que pongas. Caduca a los 3 meses y se canjea con su código al reservar o en el centro.</p></form>
<h2 class="mt">Cómo funciona</h2><ol class="list"><li>Elige el importe, o dinos el tratamiento que quieres regalar.</li><li>Nos escribes por WhatsApp o pasas por el centro, en la calle Luis Montoto 24.</li><li>La recoges o te la mandamos lista para regalar. Se canjea en cualquier tratamiento de peluquería o estética.</li></ol></div>
<div><figure class="gmuestra"><video id="gmv" controls playsinline preload="none" poster="/marca/tarjeta-muestra.webp" width="720" height="1280" aria-label="Vídeo de muestra de una tarjeta regalo con voz"></video><figcaption>Ejemplo de tarjeta regalo (con nombres inventados): una vez pagada, se manda por WhatsApp al número que pongas.</figcaption></figure>{imagen("centro-sala", "(min-width: 900px) 560px, 100vw")}</div></div></section>"""
    pagina("/tarjeta-regalo/", "Tarjeta regalo de estética y peluquería | Selfie Beauty", "Regala una tarjeta regalo de Selfie Beauty, centro de estética y peluquería en Nervión (Sevilla). Pídela por WhatsApp o en el centro.", cuerpo)


def centro():
    cuerpo = f"""<section class="band"><div class="in narrow">{migas(("/", "Inicio"), ("", "Centro"))}<h1>Más de 20 años cuidando de ti en Nervión</h1>
<div class="galeria">{imagen("centro-fachada", "(min-width: 900px) 880px, 100vw", eager=True)}</div>
<p>Selfie Beauty es un centro de estética y peluquería de barrio, con un equipo de cinco profesionales y clientas que vienen desde hace años. Aquí te puedes hacer las uñas, el color y el láser en la misma tarde.</p>
<h2>Nuestra historia</h2>
<ul class="list"><li><b>2003.</b> Abrimos en Nervión, en la calle Luis Montoto, con estética básica.</li><li><b>2008.</b> Reformamos el centro por completo para añadir la peluquería.</li><li><b>2019.</b> Dejamos la franquicia con la que trabajábamos y pasamos a la estética avanzada, para ofrecer lo que nos pedían las clientas.</li><li><b>2020.</b> Nace nuestra propia identidad: Selfie Beauty.</li></ul>
<div class="galeria dos">{imagen("centro-sala", "(min-width: 900px) 430px, 50vw")}{imagen("centro-salon", "(min-width: 900px) 430px, 50vw")}</div>
<h2>Cómo trabajamos</h2>
<p>Investigación, tecnología y calidad en el servicio. Empezamos con una valoración personalizada y te aconsejamos el tratamiento que mejor te va, con una idea de la belleza natural y armoniosa. El equipo se forma de forma continua y trabaja con aparatología moderna y los más altos estándares de seguridad.</p></div></section>{visita()}"""
    pagina("/centro/", "Centro de estética en Nervión, Sevilla | Selfie Beauty", "Selfie Beauty está en la calle Luis Montoto 24, en Nervión (Sevilla), desde 2003. Conoce nuestra historia, el horario de lunes a sábado y cómo llegar.", cuerpo, SCHEMA_SALON)


def legal(ruta, titulo, desc, html):
    pagina(ruta, f"{titulo} | Selfie Beauty Sevilla", desc, f'<section class="band legal"><div class="in narrow">{migas(("/", "Inicio"), ("", titulo))}<h1>{titulo}</h1>{html}</div></section>')


def legales():
    legal("/privacidad/", "Política de privacidad", "Cómo usa Selfie Beauty tus datos: solo para atenderte y gestionar tus citas. Puedes verlos, corregirlos o borrarlos cuando quieras.", f"""
<p class="lead">En pocas palabras: usamos tus datos solo para atenderte y gestionar tus citas, y puedes verlos, corregirlos o pedir que los borremos cuando quieras.</p>
<h2>Quiénes somos</h2><p>Espacios Nervión S.L., NIF B90429291, calle Luis Montoto 24, 41018 Sevilla. Escríbenos a correo@selfie-beauty.com o llama al {TEL_HUMANO}.</p>
<h2>Qué datos usamos y para qué</h2>
<p>Si reservas en la web o nos escribes por WhatsApp, usamos tu nombre, móvil y correo, el contenido de tus mensajes y los datos de tu cita. Es para responderte, reservar, cambiar o anular tu cita y enviarte la confirmación y el recordatorio. Nos basamos en que nos pides ese servicio (art. 6.1.b RGPD).</p>
<p>En WhatsApp te atiende primero un asistente automático con inteligencia artificial. No toma decisiones sobre ti y siempre puedes pedir que te atienda una persona del equipo.</p>
<p>Si nos llamas por teléfono, la llamada puede atenderla ese mismo asistente, que habla con voz de inteligencia artificial. Guardamos la transcripción de esa conversación y su audio (el audio, hasta 30 días) para atenderte, reservar tu cita y poder revisar lo que se habló. Las llamadas que atiende una persona del equipo pueden grabarse y se guardan en nuestra centralita telefónica. Puedes pedir que te atienda una persona en cualquier momento.</p>
<p>Si ya eres clienta, podemos enviarte por WhatsApp o correo información de servicios parecidos a los que has usado (art. 21.2 LSSI y art. 6.1.f RGPD). Puedes darte de baja cuando quieras: avísanos o desmárcalo en Mi cuenta. Para otro tipo de ofertas te pedimos antes tu permiso. No te pedimos datos de salud por WhatsApp: si hacen falta para un tratamiento, los recogemos en el centro con tu consentimiento por escrito.</p>
<h2>Quién nos ayuda con ellos</h2><ul class="list"><li>Meta Platforms Ireland Ltd. (WhatsApp), para enviar y recibir los mensajes.</li><li>Zadarma, nuestra centralita telefónica, y Retell AI, el servicio de voz con inteligencia artificial que atiende algunas llamadas.</li><li>Anthropic, el modelo de inteligencia artificial que redacta las respuestas por WhatsApp y por teléfono, también las del chat de la web (esos mensajes del chat web no los guardamos).</li><li>Koibox, nuestro programa de agenda y fichas.</li><li>Railway Corporation, el alojamiento del asistente y de la reserva online.</li><li>Dropbox, donde guardamos copias de seguridad cifradas.</li><li>Google, para guardar tu contacto en la agenda de contactos del centro.</li><li>Redsys y nuestro banco, para cobrar con tarjeta los pagos online. No guardamos los datos de tu tarjeta.</li></ul>
<p>Algunos pueden tratar datos fuera del Espacio Económico Europeo, siempre con las garantías del RGPD: el Marco de Privacidad de Datos UE-EE. UU. o las cláusulas contractuales tipo de la Comisión Europea.</p>
<h2>Cuánto tiempo los guardamos</h2><p>Los mensajes del asistente se borran a los 90 días. Los datos de tus citas, mientras seas clienta y, después, durante los plazos que marca la ley.</p>
<h2>Tus derechos</h2><p>Puedes pedir acceso, rectificación, supresión, oposición, limitación y portabilidad escribiendo a correo@selfie-beauty.com. Si crees que no hemos tratado bien tus datos, puedes reclamar ante la Agencia Española de Protección de Datos (<a href="https://www.aepd.es">aepd.es</a>). Los menores de 14 años necesitan la autorización de sus padres o tutores.</p>
<p class="note">Última actualización: diciembre de 2026.</p>""")
    legal("/aviso-legal/", "Aviso legal", "Aviso legal de la web de Selfie Beauty: datos del titular, Espacios Nervión S.L., condiciones de uso y contacto.", f"""
<p>Esta web es titularidad de Espacios Nervión S.L., NIF B90429291, con domicilio en la calle Luis Montoto 24, 41018 Sevilla. Contacto: correo@selfie-beauty.com · {TEL_HUMANO}.</p>
<p>Inscrita en el Registro Mercantil de Sevilla, tomo 6703, libro de la sección general de Sociedades, folio 75, sección 8, hoja SE-121525, inscripción 1.ª.</p>
<p>Los contenidos de la web (textos, imágenes y marcas) son de su titular o se usan con permiso. Los precios son con IVA incluido y pueden cambiar; vale el que se confirme al reservar.</p>
<p>Los enlaces a webs de terceros se ofrecen como ayuda y no nos hacemos responsables de su contenido.</p>
<p>Este aviso legal se rige por la legislación española. Para cualquier controversia serán competentes los juzgados y tribunales de Sevilla, salvo que la ley atribuya otro fuero a las personas consumidoras.</p>""")
    legal("/cookies/", "Política de cookies", "Política de cookies de la web de Selfie Beauty: no usa cookies ni rastreadores de terceros, así que no necesitas aceptar nada.", """
<p>Esta web informativa no usa cookies ni herramientas de medición de terceros, así que no pide que las aceptes.</p>
<p>Para que la web funcione a tu gusto, guarda en tu navegador unos pocos datos propios, sin enviarlos a terceros: el idioma que eliges, una copia de las traducciones y de los adornos de temporada para que carguen más rápido, la posición del botón del chat y si ya se ha mostrado su saludo. No sirven para identificarte ni para publicidad y puedes borrarlos desde los ajustes de tu navegador.</p>
<p>El mapa de la página del centro lo sirve OpenStreetMap y los botones de reservar te llevan a nuestra aplicación de reservas, que se rige por la <a href="/privacidad/">política de privacidad</a>.</p>""")


def conocimiento():
    """Texto público que usa el chat de la web para contestar (precios, horarios, tratamientos). Sin datos privados."""
    L = ["CENTRO: Selfie Beauty (Espacios Nervión S.L.), centro de estética y peluquería en Nervión, Sevilla, desde 2003.",
         "DIRECCIÓN: C/ Luis Montoto 24, 41018 Sevilla.",
         "HORARIO: lunes a viernes 10:00-20:30; sábados 9:00-14:30; domingo cerrado.",
         f"CONTACTO: teléfono {TEL_HUMANO}; WhatsApp {TEL_HUMANO}; correo correo@selfie-beauty.com.",
         "RESERVAS: online en la página /reservar/ de la web, por WhatsApp o por teléfono.",
         "TARJETA REGALO: importes de 25, 50, 75, 100, 150 o 200 €, con los servicios que se quieran regalar; se pide en la web (con pago online y vídeo personalizado), por WhatsApp o en el centro.",
         "", "TRATAMIENTOS:"]
    for c in D["C"]:
        L.append(f"- {c['name']}: {c['short']} " + " ".join(c.get("body", [])))
        if c.get("incl"):
            L.append("  Incluye: " + "; ".join(c["incl"]))
    for clave, area in T["areas"].items():
        L.append(f"- {clave}: {area.get('intro', '')} " + " ".join(f"{n}: {t}" for n, t in area.get("items", [])))
    L += ["", "TARIFAS 2026 (IVA incluido):"]
    for g, filas in P.items():
        laser = len(filas[0]) == 3
        L.append(f"{g}:")
        for r in filas:
            L.append(f"- {r[0]}: {eur(r[1])}" + (f" (bono 5 sesiones: {eur(r[2])} por sesión)" if laser else ""))
    L += ["", "TECNOLOGÍA:"] + [f"- {n}: {t}" for n, t in T["tecnologias"]]
    L += ["", "PREGUNTAS FRECUENTES:"]
    for area, qa in T["faq_extra"].items():
        L += [f"- {q} {a}" for q, a in qa]
    (SALIDA / "chat-conocimiento.txt").write_text("\n".join(L) + "\n", encoding="utf-8")


def tecnicos():
    conocimiento()
    for f in ("style.css", "app.js", "i18n.js", "og.png", "temporada.js", "mascota.js", "chat.js"):
        shutil.copy(AQUI / "assets" / f, SALIDA / f)
    shutil.copytree(AQUI / "assets" / "marca", SALIDA / "marca")
    shutil.copytree(AQUI / "assets" / "mascota", SALIDA / "mascota")
    shutil.copytree(AQUI / "assets" / "testimonios", SALIDA / "testimonios")
    rutas = ["/", "/tratamientos/", "/tecnologia/", "/nutricion/", "/tarifas/", "/tarjeta-regalo/", "/centro/", "/privacidad/", "/aviso-legal/", "/cookies/"] + [f"/tratamientos/{s}/" for s in SLUG.values()]
    (SALIDA / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"<url><loc>{DOMINIO}{r}</loc><lastmod>{date.today().isoformat()}</lastmod></url>\n" for r in rutas) + "</urlset>\n", encoding="utf-8")
    (SALIDA / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {DOMINIO}/sitemap.xml\n", encoding="utf-8")
    redir = ["# Direcciones de la web antigua → nuevas (formato Cloudflare Pages / Netlify)",
             "/services/depilacion-laser-diodo-led-lxd/ /tratamientos/depilacion-laser/ 301",
             "/services/tratamientos-faciales/ /tratamientos/estetica-facial/ 301",
             "/services/tratamientos-corporales/ /tratamientos/estetica-corporal/ 301",
             "/services/peluqueria/ /tratamientos/peluqueria/ 301",
             "/services/mirada/ /tratamientos/cejas-y-pestanas/ 301",
             "/services/manicura-en-sevilla/ /tratamientos/unas/ 301",
             "/servicios/ /tratamientos/ 301", "/precios-de-servicios-2026/ /tarifas/ 301",
             f"/reservar/ {RESERVAR} 302", "/politica-de-privacidad/ /privacidad/ 301"]
    (SALIDA / "_redirects").write_text("\n".join(redir) + "\n", encoding="utf-8")
    pagina("/404.html", "Página no encontrada | Selfie Beauty", "No encontramos esa página.", '<section class="band"><div class="in"><h1>No encontramos esa página</h1><p><a href="/">Volver al inicio</a> o <a href="' + RESERVAR + '">reservar una cita</a>.</p></div></section>', indexar=False)


def versionar():
    """Añade ?v=<huella> a CSS y JS en todas las páginas: el navegador (o el hosting) no sirve versiones viejas de caché."""
    import hashlib, re
    huella = {f: hashlib.md5((SALIDA / f).read_bytes()).hexdigest()[:8] for f in ("style.css", "app.js", "i18n.js", "temporada.js", "mascota.js", "chat.js")}
    patron = re.compile(r'((?:src|href)=")/(style\.css|app\.js|i18n\.js|temporada\.js|mascota\.js|chat\.js)(")')
    for h in SALIDA.rglob("*.html"):
        t = h.read_text(encoding="utf-8")
        n = patron.sub(lambda m: f"{m.group(1)}/{m.group(2)}?v={huella[m.group(2)]}{m.group(3)}", t)
        if n != t:
            h.write_text(n, encoding="utf-8")


if __name__ == "__main__":
    if SALIDA.exists():
        shutil.rmtree(SALIDA)
    SALIDA.mkdir()
    FOTOS_META.update(optimizar_fotos())
    inicio(); tratamientos(); tecnologias(); nutricion(); tarifas(); regalo(); centro(); legales(); tecnicos(); versionar()
    print("Web generada en", SALIDA, "·", sum(1 for _ in SALIDA.rglob("*.html")), "páginas")
