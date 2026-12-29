"""Idiomas de la web y de las reservas (español, inglés y francés).

El español manda: cada texto de la web (`web/site/**.html`, chat) y de /reservar/ (HTML, JS y mensajes de la API) es la
CLAVE de su traducción. El navegador baja el diccionario de su idioma (GET /api/v1/publico/traducciones/{ambito}/{idioma})
y cambia los textos en la propia página (web/assets/i18n.js = app/reservar/i18n.js). Lo que no está traducido se queda en
español.

- Las traducciones las genera Claude (en segundo plano, al arrancar o con el botón «Traducir lo que falta»).
- Se corrigen a mano en Marketing › Página web y Marketing › Reservas; lo editado a mano NUNCA se vuelve a traducir solo.
- Claves: texto normalizado (espacios colapsados) con los números sustituidos por «#» (así «3 servicios» y «4 servicios»
  comparten traducción) y las etiquetas en línea como {a}…{/a} y {br}. Esta normalización es idéntica en i18n.js.
- Las páginas legales (aviso legal, privacidad, cookies) se quedan en español: una traducción automática no vale como texto legal.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from html.parser import HTMLParser
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .api import Quien, nucleo_actual, permiso, sesion
from .modelos import Traduccion, ahora

log = logging.getLogger("selfie.nucleo.traducciones")

router = APIRouter(prefix="/api/v1/marketing/traducciones", tags=["marketing"])
publico = APIRouter(prefix="/api/v1/publico/traducciones", tags=["publico"])

IDIOMAS = ("en", "fr")
AMBITOS = ("web", "reservas")
RAIZ = Path(__file__).resolve().parents[2]
WEB = RAIZ / "web" / "site"
RESERVAR = RAIZ / "app" / "reservar"
SIN_TRADUCIR = {"aviso-legal", "privacidad", "cookies"}   # páginas legales: solo en español
MAX_LARGO = 700

# --- Normalización: IDÉNTICA a la de i18n.js -----------------------------------------------------------------------------
NUMERO = re.compile(r"[0-9]+(?:[.,:][0-9]+)*(?:\s?[€%])?")
ESPACIOS = re.compile(r"\s+")
LETRA = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")
MARCAS = re.compile(r"\{/?[a-z]+\}")


def clave_de(texto: str) -> str:
    """Texto → clave: espacios colapsados y números como «#»."""
    return NUMERO.sub("#", ESPACIOS.sub(" ", texto).strip())


def vale(clave: str) -> bool:
    return bool(LETRA.search(MARCAS.sub("", clave))) and len(clave) <= MAX_LARGO


# --- Extracción de textos del HTML (misma regla de unidades que i18n.js) --------------------------------------------------
VACIAS = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}
SALTAR = {"script", "style", "svg", "textarea", "noscript", "head"}
EN_LINEA = {"a", "b", "strong", "em", "i", "span", "small", "sup", "sub", "u", "mark", "button", "label"}
ATRIBUTOS = ("placeholder", "title", "aria-label", "alt")


class _Nodo:
    __slots__ = ("tag", "attrs", "hijos")

    def __init__(self, tag: str, attrs: dict):
        self.tag, self.attrs, self.hijos = tag, attrs, []


class _Arbol(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.raiz = _Nodo("#raiz", {})
        self.pila = [self.raiz]
        self.titulo = ""
        self._en_titulo = False

    def handle_starttag(self, tag, attrs):
        n = _Nodo(tag, {k: (v or "") for k, v in attrs})
        self.pila[-1].hijos.append(n)
        if tag == "title":
            self._en_titulo = True
        if tag not in VACIAS:
            self.pila.append(n)

    def handle_startendtag(self, tag, attrs):
        self.pila[-1].hijos.append(_Nodo(tag, {k: (v or "") for k, v in attrs}))

    def handle_endtag(self, tag):
        if tag == "title":
            self._en_titulo = False
        for i in range(len(self.pila) - 1, 0, -1):
            if self.pila[i].tag == tag:
                del self.pila[i:]
                return

    def handle_data(self, data):
        if self._en_titulo:
            self.titulo += data
        self.pila[-1].hijos.append(data)


def _es_hoja_en_linea(n: _Nodo) -> bool:
    return n.tag in EN_LINEA and all(isinstance(h, str) for h in n.hijos)


def _unidad(n: _Nodo) -> str | None:
    """Texto del elemento con sus etiquetas en línea como {a}..{/a} (None si no cabe en una sola unidad)."""
    letras = [chr(97 + i) for i in range(26)]
    out, i = [], 0
    for h in n.hijos:
        if isinstance(h, str):
            out.append(h)
        elif h.tag == "br":
            out.append("{br}")
        elif _es_hoja_en_linea(h) and i < 26:
            out.append("{%s}%s{/%s}" % (letras[i], "".join(h.hijos), letras[i]))
            i += 1
        else:
            return None
    return "".join(out)


def _textos_nodo(n: _Nodo, sal: list[str]) -> None:
    if n.tag in SALTAR or n.attrs.get("translate") == "no":
        return
    for a in ATRIBUTOS:
        if n.attrs.get(a):
            sal.append(n.attrs[a])
    cadenas = [h for h in n.hijos if isinstance(h, str)]
    con_texto = any(LETRA.search(h) for h in cadenas)
    unidad = _unidad(n) if con_texto and any(not isinstance(h, str) and h.tag != "br" for h in n.hijos) else None
    if con_texto:
        if unidad is not None:
            sal.append(unidad)
        else:
            sal.extend(cadenas)
    for h in n.hijos:
        if isinstance(h, str):
            continue
        if unidad is not None and _es_hoja_en_linea(h):   # su texto ya va dentro de la unidad del padre
            sal.extend(h.attrs[a] for a in ATRIBUTOS if h.attrs.get(a))
            continue
        _textos_nodo(h, sal)


def textos_html(html: str) -> list[str]:
    p = _Arbol()
    p.feed(html)
    sal: list[str] = [p.titulo] if p.titulo.strip() else []
    for h in p.raiz.hijos:
        if not isinstance(h, str):
            _textos_nodo(h, sal)
    return sal


# --- Extracción de textos de JS y de la API -----------------------------------------------------------------------------
_LIT = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`((?:[^`\\]|\\.)*)`', re.S)
_INTERP = re.compile(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")
_UNESC = re.compile(r"\\(u[0-9a-fA-F]{4}|.)")
_RUIDO = re.compile(r"[<>=]|^\s*[.#\[]|https?:|^/|\.(js|css|png|html)\b|\bfunction\b|=>")
_MAYUS = re.compile(r"^[^A-Za-zÀ-ÿ]*[A-ZÁÉÍÓÚÑ¿¡]")


def _desescapar(s: str) -> str:
    m = {"n": "\n", "t": "\t"}
    return _UNESC.sub(lambda x: chr(int(x.group(1)[1:], 16)) if x.group(1)[0] == "u" and len(x.group(1)) == 5
                      else m.get(x.group(1), x.group(1)), s)


_T_LLAMADA = re.compile(r"""\bT\(\s*(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)')""")
_NO_TEXTO = {"Escape", "Enter", "EUR", "Bearer", "Content-Type", "POST", "PUT", "PATCH", "DELETE", "NFD", "GET"}
_NUM_PALABRA = re.compile(r"^# [a-záéíóúñ]{3,}")


def textos_js(codigo: str) -> list[str]:
    """Frases de un JS: literales que empiezan por mayúscula (o con varias palabras si van en plantilla) y T("...")."""
    sal: list[str] = []
    for m in _T_LLAMADA.finditer(codigo):
        sal.append(clave_de(_desescapar(m.group(1) if m.group(1) is not None else m.group(2))))
    for m in _LIT.finditer(codigo):
        dq, sq, bt = m.groups()
        crudo = dq if dq is not None else sq if sq is not None else bt
        if "${" in (crudo or "") and bt is None:
            continue
        if bt is not None:
            crudo = _INTERP.sub("0", crudo)  # «${n}» → un número cualquiera → «#»
            if "${" in crudo:                 # plantilla con otra plantilla dentro: no se puede leer, se apunta en EXTRAS
                continue
        if "<" in crudo and ">" in crudo and re.search(r"</?[a-z]+[^>]*>", crudo):   # HTML escrito en el JS (innerHTML)
            sal.extend(textos_html(_desescapar(crudo)))
            continue
        t = clave_de(_desescapar(crudo))
        if not vale(t) or _RUIDO.search(t) or t in _NO_TEXTO or re.fullmatch(r"[A-Z]#", t):
            continue
        if _MAYUS.match(t) or _NUM_PALABRA.match(t):
            sal.append(t)
        elif bt is not None and re.search(r"[a-záéíóúñ]{3,} [a-záéíóúñ]{2,}", t):
            sal.append(t)
    return sal


_HTTPEXC = re.compile(r'HTTPException\(\s*\d+\s*,\s*"((?:[^"\\\n]|\\.)*)"')


def textos_api(codigo: str) -> list[str]:
    return [_desescapar(m) for m in _HTTPEXC.findall(codigo)]


# --- Registro de textos por ámbito (en memoria, se rehace si cambian los archivos) ------------------------------------------
_cache: dict[str, tuple[tuple, list[dict]]] = {}
_catalogo_extra: list[str] = []


def _huella_archivos(archivos: list[Path]) -> tuple:
    return tuple((str(f), f.stat().st_mtime_ns) for f in archivos)


def _registrar(sal: dict[str, list[str]], textos: list[str], donde: str) -> None:
    for t in textos:
        k = clave_de(t)
        if not vale(k) or ("@" in k and " " not in k):
            continue
        sitios = sal.setdefault(k, [])
        if donde not in sitios:
            sitios.append(donde)


def _unidades_web() -> list[Path]:
    return sorted(f for f in WEB.rglob("*.html") if not (set(f.relative_to(WEB).parts[:1]) & SIN_TRADUCIR))


def registro(ambito: str) -> list[dict]:
    """[{clave, donde}] de todos los textos traducibles del ámbito, en orden de aparición."""
    if ambito == "web":
        archivos = _unidades_web() + ([WEB / "chat.js"] if (WEB / "chat.js").exists() else [])
    else:
        archivos = sorted(RESERVAR.glob("*.html")) + sorted(RESERVAR.glob("*.js")) + [RAIZ / "app" / n for n in
                   ("reservas.py", "mis_citas.py", "cuenta_clienta.py")]
        archivos = [f for f in archivos if f.exists() and f.name not in ("sw.js", "i18n.js")]
    huella = _huella_archivos(archivos) + (tuple(_catalogo_extra),) if ambito == "reservas" else _huella_archivos(archivos)
    hit = _cache.get(ambito)
    if hit and hit[0] == huella:
        return hit[1]
    sal: dict[str, list[str]] = {}
    for f in archivos:
        txt = f.read_text(encoding="utf-8", errors="replace")
        rel = f.relative_to(WEB).as_posix() if WEB in f.parents else f.name
        if f.suffix == ".html":
            pag = "/" + rel.removesuffix("index.html").removesuffix(".html") if ambito == "web" else rel
            _registrar(sal, textos_html(txt), pag or "/")
        elif f.suffix == ".js":
            _registrar(sal, textos_js(txt), rel)
        else:
            _registrar(sal, textos_api(txt), "mensajes de la reserva")
    if ambito == "reservas":
        _registrar(sal, EXTRAS_RESERVAS, "frases compuestas")
        _registrar(sal, _catalogo_extra, "servicios")
    lista = [{"clave": k, "donde": d[0] if len(d) == 1 else "Varias páginas (menú, pie…)" if len(d) > 3 else ", ".join(d)}
             for k, d in sal.items()]
    _cache[ambito] = (huella, lista)
    return lista


# Frases que la reserva compone con datos y no se pueden leer en el código (plurales, nombres, fechas)
EXTRAS_RESERVAS = [
    "# servicio", "# servicios", "Te quedan # sesión", "Te quedan # sesiones", "Ganas # punto por cada euro que pagas.",
    "Ganas # puntos por cada euro que pagas.", "Trae a una amiga: cuando venga, las dos ganáis # puntos.",
]


def actualizar_catalogo(textos: list[str]) -> None:
    """Nombres y descripciones de servicios y categorías (vienen de Koibox/OlivIA, no de un archivo)."""
    global _catalogo_extra
    _catalogo_extra = sorted({t.strip() for t in textos if t and t.strip()})


# --- Traducción con Claude ----------------------------------------------------------------------------------------------
PROMPT = """Eres traductor profesional de la web y de la app de reservas de Selfie Beauty, un centro de estética y peluquería en Nervión (Sevilla).
Traduce del español a inglés británico (en) y a francés (fr). Tono cercano, claro y cuidado, el de un centro de belleza (nunca robótico ni literal).
Reglas estrictas:
- Cada «#» es un número que se rellena después: consérvalo tal cual, el mismo número de veces y en el mismo orden.
- Conserva las marcas {a}…{/a}, {b}…{/b}, {br}… exactamente (mismas letras, mismo orden de las letras; traduce solo el texto entre ellas).
- No traduzcas nombres propios ni marcas: Selfie Beauty, OlivIA, Nervión, Sevilla, WhatsApp, Instagram, Koibox, nombres de aparatos y de marcas comerciales.
- Conserva emojis, símbolos (€, ✓, ‹, *) y la puntuación inicial/final. «¿» y «¡» no existen en inglés/francés.
- Los nombres de tratamientos de belleza se traducen como se dicen en ese idioma (p. ej. «depilación láser» → «laser hair removal» / «épilation laser»).
Devuelve SOLO un JSON {"1": {"en": "...", "fr": "..."}, "2": ...} con las mismas claves numéricas que te doy, sin comentarios."""

_cliente = None
_estado: dict[str, dict] = {a: {"en_curso": False, "total": 0, "hechas": 0, "falladas": 0, "fin": None} for a in AMBITOS}
_cerrojo = threading.Lock()


def _claude():
    global _cliente
    if _cliente is None:
        import anthropic
        _cliente = anthropic.Anthropic()
    return _cliente


def _marcas_ok(origen: str, destino: str) -> bool:
    return origen.count("#") == destino.count("#") and sorted(MARCAS.findall(origen)) == sorted(MARCAS.findall(destino))


def traducir_lote(claves: list[str]) -> dict[str, dict[str, str]]:
    """{clave: {en, fr}} solo con las que Claude devolvió bien (mismos «#» y marcas)."""
    cuerpo = json.dumps({str(i + 1): k for i, k in enumerate(claves)}, ensure_ascii=False)
    r = _claude().messages.create(model=os.environ.get("TRADUCCION_MODEL", "claude-sonnet-5-6"), max_tokens=8000, system=PROMPT,
                                  messages=[{"role": "user", "content": cuerpo}])
    texto = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
    texto = re.sub(r"^```(?:json)?|```$", "", texto.strip(), flags=re.M).strip()
    datos = json.loads(texto)
    bien: dict[str, dict[str, str]] = {}
    for i, k in enumerate(claves):
        d = datos.get(str(i + 1)) or {}
        en, fr = (d.get("en") or "").strip(), (d.get("fr") or "").strip()
        if en and fr and _marcas_ok(k, en) and _marcas_ok(k, fr):
            bien[k] = {"en": en, "fr": fr}
    return bien


def _huella(clave: str) -> str:
    return hashlib.sha1(clave.encode()).hexdigest()


def pendientes(s: Session, ambito: str) -> list[str]:
    hechas = {(h, i) for h, i in s.execute(select(Traduccion.clave_hash, Traduccion.idioma).where(Traduccion.ambito == ambito))}
    return [r["clave"] for r in registro(ambito) if any((_huella(r["clave"]), i) not in hechas for i in IDIOMAS)]


def guardar_auto(s: Session, ambito: str, clave: str, idioma: str, texto: str) -> None:
    """Guarda una traducción automática SIN pisar lo que ya exista (y menos lo editado a mano)."""
    h = _huella(clave)
    if s.scalar(select(Traduccion.id).where(Traduccion.ambito == ambito, Traduccion.clave_hash == h, Traduccion.idioma == idioma)):
        return
    s.add(Traduccion(ambito=ambito, clave=clave, clave_hash=h, idioma=idioma, texto=texto, editado=False))


def generar(ambito: str, sesiones, lote: int = 30) -> None:
    """Traduce lo que falta (bucle largo: se ejecuta en un hilo)."""
    est = _estado[ambito]
    try:
        est.update(en_curso=True, hechas=0, falladas=0, fin=None)
        with sesiones() as s:
            faltan = pendientes(s, ambito)
        est["total"] = len(faltan)
        for i in range(0, len(faltan), lote):
            trozo = faltan[i:i + lote]
            try:
                bien = traducir_lote(trozo)
            except Exception:  # noqa: BLE001 — error de red, de la API o JSON roto: se reintenta con el siguiente botón/arranque
                log.exception("Traducción: lote %s fallido", i // lote)
                est["falladas"] += len(trozo)
                continue
            with sesiones() as s:
                for k, d in bien.items():
                    for idioma in IDIOMAS:
                        guardar_auto(s, ambito, k, idioma, d[idioma])
                s.commit()
            est["hechas"] += len(bien)
            est["falladas"] += len(trozo) - len(bien)
    finally:
        est.update(en_curso=False, fin=time.time())


def generar_en_segundo_plano(sesiones) -> bool:
    """Al arrancar o con el botón: web y reservas, uno detrás de otro, en un hilo."""
    if not os.environ.get("ANTHROPIC_API_KEY") or not _cerrojo.acquire(blocking=False):
        return False

    def _todo():
        try:
            try:
                from ..main import componentes
                cat = componentes()[3]
                from ..reservas import catalogo
                c = catalogo(cat)
                actualizar_catalogo([x for k in c["categorias"] for x in [k["nombre"]] +
                                     [t for sv in k["servicios"] for t in (sv["nombre"], sv.get("descripcion") or "")]])
            except Exception:  # noqa: BLE001 — sin Koibox/OlivIA no hay nombres de servicios: se traduce lo demás
                log.warning("Traducción: no se pudo leer el catálogo de servicios", exc_info=True)
            for a in AMBITOS:
                generar(a, sesiones)
        except Exception:  # noqa: BLE001
            log.exception("Traducción en segundo plano")
        finally:
            _cerrojo.release()

    threading.Thread(target=_todo, name="traducciones", daemon=True).start()
    return True


# --- API pública (diccionario) ----------------------------------------------------------------------------------------------

@publico.get("/{ambito}/{idioma}")
def diccionario(ambito: str, idioma: str, respuesta: Response, n=Depends(nucleo_actual)) -> dict:
    if ambito not in AMBITOS or idioma not in IDIOMAS:
        raise HTTPException(404, "Idioma no disponible")
    with n.sesiones() as s:
        filas = s.execute(select(Traduccion.clave, Traduccion.texto).where(Traduccion.ambito == ambito, Traduccion.idioma == idioma))
        textos = {k: t for k, t in filas if t}
    respuesta.headers["Cache-Control"] = "public, max-age=120"
    return {"idioma": idioma, "textos": textos}


# --- API de gestión (Marketing) -----------------------------------------------------------------------------------------------

def _ambito(a: str) -> str:
    if a not in AMBITOS:
        raise HTTPException(404, "Ámbito desconocido")
    return a


@router.get("", dependencies=[Depends(permiso("marketing_gestion"))])
def listar(ambito: str, q: str = "", estado: str = Query("todas", pattern="^(todas|sin|editadas)$"),
           pagina: int = Query(1, ge=1), por_pagina: int = Query(30, ge=5, le=100), s: Session = Depends(sesion)) -> dict:
    _ambito(ambito)
    filas = {}
    for t in s.scalars(select(Traduccion).where(Traduccion.ambito == ambito)):
        filas.setdefault(t.clave_hash, {})[t.idioma] = {"texto": t.texto, "editado": t.editado}
    reg = registro(ambito)
    items = []
    for r in reg:
        d = filas.get(_huella(r["clave"]), {})
        it = {"clave": r["clave"], "donde": r["donde"], **{i: d.get(i) for i in IDIOMAS}}
        items.append(it)
    resumen = {"total": len(items), **{i: sum(1 for x in items if x[i]) for i in IDIOMAS},
               "editadas": sum(1 for x in items if any(x[i] and x[i]["editado"] for i in IDIOMAS))}
    if q.strip():
        qq = q.strip().lower()
        items = [x for x in items if qq in x["clave"].lower() or any(x[i] and qq in x[i]["texto"].lower() for i in IDIOMAS)]
    if estado == "sin":
        items = [x for x in items if not all(x[i] for i in IDIOMAS)]
    elif estado == "editadas":
        items = [x for x in items if any(x[i] and x[i]["editado"] for i in IDIOMAS)]
    ini = (pagina - 1) * por_pagina
    return {"resumen": resumen, "coincidencias": len(items), "pagina": pagina, "por_pagina": por_pagina,
            "items": items[ini:ini + por_pagina], "generando": _estado[ambito]["en_curso"] or _cerrojo.locked(),
            "ia_disponible": bool(os.environ.get("ANTHROPIC_API_KEY"))}


class Edicion(BaseModel):
    ambito: str
    clave: str = Field(max_length=MAX_LARGO)
    idioma: str
    texto: str = Field(max_length=MAX_LARGO * 2)


@router.put("", dependencies=[Depends(permiso("marketing_gestion"))])
def editar(d: Edicion, s: Session = Depends(sesion)) -> dict:
    _ambito(d.ambito)
    if d.idioma not in IDIOMAS:
        raise HTTPException(400, "Idioma no válido")
    if d.clave not in {r["clave"] for r in registro(d.ambito)}:
        raise HTTPException(404, "Ese texto ya no existe en la página")
    texto = d.texto.strip()
    h = _huella(d.clave)
    fila = s.scalar(select(Traduccion).where(Traduccion.ambito == d.ambito, Traduccion.clave_hash == h, Traduccion.idioma == d.idioma))
    if not texto:  # vacío = volver a la traducción automática
        if fila:
            s.delete(fila)
            s.commit()
        return {"ok": True, "texto": None}
    if not _marcas_ok(d.clave, texto):
        raise HTTPException(400, "Conserva los «#» (son los números) y las marcas {…} del texto original, en el mismo número")
    if fila is None:
        s.add(Traduccion(ambito=d.ambito, clave=d.clave, clave_hash=h, idioma=d.idioma, texto=texto, editado=True))
    else:
        fila.texto, fila.editado, fila.actualizada = texto, True, ahora()
    s.commit()
    return {"ok": True, "texto": texto}


@router.post("/generar", status_code=202, dependencies=[Depends(permiso("marketing_gestion"))])
def pedir_generar(n=Depends(nucleo_actual)) -> dict:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "Falta la clave de Claude (ANTHROPIC_API_KEY) para traducir solo")
    if _cerrojo.locked():
        return {"estado": "ya estaba en marcha"}
    generar_en_segundo_plano(n.sesiones)
    return {"estado": "en marcha"}


@router.get("/estado", dependencies=[Depends(permiso("marketing_gestion"))])
def estado() -> dict:
    return {"en_curso": _cerrojo.locked(), **{a: _estado[a] for a in AMBITOS}}
