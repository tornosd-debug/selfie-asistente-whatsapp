"""Estilo del salón: aprender de conversaciones reales cómo contesta el equipo.

Dos fuentes de conversaciones:
- Chats exportados desde la app de WhatsApp Business ("Exportar chat" > "Sin archivos").
- Las respuestas que da el equipo desde el móvil, que el servidor guarda en la base de datos
  (tabla ejemplos_equipo) cuando le llegan como ecos de la app.

De ellas sale un archivo de estilo (estilo/estilo.md): rasgos medidos (longitud, saludos,
despedidas, emojis, tú o usted) y ejemplos reales anonimizados. El asistente lo lee al
arrancar y lo añade a sus instrucciones.

Uso:
    python -m app.estilo chats/*.txt chats/*.zip --salon "Selfie Beauty" --salida estilo/estilo.md
    python -m app.estilo --bd data/conversaciones.sqlite3 --salida estilo/estilo.md
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# 16/12/26, 21:36 - Nombre: texto            (Android)
# [16/12/26, 21:36:05] Nombre: texto         (iPhone)
# 16/12/2026, 9:05 p. m. - Nombre: texto     (formato de 12 horas)
_LINEA = re.compile(
    r"^‎?\[?(?P<fecha>\d{1,2}/\d{1,2}/\d{2,4}),?\s+"
    r"(?P<hora>\d{1,2}:\d{2}(?::\d{2})?)(?:[\s ]*[ap]\.?[\s ]?m\.?)?\]?"
    r"(?:\s+-)?\s+(?P<autor>[^:]+?):\s(?P<texto>.*)$",
    re.IGNORECASE,
)
_INICIO_FECHA = re.compile(r"^‎?\[?\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}")

# Mensajes que no son texto escrito por una persona
_RUIDO = re.compile(
    r"multimedia omitid|media omitted|omitid[oa]>?$|se eliminó este mensaje|este mensaje fue eliminado|"
    r"mensaje eliminado|archivo adjunto|<adjunto|\.(jpg|jpeg|png|opus|mp4|pdf|webp) \(|^null$|"
    r"mensaje temporal|cifrad[oa]s? de extremo a extremo|ubicación: https",
    re.IGNORECASE,
)

_TELEFONO = re.compile(r"(?<![\w/])\+?\d[\d \-.]{7,14}\d(?!\w)")
_CORREO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_DNI = re.compile(r"\b[XYZ]?\d{7,8}[A-Za-z]\b")
# Números del propio salón: no se anonimizan
NUMEROS_SALON = {"954424813", "34954424813"}

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF❤✨☺]"
)
_USTED = re.compile(r"\b(usted|ustedes|le confirmo|le esperamos|le espero|su cita|le viene)\b", re.I)
_TU = re.compile(r"\b(te|tu|tú|contigo|te esperamos|te viene|tienes|quieres|puedes)\b", re.I)


# Mensajes automáticos o de plantilla: no enseñan cómo escribe el equipo
_AUTOMATICO = re.compile(
    r"gracias por escribir a|te recordamos tu cita|tu empresa usa un servicio|pincha el enlace para ver",
    re.IGNORECASE,
)


@dataclass
class Mensaje:
    autor: str
    texto: str


@dataclass
class Intercambio:
    clienta: str
    salon: str
    chat: str = ""


# --- Lectura de chats exportados -----------------------------------------
def parsear_export(texto: str) -> list[Mensaje]:
    """Convierte el .txt de "Exportar chat" en mensajes (las líneas sueltas se unen al anterior)."""
    mensajes: list[Mensaje] = []
    for linea in texto.replace("\r\n", "\n").split("\n"):
        linea = linea.replace("‎", "").rstrip()
        m = _LINEA.match(linea)
        if m:
            mensajes.append(Mensaje(m["autor"].strip(), m["texto"].strip()))
        elif _INICIO_FECHA.match(linea):
            continue  # aviso del sistema sin autor ("Los mensajes están cifrados…")
        elif mensajes and linea:
            mensajes[-1].texto += "\n" + linea
    return [m for m in mensajes if m.texto and not _RUIDO.search(m.texto) and not _AUTOMATICO.search(m.texto)]


def leer_archivo(ruta: Path) -> list[tuple[str, str]]:
    """Devuelve [(nombre del chat, texto)] de un .txt o de un .zip exportado."""
    if ruta.suffix.lower() == ".zip":
        salida = []
        with zipfile.ZipFile(ruta) as z:
            for nombre in z.namelist():
                if nombre.lower().endswith(".txt"):
                    salida.append((f"{ruta.name}/{nombre}", z.read(nombre).decode("utf-8", "replace")))
        return salida
    return [(ruta.name, ruta.read_text(encoding="utf-8", errors="replace"))]


def detectar_salon(chats: list[list[Mensaje]]) -> str:
    """El autor que aparece en más chats es el salón (en cada chat solo está la clienta y el salón)."""
    cuenta = Counter()
    for chat in chats:
        cuenta.update({m.autor for m in chat})
    if not cuenta:
        raise ValueError("no hay mensajes en los chats")
    (primero, n1), *resto = cuenta.most_common()
    if len(chats) < 2 or (resto and resto[0][1] == n1):
        raise ValueError("no se puede saber quién es el salón: indícalo con --salon")
    return primero


# --- Anonimizado -----------------------------------------------------------
def _sin_tildes(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def anonimizar(texto: str, nombres: list[str] = ()) -> str:
    """Quita teléfonos (salvo el del salón), correos, DNI y los nombres indicados."""
    def tel(m: re.Match) -> str:
        digitos = re.sub(r"\D", "", m.group())
        return m.group() if digitos in NUMEROS_SALON else "[teléfono]"

    texto = _CORREO.sub("[correo]", texto)
    texto = _DNI.sub("[dni]", texto)
    texto = _TELEFONO.sub(tel, texto)
    for nombre in nombres:
        for palabra in re.findall(r"\w+", nombre):
            if len(palabra) > 2 and not palabra.isdigit():
                patron = re.compile(r"\b" + re.escape(palabra) + r"\b", re.IGNORECASE)
                texto = patron.sub("[nombre]", texto)
                # también sin tilde ("Maria" por "María")
                plano = _sin_tildes(palabra)
                if plano != palabra.lower():
                    texto = re.sub(r"\b" + re.escape(plano) + r"\b", "[nombre]", texto, flags=re.I)
    return texto


# --- Intercambios ------------------------------------------------------------
def intercambios(chat: list[Mensaje], salon: str, nombre_chat: str = "") -> list[Intercambio]:
    """Pares (lo que escribe la clienta, lo que contesta el salón), ya anonimizados."""
    clientas = sorted({m.autor for m in chat if m.autor != salon})
    turnos: list[list] = []  # [es_salon, textos]
    for m in chat:
        es_salon = m.autor == salon
        if turnos and turnos[-1][0] == es_salon:
            turnos[-1][1].append(m.texto)
        else:
            turnos.append([es_salon, [m.texto]])
    pares = []
    for previo, actual in zip(turnos, turnos[1:]):
        if not previo[0] and actual[0]:
            pares.append(Intercambio(anonimizar("\n".join(previo[1]), clientas),
                                     anonimizar("\n".join(actual[1]), clientas), nombre_chat))
    return pares


def intercambios_de_bd(ruta: str) -> list[Intercambio]:
    con = sqlite3.connect(ruta)
    try:
        filas = con.execute("SELECT telefono, clienta, equipo FROM ejemplos_equipo ORDER BY ts").fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()
    return [Intercambio(anonimizar(c), anonimizar(e), tel[-4:]) for tel, c, e in filas]


# --- Rasgos y selección de ejemplos --------------------------------------------
def _inicio(t: str, n: int = 2) -> str:
    palabras = re.findall(r"[\wáéíóúñü]+", t.lower())
    return " ".join(palabras[:n])


def rasgos(pares: list[Intercambio]) -> list[str]:
    respuestas = [p.salon for p in pares]
    if not respuestas:
        return []
    longitudes = sorted(len(r) for r in respuestas)
    mediana = longitudes[len(longitudes) // 2]
    emojis = Counter(e for r in respuestas for e in _EMOJI.findall(r))
    con_emoji = sum(1 for r in respuestas if _EMOJI.search(r)) / len(respuestas)
    exclam = sum(1 for r in respuestas if "!" in r) / len(respuestas)
    usted = sum(len(_USTED.findall(r)) for r in respuestas)
    tu = sum(len(_TU.findall(r)) for r in respuestas)
    saludos = Counter(_inicio(r) for r in respuestas if _inicio(r))
    cierres = Counter(_inicio(" ".join(r.split()[-3:]), 3) for r in respuestas if len(r.split()) >= 3)

    lineas = [
        f"Longitud habitual de una respuesta: unos {mediana} caracteres.",
        f"Llevan algún emoji el {con_emoji:.0%} de las respuestas"
        + (f"; los más usados: {' '.join(e for e, _ in emojis.most_common(5))}." if emojis else "."),
        f"Usan signos de exclamación en el {exclam:.0%} de las respuestas.",
        "Tratan a la clienta de " + ("usted." if usted > tu else "tú."),
    ]
    comunes = [s for s, n in saludos.most_common(6) if n > 1]
    if comunes:
        lineas.append("Formas de empezar más repetidas: " + "; ".join(f'"{s}…"' for s in comunes) + ".")
    finales = [s for s, n in cierres.most_common(6) if n > 1]
    if finales:
        lineas.append("Formas de terminar más repetidas: " + "; ".join(f'"…{s}"' for s in finales) + ".")
    return lineas


def elegir_ejemplos(pares: list[Intercambio], maximo: int = 25, por_chat: int = 3) -> list[Intercambio]:
    """Ejemplos variados: respuestas con contenido, sin repetir, y pocas por chat."""
    vistos: set[str] = set()
    por: Counter = Counter()
    candidatos = []
    for p in pares:
        clave = _sin_tildes(p.salon)[:60]
        if not (15 <= len(p.salon) <= 450) or not p.clienta.strip() or clave in vistos:
            continue
        vistos.add(clave)
        candidatos.append(p)
    # Primero una por chat, luego la segunda de cada chat, etc.: así salen chats distintos
    elegidos: list[Intercambio] = []
    for ronda in range(por_chat):
        for p in candidatos:
            if len(elegidos) >= maximo:
                return elegidos
            if por[p.chat] == ronda and p not in elegidos:
                elegidos.append(p)
                por[p.chat] += 1
    return elegidos


def generar_markdown(pares: list[Intercambio], maximo: int = 25) -> str:
    partes = [
        "# Cómo hablamos en Selfie",
        "",
        "Sacado de conversaciones reales del equipo (nombres, teléfonos y correos quitados).",
        "Puedes editar este archivo a mano: el asistente lo lee tal cual al arrancar.",
        "",
        "## Rasgos",
        "",
    ]
    partes += [f"- {r}" for r in rasgos(pares)]
    partes += ["", "## Ejemplos reales", ""]
    for p in elegir_ejemplos(pares, maximo):
        partes.append("Clienta: " + p.clienta.replace("\n", "\n  "))
        partes.append("Selfie: " + p.salon.replace("\n", "\n  "))
        partes.append("")
    return "\n".join(partes).rstrip() + "\n"


def cargar(ruta: str) -> str:
    """Texto del archivo de estilo, o "" si no existe."""
    try:
        return Path(ruta).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Genera la guía de estilo del salón a partir de chats reales.")
    ap.add_argument("chats", nargs="*", type=Path, help="Chats exportados (.txt o .zip)")
    ap.add_argument("--salon", help="Nombre con el que sale el salón en los chats exportados")
    ap.add_argument("--bd", help="Base de datos del servidor, para usar las respuestas guardadas del equipo")
    ap.add_argument("--salida", default="estilo/estilo.md")
    ap.add_argument("--maximo", type=int, default=25, help="Número máximo de ejemplos")
    a = ap.parse_args(argv)

    chats = [(n, parsear_export(t)) for ruta in a.chats for n, t in leer_archivo(ruta)]
    chats = [(n, c) for n, c in chats if c]
    pares: list[Intercambio] = []
    if chats:
        salon = a.salon or detectar_salon([c for _, c in chats])
        for nombre, chat in chats:
            pares += intercambios(chat, salon, nombre)
        print(f"{len(chats)} chats, salón = {salon!r}, {len(pares)} intercambios", file=sys.stderr)
    if a.bd:
        de_bd = intercambios_de_bd(a.bd)
        print(f"{len(de_bd)} respuestas del equipo guardadas en la base de datos", file=sys.stderr)
        pares += de_bd
    if not pares:
        print("No hay intercambios clienta → salón con los que trabajar", file=sys.stderr)
        return 1
    Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
    Path(a.salida).write_text(generar_markdown(pares, a.maximo), encoding="utf-8")
    print(f"Guía escrita en {a.salida}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
