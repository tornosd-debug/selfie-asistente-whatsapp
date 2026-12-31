"""Reservas online para clientas: API pública de /reservar/ (web adaptable que sirve de app y de botón «Reservar»).

Reutiliza la lógica del asistente de WhatsApp: mismos servicios, mismos huecos (Koibox + cabinas y equipos
del núcleo), misma comprobación justo antes de reservar y mismo alta de ficha. No lleva claves ni cuentas:
quien reserva da nombre, móvil y correo, como en la reserva de Koibox. No devuelve datos de fichas existentes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .assistant import Asistente, _datos_ficha_nueva, _normalizar, _orden_en_cita, mensaje_cita
from .koibox import KoiboxError
from .nucleo.bienvenida import marcar_alta_web, pct_configurado
from .nucleo.nucleo import nucleo_global
from .pago_reincidentes import enlace_de_pago
from .sms import enviar_sms, sms_configurado
from .whatsapp import WhatsAppClient

log = logging.getLogger("selfie.reservas")
router = APIRouter(prefix="/api/reservas", tags=["reservas"])

DIAS_ADELANTE = 60
MAX_SERVICIOS = 4
MAX_CITAS_FUTURAS = 4          # por clienta: más de eso lo habla recepción
LIMITE_IP = (12, 3600)         # reservas por IP y hora
LIMITE_CONSULTAS = (240, 3600)  # consultas de huecos por IP y hora
_golpes: dict[str, deque] = defaultdict(deque)


CODIGO_VALE_S = 600            # el código caduca a los 10 minutos
CODIGO_INTENTOS = 5            # fallos antes de anularlo
CODIGO_ESPERA_S = 45           # entre un envío y el siguiente al mismo móvil
CODIGO_POR_HORA = 4            # envíos por móvil y hora
_codigos: dict[str, dict] = {}


def get_asistente() -> Asistente:
    from .main import componentes  # import tardío: main importa este módulo
    return componentes()[3]


def get_whatsapp() -> WhatsAppClient:
    from .main import componentes
    return componentes()[2]


def _plantilla_codigo() -> str:
    return os.environ.get("RESERVA_PLANTILLA_CODIGO", "codigo_verificacion")


def _hash(telefono: str, codigo: str, sal: str) -> str:
    return hashlib.sha256(f"{sal}:{telefono}:{codigo}".encode()).hexdigest()


def comprobar_codigo(telefono: str, codigo: str) -> None:
    """Valida el código (sin consumirlo: se consume al reservar). 400 si no vale."""
    c = _codigos.get(telefono)
    if not c or time.monotonic() > c["caduca"]:
        raise HTTPException(400, "Pide un código por WhatsApp para verificar tu móvil")
    if c["fallos"] >= CODIGO_INTENTOS:
        _codigos.pop(telefono, None)
        raise HTTPException(400, "Demasiados intentos; pide un código nuevo")
    if not hmac.compare_digest(c["hash"], _hash(telefono, codigo.strip(), c["sal"])):
        c["fallos"] += 1
        raise HTTPException(400, "El código no es correcto")


def _limitar(clave: str, limite: tuple[int, int]) -> None:
    maximo, ventana = limite
    cola = _golpes[clave]
    ahora = time.monotonic()
    while cola and ahora - cola[0] > ventana:
        cola.popleft()
    if len(cola) >= maximo:
        raise HTTPException(429, "Demasiadas peticiones; prueba más tarde o llámanos al 954 42 48 13")
    cola.append(ahora)


def _ip(request: Request) -> str:
    # Tras el proxy de Railway, el primer valor de X-Forwarded-For lo puede inventar quien llama (así se saltaría
    # el límite de peticiones): se usa X-Real-IP del proxy y, si no, el último valor, que añade el proxy.
    real = request.headers.get("x-real-ip", "").strip()
    if real:
        return real
    adelante = [x.strip() for x in request.headers.get("x-forwarded-for", "").split(",") if x.strip()]
    return adelante[-1] if adelante else (request.client.host if request.client else "?")


def _servicios_ok(a: Asistente, ids: list[int]) -> list:
    if not ids or len(ids) > MAX_SERVICIOS or len(set(ids)) != len(ids):
        raise HTTPException(400, f"Elige entre 1 y {MAX_SERVICIOS} servicios")
    servicios = [a.agenda.servicio(i) for i in ids]
    if not all(servicios):
        raise HTTPException(400, "Algún servicio ya no está disponible")
    return servicios


def _fecha_ok(a: Asistente, fecha: str) -> date:
    try:
        dia = a._validar_fecha(fecha)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if dia > datetime.now(a.tz).date() + timedelta(days=DIAS_ADELANTE):
        raise HTTPException(400, f"Solo se puede reservar con {DIAS_ADELANTE} días de antelación")
    return dia


def _huecos(a: Asistente, fecha: str, ids: list[int], empleada: int | None) -> list[dict]:
    """Huecos libres de ese día, sin los de hoy ya pasados ni los de cabinas o equipos llenos."""
    ids = sorted(ids, key=lambda i: _orden_en_cita(a.agenda.servicio(i)))
    try:
        huecos = a.agenda.horas_disponibles(fecha, ids, empleada)
    except KoiboxError:
        log.exception("Koibox no dio los huecos")
        raise HTTPException(503, "La agenda no responde ahora; prueba en unos minutos") from None
    duracion = sum(a.agenda.servicio(i).duracion_min for i in ids)
    llenas = a._horas_sin_recurso(fecha, ids, sorted({h["hora"] for h in huecos}), duracion)
    ahora = datetime.now(a.tz)
    limite = (ahora + timedelta(minutes=30)).strftime("%H:%M") if date.fromisoformat(fecha) == ahora.date() else ""
    permitidas = set(a.s.empleadas) if a.s.empleadas else None
    return [h for h in huecos if h["hora"] not in llenas and h["hora"] > limite
            and (permitidas is None or str(h["user"]) in permitidas)]


CATEGORIA_OTROS = "Otros servicios"


def _url_privacidad() -> str:
    url = os.environ.get("POLITICA_PRIVACIDAD_URL", "").strip()
    return url if url.startswith("https://") else ""


def _nombre_categoria(nombre: str | None) -> str:
    """Koibox tiene una categoría llamada «---»: de cara a las clientas sale como «Otros servicios»."""
    limpio = (nombre or "").strip()
    return limpio if re.search(r"\w", limpio) else CATEGORIA_OTROS


# Textos por familia y palabras del nombre (el primero que encaja gana); «» = cualquier nombre de la familia.
_TEXTOS_FAMILIA: list[tuple[str, tuple[str, ...], str]] = [
    ("cera", ("cuerpo completo",), "Depilación con cera de todo el cuerpo en una sesión, con cera de un solo uso. Piel suave durante semanas."),
    ("cera", ("cejas",), "Diseño de cejas con cera: limpiamos el contorno y damos forma a tu mirada en pocos minutos."),
    ("cera", ("ingles", "pubis", "slip", "perianal", "gl"), "Depilación con cera de una zona íntima, con cera tibia de un solo uso y trato discreto. Elige el nivel que prefieras."),
    ("cera", ("",), "Depilación con cera de la zona indicada, con cera de un solo uso. Piel suave y resultado duradero."),
    ("laser", ("cuerpo entero",), "Depilación láser de todo el cuerpo. Reduce el vello de forma duradera, con sesiones refrigeradas y cómodas."),
    ("laser", ("",), "Depilación láser de la zona indicada (el tamaño S, M, L o XL marca el tiempo). Reduce el vello de forma duradera con sesiones cortas y refrigeradas."),
    ("color", ("lavado",), "Lavado con masaje capilar y producto a elegir. Deja el pelo limpio y listo para el servicio."),
    ("color", ("matiz",), "Matizante que neutraliza reflejos no deseados y devuelve brillo al color."),
    ("color", ("raiz",), "Color solo en la raíz para cubrir canas o crecimiento, sin tocar el resto del pelo."),
    ("color", ("barro",), "Color vegetal con barros que ilumina y cuida la fibra. Opción natural y suave."),
    ("color", ("",), "Color de todo el cabello, con tono a tu medida. Incluye diagnóstico previo y asesoramiento."),
    ("tratamientos pelu", ("lavado",), "Lavado terapéutico con producto específico y masaje capilar. Cuida el cuero cabelludo."),
    ("tratamientos pelu", ("anticaida",), "Tratamiento para frenar la caída y fortalecer el cabello desde la raíz."),
    ("tratamientos pelu", ("",), "Tratamiento de nutrición e hidratación para cabello castigado: repara, suaviza y devuelve brillo."),
    ("s tecnicos", ("secado",), "Secado natural sin calor, para respetar la fibra del cabello."),
    ("manos", ("acril",), "Uñas acrílicas esculpidas a medida, resistentes y con acabado natural. Según el servicio: primera puesta, relleno, reparación o retirada."),
    ("manos", ("retirar",), "Retirada segura del esmalte semipermanente o gel, cuidando la uña natural."),
    ("manos", ("refuerzo",), "Capa de gel que refuerza la uña natural y ayuda a que crezca sin romperse."),
    ("manos", ("guante",), "Guante hidratante con calor suave: manos más suaves y cuidadas."),
    ("manos", ("",), "Esmaltado tradicional con acabado cuidado, para manos listas en poco tiempo."),
    ("pies", ("calcetin",), "Calcetín hidratante con calor suave: pies más suaves y cuidados."),
    ("pies", ("retirar",), "Retirada segura del esmalte semipermanente o gel en los pies."),
    ("pies", ("limar",), "Suplemento para limar durezas y dar forma a la uña."),
    ("pies", ("",), "Esmaltado tradicional de pies con acabado cuidado."),
    ("facial", ("labios",), "Tratamiento hidratante y suavizante para unos labios cuidados."),
    ("facial", ("",), "Tratamiento facial personalizado según tu tipo de piel: limpia, trata y deja la piel cuidada. Te asesoramos en cabina."),
    ("corporal", ("nupcial", "mamá", "mama"), "Ritual de belleza completo para un día especial: cuidado de cuerpo y piel en una sesión de relax."),
    ("corporal", ("peeling", "renovaci"), "Exfoliación corporal con hidratación posterior. Elimina células muertas y deja la piel suave y luminosa."),
    ("corporal", ("",), "Tratamiento corporal para cuidar y renovar la piel. Te asesoramos en cabina."),
    ("mirada", ("curso",), "Curso de automaquillaje: aprende a maquillarte según tu rostro, con productos y técnicas para el día a día."),
]


def _descripcion(s) -> str:
    """Qué trata el servicio: su texto web; si no lo tiene, el de la web nueva por palabras clave; si tampoco, el de su familia."""
    if getattr(s, "descripcion", ""):
        return s.descripcion
    global _REGLAS_TEXTOS
    from .nucleo.catalogo import TEXTOS_WEB, _palabras, texto_web_para
    if _REGLAS_TEXTOS is None:
        _REGLAS_TEXTOS = json.loads(TEXTOS_WEB.read_text(encoding="utf-8"))
    t = texto_web_para(s.nombre, _REGLAS_TEXTOS)
    if t:
        return t
    fam = " ".join(_palabras(s.familia or s.categoria or ""))
    nombre = " ".join(_palabras(s.nombre))
    for f, claves, texto in _TEXTOS_FAMILIA:
        if fam.startswith(f) and any(c in nombre for c in claves):
            return texto
    return "Tratamiento de belleza personalizado. Te asesoramos en el centro."


_REGLAS_TEXTOS: list | None = None


@router.get("/catalogo")
def catalogo(a: Asistente = Depends(get_asistente)) -> dict:
    por_categoria: dict[str, list[dict]] = {}
    for s in a.agenda.servicios():
        por_categoria.setdefault(_nombre_categoria(s.familia or s.categoria), []).append(
            {"id": s.id, "nombre": s.nombre, "precio": s.precio, "duracion_min": s.duracion_min,
             "descripcion": _descripcion(s)})
    # «Otros servicios» (los sin categoría real) va al final
    categorias = [{"nombre": n, "servicios": sorted(v, key=lambda x: x["nombre"])}
                  for n, v in sorted(por_categoria.items(), key=lambda kv: (kv[0] == CATEGORIA_OTROS, kv[0]))]
    equipo = [{"id": int(i), "nombre": n} for i, n in a.s.empleadas.items()]
    return {"negocio": a.s.nombre_negocio, "categorias": categorias, "profesionales": equipo,
            "dias_adelante": DIAS_ADELANTE, "bienvenida_pct": pct_configurado(), "horas_minimas_cambio": a.s.horas_minimas_cambio,
            # Página de la política de privacidad (web nueva); sin ella, solo se enseña el texto de la casilla
            "privacidad_url": _url_privacidad()}


@router.get("/huecos")
def huecos(request: Request, servicios: str, fecha: str, empleada: int | None = None,
           a: Asistente = Depends(get_asistente)) -> dict:
    _limitar("c:" + _ip(request), LIMITE_CONSULTAS)
    try:
        ids = [int(x) for x in servicios.split(",") if x]
    except ValueError:
        raise HTTPException(400, "servicios mal indicados") from None
    lista = _servicios_ok(a, ids)
    _fecha_ok(a, fecha)
    libres = _huecos(a, fecha, ids, empleada)
    # Una sola entrada por hora; con «cualquiera» se queda la profesional que no deja hueco suelto.
    por_hora: dict[str, dict] = {}
    for h in sorted(libres, key=lambda h: h["hora"]):
        por_hora.setdefault(h["hora"], {"hora": h["hora"], "profesionales": []})["profesionales"].append(h["user"])
    return {"fecha": fecha, "duracion_min": sum(s.duracion_min for s in lista),
            "precio": sum(s.precio for s in lista), "horas": list(por_hora.values())}


def dias_libres(a: Asistente, ids: list[int], desde: str, dias: int, empleada: int | None) -> dict:
    """Qué días de una quincena tienen algún hueco (para pintar el calendario)."""
    if not re.match(r"^\d{4}-\d\d-\d\d$", desde):
        raise HTTPException(400, "fecha con formato incorrecto")
    try:
        inicio = max(date.fromisoformat(desde), datetime.now(a.tz).date())
    except ValueError:
        raise HTTPException(400, "fecha con formato incorrecto") from None
    salida = []
    for n in range(max(1, min(dias, 14))):
        dia = inicio + timedelta(days=n)
        if dia.weekday() == 6 or dia > datetime.now(a.tz).date() + timedelta(days=DIAS_ADELANTE):
            continue
        if _huecos(a, dia.isoformat(), ids, empleada):
            salida.append(dia.isoformat())
    return {"dias": salida}


@router.get("/dias")
def dias_con_hueco(request: Request, servicios: str, desde: str, dias: int = 14, empleada: int | None = None,
                   a: Asistente = Depends(get_asistente)) -> dict:
    _limitar("d:" + _ip(request), (40, 3600))
    try:
        ids = [int(x) for x in servicios.split(",") if x]
    except ValueError:
        raise HTTPException(400, "servicios mal indicados") from None
    _servicios_ok(a, ids)
    return dias_libres(a, ids, desde, dias, empleada)


class Reserva(BaseModel):
    servicio_ids: list[int]
    fecha: str
    hora: str = Field(pattern=r"^\d\d:\d\d$")
    empleada_id: int | None = None
    nombre: str = Field(min_length=1, max_length=60)
    apellido1: str = Field(min_length=1, max_length=60)
    apellido2: str = Field(default="", max_length=60)
    telefono: str = Field(min_length=9, max_length=20)
    email: str = Field(max_length=120)
    fecha_nacimiento: str
    acepta_privacidad: bool
    codigo: str = Field(default="", max_length=10)
    web: str = ""  # trampa para robots: una persona no lo rellena


def normalizar_movil(texto: str) -> str:
    digitos = re.sub(r"\D", "", texto)
    if digitos.startswith("0034"):
        digitos = digitos[2:]
    if len(digitos) == 9:
        digitos = "34" + digitos
    if not re.match(r"^34[6-9]\d{8}$", digitos):
        raise HTTPException(400, "El móvil no parece válido (9 cifras)")
    return digitos


class PedirCodigo(BaseModel):
    telefono: str = Field(min_length=9, max_length=20)
    web: str = ""


def _ritmo(tel: str) -> tuple[float, list[float]]:
    """Límites de peticiones de código por móvil: (ahora, envíos de la última hora). 429 si se pasa."""
    ahora = time.monotonic()
    previo = _codigos.get(tel)
    if previo and ahora - previo["enviado"] < CODIGO_ESPERA_S:
        raise HTTPException(429, "Espera unos segundos antes de pedir otro código")
    envios = [t for t in (previo or {}).get("envios", []) if ahora - t < 3600]
    if len(envios) >= CODIGO_POR_HORA:
        raise HTTPException(429, "Ya te hemos enviado varios códigos; prueba más tarde o llámanos al 954 42 48 13")
    return ahora, envios


def _guardar_codigo(tel: str, codigo: str, ahora: float, envios: list[float]) -> None:
    sal = secrets.token_hex(8)
    _codigos[tel] = {"hash": _hash(tel, codigo, sal), "sal": sal, "caduca": ahora + CODIGO_VALE_S,
                     "fallos": 0, "enviado": ahora, "envios": envios + [ahora]}


def _canales_codigo() -> list[str]:
    """Orden de canales para mandar el código (CODIGO_CANALES, p. ej. «sms,whatsapp»). El primero que funcione vale.
    Sin SMS configurado se ignora «sms»."""
    pedidos = [c.strip().lower() for c in os.environ.get("CODIGO_CANALES", "sms,whatsapp").split(",")]
    canales = [c for c in pedidos if c in ("sms", "whatsapp") and (c != "sms" or sms_configurado())]
    return canales or ["whatsapp"]


def mandar_codigo(tel: str, wa: WhatsAppClient) -> str:
    """Manda un código de 6 cifras al móvil `tel` (ya normalizado), con sus límites, por el canal configurado
    (por defecto SMS y, si falla, WhatsApp). Devuelve el canal que funcionó: «sms» o «whatsapp»."""
    ahora, envios = _ritmo(tel)
    codigo = f"{secrets.randbelow(10**6):06d}"
    enviado = ""
    for canal in _canales_codigo():
        try:
            if canal == "sms":
                enviar_sms(tel, f"Tu código de Selfie Beauty es {codigo}. Caduca en {CODIGO_VALE_S // 60} minutos.")
            else:
                wa.enviar_codigo(tel, _plantilla_codigo(), codigo)
            enviado = canal
            break
        except Exception:  # noqa: BLE001 - Meta rechaza números sin WhatsApp o plantilla sin aprobar; el SMS puede fallar
            log.exception("No se pudo enviar el código por %s", canal)
    if not enviado:
        raise HTTPException(503, "No hemos podido enviarte el código; llámanos al 954 42 48 13")
    _guardar_codigo(tel, codigo, ahora, envios)
    return enviado


def codigo_por_mensaje(tel: str) -> str:
    """Código para quien ha escrito «Quiero entrar» al WhatsApp del centro. Se contesta dentro de la ventana de
    24 h (sin plantilla, sin coste): vale igual que el de la plantilla porque el móvil lo da WhatsApp."""
    ahora, envios = _ritmo(tel)
    codigo = f"{secrets.randbelow(10**6):06d}"
    _guardar_codigo(tel, codigo, ahora, envios)
    return codigo


FRASE_ENTRAR = "quiero entrar"


def es_peticion_de_codigo(texto: str) -> bool:
    limpio = re.sub(r"[^a-z ]", "", _normalizar(texto or "")).strip()
    return limpio == FRASE_ENTRAR


@router.post("/codigo")
def pedir_codigo(p: PedirCodigo, request: Request, wa: WhatsAppClient = Depends(get_whatsapp)) -> dict:
    """Manda por SMS (o WhatsApp si el SMS falla) un código de 6 cifras al móvil de quien reserva."""
    if p.web:
        return {"ok": True, "vale_s": CODIGO_VALE_S}
    _limitar("k:" + _ip(request), (10, 3600))
    canal = mandar_codigo(normalizar_movil(p.telefono), wa)
    return {"ok": True, "vale_s": CODIGO_VALE_S, "canal": canal}


def _ficha_existente(a: Asistente, telefono: str, nombre: str) -> dict | None:
    """Ficha de ese móvil cuyo nombre coincide. Si el número es de otra persona (familia), se abre otra ficha."""
    for c in a.agenda.clientes_por_movil(telefono):
        if _normalizar(str(c.get("nombre", ""))).split()[:1] == _normalizar(nombre).split()[:1]:
            return c
    return None


@router.post("/reservar", status_code=201)
def reservar(r: Reserva, request: Request, a: Asistente = Depends(get_asistente)) -> dict:
    if r.web:  # robot: se responde como si fuera bien
        return {"ok": True, "mensaje": "Cita reservada"}
    _limitar("r:" + _ip(request), LIMITE_IP)
    if not r.acepta_privacidad:
        raise HTTPException(400, "Hay que aceptar la política de privacidad")
    digitos = normalizar_movil(r.telefono)
    comprobar_codigo(digitos, r.codigo)
    servicios = _servicios_ok(a, r.servicio_ids)
    _fecha_ok(a, r.fecha)
    ids = sorted(r.servicio_ids, key=lambda i: _orden_en_cita(a.agenda.servicio(i)))
    libres = [h for h in _huecos(a, r.fecha, ids, r.empleada_id) if h["hora"] == r.hora]
    if not libres:
        raise HTTPException(409, "Esa hora acaba de ocuparse; elige otra")
    # Con «cualquiera», la primera profesional libre a esa hora
    empleada = r.empleada_id or libres[0]["user"]
    try:
        datos = _datos_ficha_nueva({"nombre": r.nombre, "apellido1": r.apellido1, "apellido2": r.apellido2,
                                    "email": r.email, "fecha_nacimiento": r.fecha_nacimiento})
    except ValueError as e:
        raise HTTPException(400, str(e).split(". Pídeselos")[0].replace("no tiene ficha: para abrírsela ", "")) from None
    try:
        cliente = _ficha_existente(a, digitos, r.nombre)
        nueva_ficha = False
        if cliente is not None:
            futuras = a._citas_vigentes(int(cliente["id"]))
            if len(futuras) >= MAX_CITAS_FUTURAS:
                raise HTTPException(409, "Ya tienes varias citas próximas; llámanos al 954 42 48 13 para esta")
        else:
            # «Nueva»: sin ninguna ficha con ese móvil (la de un familiar con el mismo número tampoco vale)
            nueva_ficha = not a.agenda.clientes_por_movil(digitos)
            cliente = a.agenda.crear_cliente(telefono=digitos, origen="Reserva online", **datos)
            a._alta_en_nucleo(digitos, cliente)
        titulo = " + ".join(s.nombre for s in servicios)
        cita = a.agenda.crear_cita(
            fecha=r.fecha, hora_inicio=r.hora, servicio_ids=ids, empleada_id=empleada,
            cliente_id=int(cliente["id"]), titulo=titulo, observaciones="Reservada desde la web de reservas",
            profesional_pedida=bool(r.empleada_id))
    except KoiboxError:
        log.exception("No se pudo reservar desde la web")
        raise HTTPException(503, "No hemos podido reservar ahora; llámanos al 954 42 48 13") from None
    _codigos.pop(digitos, None)  # de un solo uso
    precio = sum(s.precio for s in servicios)
    pct = marcar_alta_web(nucleo_global(), cliente) if nueva_ficha else 0
    precio_final = round(float(precio) * (100 - pct) / 100, 2) if pct else precio
    enlace = a._enlace_si_reincidente(digitos, precio_final, f"Cita {r.fecha} {r.hora}: {titulo}")
    # Pago opcional con el descuento ya aplicado (solo si el TPV está configurado; si no, no hay enlace y no pasa nada)
    senal = None if enlace else a._enlace_senal(cita.get("id"), pct)
    pago_opcional = None if (enlace or senal or not pct) else enlace_de_pago(digitos, precio_final, f"Cita {r.fecha} {r.hora}: {titulo} (−{pct} % bienvenida)")
    return {"ok": True, "pago_enlace": enlace or (senal[0] if senal else None), "pago_tipo": "adelanto" if enlace else ("senal" if senal else None),
            "senal_retencion_min": senal[1] if senal else None, "pago_opcional_enlace": pago_opcional,
            "bienvenida_pct": pct, "precio_original": precio, "cita_id": cita.get("id"), "fecha": r.fecha, "hora": r.hora, "servicio": titulo,
            "profesional": a.s.empleadas.get(str(empleada), ""), "precio": precio_final,
            "duracion_min": sum(s.duracion_min for s in servicios),
            "mensaje": mensaje_cita("✅ Cita reservada", r.fecha, r.hora, a.s.empleadas.get(str(empleada), ""),
                                    [s.nombre for s in servicios], precio_final,
                                    (f"🎁 Incluye tu {pct} % de bienvenida (alta por la web).\n" if pct else "") + "¡Te esperamos! 😊")}
