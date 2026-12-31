"""Servidor web: recibe los webhooks de WhatsApp y contesta con el asistente.

Arranque: uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import anthropic
import httpx

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .assistant import Asistente
from .config import Settings
from .url_publica import url_publica
from .koibox import KoiboxClient
from .cuenta_clienta import router as router_cuenta_clienta
from .mis_citas import router as router_mis_citas
from . import reservas
from .reservas import router as router_reservas
from .nucleo import baja_publicidad
from .nucleo.api import Quien, quien, solo_admin, router as router_nucleo
from .nucleo.bonos import router as router_bonos
from .nucleo.buscador import router as router_buscador
from .nucleo.consultas import router as router_consultas
from .nucleo.tarjeta_video import router as router_tarjeta_video
from .nucleo.tarjeta_regalo_web import publico as router_tarjeta_regalo_publico, router as router_tarjeta_regalo
from .nucleo.catalogo import router as router_catalogo
from .nucleo.escandallos import router as router_escandallos
from .nucleo.centralita import router as router_centralita
from .nucleo.equipo import router as router_equipo
from .nucleo.estadisticas import router as router_estadisticas
from .nucleo.buzon import router as router_buzon
from .nucleo.claves_api import router as router_claves_api, externo as router_api_externa
from .nucleo.limpieza_pruebas import router as router_limpieza
from .nucleo.banco import router as router_banco
from .nucleo.redsys import router as router_redsys
from .nucleo.promos import router as router_promos
from .nucleo.facturas import router as router_facturas
from .nucleo.proveedores import router as router_proveedores
from .nucleo.dropbox import router as router_dropbox
from .nucleo.hoja_facturas import router as router_hoja_facturas
from .nucleo.google_contactos import router as router_google_contactos
from .nucleo.horarios import router as router_horarios
from .nucleo.personal import router as router_personal
from .nucleo.asistencia import router as router_asistencia
from .nucleo.agenda import router as router_agenda
from .nucleo.clientas_lista import router as router_clientas_lista
from .nucleo.duplicados import router as router_duplicados
from .nucleo.flowww import router as router_flowww
from .nucleo.nuevas import router as router_nuevas
from .nucleo.bienvenida import router as router_bienvenida
from .nucleo.tickets import router as router_tickets
from .nucleo.caja import router as router_caja
from .nucleo.caja2 import router as router_caja2
from .nucleo.marketing import router as router_marketing
from .nucleo.fidelidad import router as router_fidelidad
from .nucleo.temporadas import publico as router_publico_temporadas, router as router_temporadas
from .nucleo.traducciones import publico as router_publico_traducciones, router as router_traducciones
from .nucleo.campanas import publico as router_publico_promo, router as router_campanas
from .nucleo.estados import router as router_estados
from .nucleo.instagram_marketing import atender_comentario, router as router_instagram_mk
from .nucleo.beneficio import router as router_beneficio
from .nucleo.control import router as router_control
from .nucleo.caja_panel import router as router_caja_panel
from .nucleo.recursos import router as router_recursos
from .nucleo.salud import router as router_salud
from .nucleo.nucleo import nucleo_global
from .nucleo.planificador import bucle as bucle_nucleo, bucle_avisos_cita, bucle_google_contactos
from .instagram import InstagramClient, clave as clave_ig, es_clave as es_ig, extraer_comentarios, extraer_directos, sin_prefijo
from .store import Store
from .web_chat import router as router_web_chat
from .nucleo.ajustes_llamadas import router as router_ajustes_llamadas
from .nucleo.diagnostico_voz import router as router_diagnostico_voz
from .nucleo.avisos_empleada import router as router_avisos_empleada
from .voz import router as router_voz
from .whatsapp import WhatsAppClient, envio_manual, envios_automaticos, extraer_mensajes, firma_valida

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("selfie")

app = FastAPI(title="Selfie Beauty · asistente de WhatsApp y núcleo de gestión",
              docs_url=None, redoc_url=None, openapi_url=None)  # sin mapa público de rutas
# La web estática (selfie-beauty.com, en DonDominio) llama al chat de OlivIA en esta app: solo ese origen (chat POST y lecturas públicas GET)
app.add_middleware(CORSMiddleware, allow_origins=["https://selfie-beauty.com", "https://www.selfie-beauty.com"],
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Content-Type"], max_age=86400)
app.include_router(router_nucleo)
app.include_router(router_reservas)
app.include_router(router_web_chat)
app.include_router(router_voz)
app.include_router(router_mis_citas)
app.include_router(router_cuenta_clienta)
app.include_router(router_equipo)
app.include_router(router_centralita)
app.include_router(router_ajustes_llamadas)
app.include_router(router_diagnostico_voz)
app.include_router(router_avisos_empleada)
app.include_router(router_salud)
app.include_router(router_recursos)
app.include_router(router_buscador)
app.include_router(router_consultas)
app.include_router(router_tarjeta_video)
app.include_router(router_tarjeta_regalo_publico)
app.include_router(router_tarjeta_regalo)
# Módulos copiados de Koibox (catálogo y stock, bonos, horarios, estadísticas)
for _r in (router_catalogo, router_escandallos, router_facturas, router_bonos, router_horarios, router_estadisticas, router_agenda, router_clientas_lista,
           router_nuevas, router_bienvenida, router_tickets, router_caja, router_caja2, router_beneficio, router_marketing, router_fidelidad, router_campanas, router_estados, router_publico_promo, router_temporadas, router_publico_temporadas, router_traducciones, router_publico_traducciones, router_instagram_mk, router_duplicados,
           router_flowww, router_personal, router_asistencia, router_banco, router_buzon, router_redsys, router_promos, router_proveedores, router_dropbox, router_hoja_facturas, router_google_contactos, router_control, router_caja_panel, router_claves_api, router_api_externa, router_limpieza):
    app.include_router(_r)


@app.get("/firmar/{token}", include_in_schema=False)
def pagina_firma(token: str) -> Response:
    """Página pública donde la clienta lee y firma un consentimiento (los datos los pide por la API)."""
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(os.path.dirname(__file__), "equipo", "firmar.html"),
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "X-Robots-Tag": "noindex"})
@app.get("/reservar", include_in_schema=False)
def reservar_sin_barra() -> RedirectResponse:
    return RedirectResponse("/reservar/")


@app.post("/equipo/compartir", include_in_schema=False)
def compartir_sin_sw() -> RedirectResponse:
    """«Compartir» desde el móvil lo recoge el service worker; si aún no está instalado, se abre la app sin más."""
    return RedirectResponse("/equipo/", status_code=303)


@app.get("/equipo", include_in_schema=False)
def equipo_sin_barra() -> RedirectResponse:
    return RedirectResponse("/equipo/")


# App del equipo (PWA): bandeja, agenda y fichas. Habla con /api/v1.
app.mount("/equipo", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "equipo"), html=True),
          name="equipo")


# Reservas para clientas (web adaptable, sin tiendas de apps). Habla con /api/reservas.
app.mount("/reservar", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "reservar"), html=True),
          name="reservar")


@app.middleware("http")
async def equipo_sin_cache_vieja(request: Request, call_next):
    """La app del equipo se revalida en cada carga: tras un despliegue se ve la versión nueva sin
    tener que forzar la recarga (el navegador solo baja lo que ha cambiado)."""
    # Enlaces antiguos con la dirección de Railway que las clientas ya tienen: a la dirección propia
    destino = url_publica()
    if (request.method == "GET" and request.url.hostname and request.url.hostname.endswith(".railway.app")
            and not destino.endswith(".railway.app")
            and request.url.path.startswith(("/reservar", "/pagar/", "/firmar/", "/condiciones-pago"))):
        return RedirectResponse(destino + request.url.path + (f"?{request.url.query}" if request.url.query else ""), 307)
    respuesta = await call_next(request)
    # Cabeceras de endurecimiento (no hay CSP: las páginas llevan scripts y estilos en línea)
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    # La guía se abre dentro de la propia app (botón «Guía»): solo ella puede enmarcarla
    respuesta.headers.setdefault("X-Frame-Options", "SAMEORIGIN" if request.url.path == "/equipo/guia.html" else "DENY")
    respuesta.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    respuesta.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    respuesta.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path.startswith(("/equipo/", "/reservar/")):
        respuesta.headers["Cache-Control"] = "no-cache"
    # Mientras la web nueva se sirva desde la dirección de Railway, que no la indexe Google (duplicaría selfie-beauty.com)
    if request.url.hostname and request.url.hostname.endswith(".railway.app"):
        respuesta.headers.setdefault("X-Robots-Tag", "noindex")
    return respuesta

# Mismo mensaje que la respuesta rápida "audiosyllamadas" del equipo
SOLO_TEXTO = ("Buenas, no podemos escuchar audios ni llamadas de WhatsApp (llamadas normales sí). "
              "¿Nos lo escribes, por favor? Si prefieres, llámanos al 954 42 48 13.")


@lru_cache
def componentes() -> tuple[Settings, Store, WhatsAppClient, Asistente]:
    s = Settings.from_env()
    store = Store(s.db_path)
    wa = WhatsAppClient(s.wa_token, s.wa_phone_number_id, s.graph_api_version)
    koibox = KoiboxClient(s.koibox_api_key, s.koibox_base_url)
    n = nucleo_global()
    if s.modo_olivia and n is not None:
        # Modo OlivIA: la agenda es la base de datos propia; no se escribe nada en Koibox
        from dataclasses import replace

        from .nucleo.agenda_propia import AgendaOlivia, EmpleadasOlivia
        n.modo_olivia = True
        agenda = AgendaOlivia(n.sesiones, EmpleadasOlivia(n.sesiones, s.empleadas))
        s = replace(s, cambios_citas=True, estado_anulada_id=agenda.estado_anulada_id(), empleadas=agenda.empleadas)
        koibox = agenda
        log.info("Modo OlivIA activo: el asistente no escribe en Koibox")
    elif s.modo_olivia:
        log.warning("MODO_OLIVIA sin núcleo (NUCLEO=no): el asistente sigue con Koibox")

    def avisar_equipo(telefono: str, motivo: str) -> None:
        n = nucleo_global()
        if n is not None:
            n.marcar_pasada(telefono)  # en la bandeja parpadea hasta que una compañera lo abra
        # Solo llega si la persona avisada escribió al número en las últimas 24 h (regla de Meta).
        quien = f"por Instagram (chat {sin_prefijo(telefono)}, mira la bandeja de la app)" if es_ig(telefono) else f"por WhatsApp a +{telefono}"
        for destino in s.avisos_a:
            with envio_manual():  # aviso interno a las compañeras, no a clientas
                wa.enviar_texto(destino, f"Atender {quien}: {motivo}")

    asistente = Asistente(s, koibox, store, avisar_equipo=avisar_equipo, fichas=nucleo_global())
    asistente.enviar_plantilla = wa.enviar_plantilla
    asistente.enviar_texto = wa.enviar_texto  # el detalle de las citas hechas por teléfono va al WhatsApp
    return s, store, wa, asistente


@app.on_event("startup")
def suscribir_waba() -> None:
    """Pide a Meta que mande los mensajes de la cuenta de WhatsApp (WA_WABA_ID) a esta app.

    Es idempotente: si ya estaba suscrita, no cambia nada. Sin esto, Meta no reenvía
    los mensajes reales al webhook aunque el webhook esté verificado.
    """
    waba = os.environ.get("WA_WABA_ID", "").strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not (waba.isdigit() and token):
        return
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    try:
        r = httpx.post(f"https://graph.facebook.com/{version}/{waba}/subscribed_apps",
                       headers={"Authorization": f"Bearer {token}"}, timeout=15)
        log.info("Suscripción de la cuenta de WhatsApp %s a la app: %s %s",
                 waba, r.status_code, r.text[:300])
    except httpx.HTTPError:
        log.exception("No se pudo suscribir la cuenta de WhatsApp %s", waba)


@app.on_event("startup")
async def arrancar_nucleo() -> None:
    """Base de datos del núcleo y sus tareas periódicas. Si falla, el asistente sigue."""
    import asyncio

    n = nucleo_global()
    if n is None:
        return
    conectar_whatsapp_a_bandeja(n)
    log.info("Núcleo listo (%s); copia de Koibox %s", n.engine.dialect.name,
             "activa" if n.sync_activo else "apagada (SYNC_KOIBOX=no)")
    app.state.tarea_nucleo = asyncio.create_task(bucle_nucleo(n, os.environ.get("TZ_NEGOCIO", "Europe/Madrid")))
    app.state.tarea_google_contactos = asyncio.create_task(bucle_google_contactos(n))
    app.state.tarea_avisos_cita = asyncio.create_task(bucle_avisos_cita(n))
    # Traducciones al inglés y francés de lo que falte (web y reservas), en un hilo y sin frenar el arranque
    from .nucleo.traducciones import generar_en_segundo_plano
    generar_en_segundo_plano(n.sesiones)


@lru_cache
def instagram_cliente() -> InstagramClient | None:
    """Cliente de Instagram si hay token de la página (IG_TOKEN); si no, el canal queda apagado."""
    token = os.environ.get("IG_TOKEN", "").strip()
    if not token:
        return None
    return InstagramClient(token, os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version),
                           envio_id=os.environ.get("IG_ENVIO_ID", "").strip() or "me",
                           host=os.environ.get("IG_HOST", "").strip() or "graph.facebook.com")


def _suscribir_cuenta_instagram(cuenta: str) -> dict:
    """Con el token de usuario del sistema, Meta manda los avisos de la CUENTA de Instagram solo si la app está
    suscrita a ella (POST /{cuenta}/subscribed_apps). Idempotente."""
    ig = instagram_cliente()
    if ig is None:
        return {"error": "falta IG_TOKEN"}
    try:
        r = ig._http.post(f"{ig._base}/{cuenta}/subscribed_apps", headers=ig._headers,
                          params=ig._p({"subscribed_fields": "messages,messaging_postbacks,comments"}))
        return {"codigo": r.status_code, "respuesta": r.text[:300]}
    except httpx.HTTPError as e:
        return {"error": type(e).__name__}


@app.on_event("startup")
def suscribir_cuenta_instagram() -> None:
    cuenta = os.environ.get("IG_CUENTA_ID", "").strip()
    if cuenta.isdigit():
        log.info("Suscripción de la cuenta de Instagram %s: %s", cuenta, _suscribir_cuenta_instagram(cuenta))


@app.on_event("startup")
def suscribir_pagina_instagram() -> None:
    """Idempotente: pide a Meta que mande a esta app los mensajes de la página de Facebook (IG_PAGE_ID)."""
    ig, pagina = instagram_cliente(), os.environ.get("IG_PAGE_ID", "").strip()
    if ig is None or not pagina.isdigit():
        return
    try:
        r = ig.suscribir_pagina(pagina)
        log.info("Suscripción de la página %s a la app (Instagram): %s %s", pagina, r.status_code, r.text[:300])
    except httpx.HTTPError:
        log.exception("No se pudo suscribir la página %s", pagina)


def conectar_whatsapp_a_bandeja(n) -> None:
    """Deja que la app del equipo conteste por WhatsApp (si hay claves de Meta) y pause al asistente."""
    ig = instagram_cliente()
    if ig is not None:
        def enviar_ig(igsid: str, texto: str) -> str | None:
            with envio_manual():
                return ig.enviar_texto(igsid, texto).get("message_id")
        n.enviar_instagram = enviar_ig
        n.instagram = ig
    if not (os.environ.get("WA_TOKEN", "").strip() and os.environ.get("WA_PHONE_NUMBER_ID", "").strip()):
        return

    def enviar(telefono: str, texto: str, responde_a: str | None = None) -> str | None:
        with envio_manual():
            respuesta = componentes()[2].enviar_texto(telefono, texto, responde_a)
        return (respuesta.get("messages") or [{}])[0].get("id")

    n.enviar_whatsapp = enviar

    def reaccionar(telefono: str, wamid: str, emoji: str) -> None:
        with envio_manual():
            componentes()[2].enviar_reaccion(telefono, wamid, emoji)

    n.reaccionar_whatsapp = reaccionar

    def reabrir(telefono: str, nombre: str) -> str | None:
        """Reabre el chat fuera de las 24 h con la plantilla de reapertura ({{1}} = nombre de pila)."""
        plantilla = os.environ.get("WA_PLANTILLA_REABRIR", "reabrir_conversacion").strip() or "reabrir_conversacion"
        with envio_manual():
            respuesta = componentes()[2].enviar_plantilla(telefono, plantilla, [nombre])
        return (respuesta.get("messages") or [{}])[0].get("id")

    n.reabrir_whatsapp = reabrir

    def enviar_pago(telefono: str, nombre: str, concepto: str, importe: str, token: str) -> str | None:
        """Enlace de pago de una señal fuera de las 24 h: plantilla aprobada por Meta (botón con el final del enlace)."""
        from .nucleo.senal_cita import PLANTILLA_PAGO
        plantilla = os.environ.get("WA_PLANTILLA_PAGO", PLANTILLA_PAGO).strip() or PLANTILLA_PAGO
        limpio = lambda x: " ".join(str(x).split())[:120] or "-"  # noqa: E731 - Meta no admite saltos de línea en variables
        with envio_manual():
            respuesta = componentes()[2].enviar_plantilla(telefono, plantilla, [limpio(nombre or "clienta"), limpio(concepto), limpio(importe)],
                                                          boton_url=token)
        return (respuesta.get("messages") or [{}])[0].get("id")

    n.enviar_pago_whatsapp = enviar_pago

    def fichas_por_llamada() -> int:
        from .confirmar_ficha import ciclo
        _, store, wa, _ = componentes()
        return ciclo(n, store, wa)

    n.ciclo_fichas_por_llamada = fichas_por_llamada

    def avisos_cita() -> int:
        from .avisos_cita import ciclo
        _, store, wa, _ = componentes()
        return ciclo(n, store, wa)

    n.ciclo_avisos_cita = avisos_cita
    n.pausar_asistente = lambda telefono: componentes()[1].pasar_a_humano(telefono, por="equipo")
    n.estado_asistente = lambda telefono: componentes()[1].pausa_hasta(telefono)
    n.reanudar_asistente = lambda telefono: componentes()[1].devolver_al_asistente(telefono)
    n.olvidar_asistente = lambda telefono: componentes()[1].olvidar(telefono)


def guardar_en_bandeja(**datos) -> None:
    n = nucleo_global()
    if n is not None:
        n.registrar_whatsapp(**datos)


@app.get("/salud")
def salud() -> dict:
    return {"ok": True}


VARIABLES = ("KOIBOX_API_KEY", "ANTHROPIC_API_KEY", "WA_TOKEN", "WA_PHONE_NUMBER_ID",
             "WA_VERIFY_TOKEN", "WA_APP_SECRET")


@app.get("/diagnostico")
def diagnostico(waba: str | None = None) -> dict:
    """Comprueba que cada servicio responde con las claves puestas, sin mostrar ninguna clave."""
    env = {k: bool(os.environ.get(k, "").strip()) for k in VARIABLES}
    resultado: dict = {"variables_puestas": env}
    # Cambiar y anular citas por WhatsApp: solo funcionan con CAMBIOS_CITAS=si; anular pide además ESTADO_ANULADA_ID
    resultado["cambios_citas"] = {
        "cambiar_activo": os.environ.get("CAMBIOS_CITAS", "no").strip().lower() in ("si", "sí", "1", "true"),
        "anular_activo": bool(os.environ.get("ESTADO_ANULADA_ID", "").strip())
                         and os.environ.get("CAMBIOS_CITAS", "no").strip().lower() in ("si", "sí", "1", "true"),
    }

    if env["KOIBOX_API_KEY"]:
        try:
            k = KoiboxClient(os.environ["KOIBOX_API_KEY"].strip(),
                             os.environ.get("KOIBOX_BASE_URL", Settings.koibox_base_url))
            resultado["koibox"] = {"ok": True, "servicios_online": len(k.servicios())}
        except Exception as e:  # noqa: BLE001 - se informa del tipo de error, nada más
            resultado["koibox"] = {"ok": False, "error": type(e).__name__, "detalle": str(e)[:200]}

    if env["ANTHROPIC_API_KEY"]:
        modelo = os.environ.get("CLAUDE_MODEL", Settings.claude_model)
        try:
            anthropic.Anthropic().models.retrieve(modelo)
            resultado["claude"] = {"ok": True, "modelo": modelo}
        except anthropic.APIError as e:
            resultado["claude"] = {"ok": False, "modelo": modelo, "error": type(e).__name__}

    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    if env["WA_TOKEN"] and env["WA_PHONE_NUMBER_ID"]:
        try:
            r = httpx.get(
                f"https://graph.facebook.com/{version}/{os.environ['WA_PHONE_NUMBER_ID'].strip()}",
                params={"fields": "display_phone_number,verified_name"},
                headers={"Authorization": f"Bearer {os.environ['WA_TOKEN'].strip()}"},
                timeout=15,
            )
            datos = r.json()
            resultado["whatsapp"] = ({"ok": True, "numero": datos.get("display_phone_number"),
                                      "nombre": datos.get("verified_name")}
                                     if r.status_code == 200 else
                                     {"ok": False, "error": datos.get("error", {}).get("message", r.status_code)})
        except httpx.HTTPError as e:
            resultado["whatsapp"] = {"ok": False, "error": type(e).__name__}

    # ¿Está la cuenta de WhatsApp (WABA) enviando sus webhooks a alguna app? Solo lectura.
    if waba and waba.isdigit() and env["WA_TOKEN"]:
        try:
            r = httpx.get(
                f"https://graph.facebook.com/{version}/{waba}/subscribed_apps",
                headers={"Authorization": f"Bearer {os.environ['WA_TOKEN'].strip()}"},
                timeout=15,
            )
            datos = r.json()
            resultado["waba_apps_suscritas"] = (
                [a.get("whatsapp_business_api_data", {}).get("name") for a in datos.get("data", [])]
                if r.status_code == 200 else {"error": datos.get("error", {}).get("message")})
        except httpx.HTTPError as e:
            resultado["waba_apps_suscritas"] = {"error": type(e).__name__}
    return resultado


_ULTIMOS_ESTADOS: list[dict] = []
_AVISOS_RECIBIDOS: list[dict] = []  # últimos avisos de Meta al /webhook (objeto y si la firma era válida); se pierde al reiniciar


@app.get("/diagnostico/instagram")
def diagnostico_instagram(suscribir: bool = False, _q: Quien = Depends(solo_admin)) -> dict:
    """Por qué no llegan los mensajes de Instagram: variables, token, suscripción de la página y avisos recibidos.
    Solo lectura, sin mostrar claves."""
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    token = os.environ.get("IG_TOKEN", "").strip()
    host = os.environ.get("IG_HOST", "").strip() or "graph.facebook.com"
    pagina = os.environ.get("IG_PAGE_ID", "").strip()
    cuenta = os.environ.get("IG_CUENTA_ID", "").strip()
    envio = os.environ.get("IG_ENVIO_ID", "").strip()
    salida: dict = {"variables": {"IG_TOKEN": bool(token), "IG_HOST": host, "IG_PAGE_ID": pagina or None,
                                  "IG_CUENTA_ID": cuenta or None, "IG_ENVIO_ID": envio or None},
                    "avisos_recibidos": _AVISOS_RECIBIDOS[-15:]}
    if not token:
        return salida
    cab = {"Authorization": f"Bearer {token}"}
    if suscribir and cuenta.isdigit():
        salida["suscripcion_cuenta"] = _suscribir_cuenta_instagram(cuenta)

    def get(ruta: str, **params) -> dict:
        try:
            r = httpx.get(f"https://{host}/{version}/{ruta}", params=params, headers=cab, timeout=15)
            d = r.json()
            return d if r.status_code == 200 else {"error": d.get("error", {}).get("message", r.status_code)}
        except (httpx.HTTPError, ValueError) as e:
            return {"error": type(e).__name__}

    app_id, secreto = os.environ.get("META_APP_ID", "4697601910558080").strip(), os.environ.get("WA_APP_SECRET", "").strip()
    if secreto:
        d = get("debug_token", input_token=token, access_token=f"{app_id}|{secreto}")
        info = d.get("data", d)
        salida["token"] = {k: info.get(k) for k in ("is_valid", "type", "expires_at", "data_access_expires_at",
                                                    "scopes", "granular_scopes", "error", "app_id") if k in info}
    if pagina.isdigit():
        salida["pagina_suscrita"] = get(f"{pagina}/subscribed_apps")
        salida["pagina"] = get(pagina, fields="name,instagram_business_account")
    if cuenta.isdigit():
        salida["cuenta_instagram"] = get(cuenta, fields="username,followers_count")
        salida["cuenta_suscrita"] = get(f"{cuenta}/subscribed_apps")
    return salida


@app.get("/diagnostico/envios")
def ultimos_envios(_q: Quien = Depends(solo_admin)) -> dict:
    """Últimos estados de entrega que Meta ha avisado (enviado, entregado, leído, fallido y su código de error).
    Solo últimas 4 cifras del móvil; se pierde al reiniciar."""
    return {"estados": _ULTIMOS_ESTADOS}


@app.post("/api/v1/prueba/codigo-whatsapp")
def prueba_codigo_whatsapp(telefono: str, q: Quien = Depends(quien)) -> dict:
    """Prueba para propietaria/administración: manda la plantilla del código SOLO por WhatsApp (sin SMS) y devuelve
    lo que contesta Meta. El código enviado es de prueba y no se guarda. El estado de entrega sale en /diagnostico/envios."""
    if q.rol not in ("admin", "propietaria"):
        raise HTTPException(403, "Solo administración")
    tel = reservas.normalizar_movil(telefono)
    try:
        r = componentes()[2].enviar_codigo(tel, reservas._plantilla_codigo(), "123456")
    except Exception as e:  # noqa: BLE001
        detalle = getattr(getattr(e, "response", None), "text", "") or str(e)
        return {"ok": False, "error": detalle[:800]}
    return {"ok": True, "respuesta_meta": r}


@app.get("/diagnostico/plantillas")
def plantillas_meta(waba: str | None = None, _q: Quien = Depends(solo_admin)) -> dict:
    """Estado de las plantillas de la WABA (nombre, estado, categoría, calidad). Solo lectura."""
    waba = (waba or os.environ.get("WA_WABA_ID", "")).strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not waba.isdigit() or not token:
        raise HTTPException(503, "Falta WA_WABA_ID o WA_TOKEN")
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    r = httpx.get(f"https://graph.facebook.com/{version}/{waba}/message_templates",
                  params={"fields": "name,status,category,language,quality_score,rejected_reason", "limit": 50},
                  headers={"Authorization": f"Bearer {token}"}, timeout=15)
    datos = r.json()
    if r.status_code != 200:
        return {"waba": waba, "error": datos.get("error", {}).get("message", r.status_code)}
    return {"waba": waba, "plantillas": datos.get("data", [])}


@app.post("/diagnostico/plantillas/crear-avisos")
def crear_plantillas_avisos(waba: str | None = None, _q: Quien = Depends(solo_admin)) -> dict:
    """Envía a revisión de Meta las plantillas de falta y anulación tardía con botón URL «Política de
    cancelaciones». No toca las viejas; si ya existen, Meta lo dirá en su respuesta."""
    from .avisos_cita import definicion_plantilla_boton
    waba = (waba or os.environ.get("WA_WABA_ID", "")).strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not waba.isdigit() or not token:
        raise HTTPException(503, "Falta WA_WABA_ID o WA_TOKEN")
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    salida = {}
    for tipo in ("falta", "tardia"):
        d = definicion_plantilla_boton(tipo)
        r = httpx.post(f"https://graph.facebook.com/{version}/{waba}/message_templates", json=d,
                       headers={"Authorization": f"Bearer {token}"}, timeout=20)
        salida[d["name"]] = r.json()
    return {"waba": waba, "resultado": salida}


@app.post("/diagnostico/plantillas/crear-pago")
def crear_plantilla_pago(waba: str | None = None, _q: Quien = Depends(solo_admin)) -> dict:
    """Envía a revisión de Meta la plantilla del enlace de pago de la señal (docs/plantilla-pago-senal.md)."""
    from .nucleo.senal_cita import definicion_plantilla
    waba = (waba or os.environ.get("WA_WABA_ID", "")).strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not waba.isdigit() or not token:
        raise HTTPException(503, "Falta WA_WABA_ID o WA_TOKEN")
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    r = httpx.post(f"https://graph.facebook.com/{version}/{waba}/message_templates", json=definicion_plantilla(),
                   headers={"Authorization": f"Bearer {token}"}, timeout=20)
    return {"waba": waba, "resultado": r.json()}


@app.get("/diagnostico/waba")
def datos_waba(waba: str | None = None, campos: str | None = None, _q: Quien = Depends(solo_admin)) -> dict:
    """Datos de la WABA que Meta devuelve por API (moneda, cuenta de pago, revisión, verificación). Solo lectura."""
    waba = (waba or os.environ.get("WA_WABA_ID", "")).strip()
    token = os.environ.get("WA_TOKEN", "").strip()
    if not waba.isdigit() or not token:
        raise HTTPException(503, "Falta WA_WABA_ID o WA_TOKEN")
    version = os.environ.get("GRAPH_API_VERSION", Settings.graph_api_version)
    salida: dict = {"waba": waba}
    pedidos = [c for c in (campos or "name,currency,account_review_status,business_verification_status").split(",")
               if c.strip().replace("_", "").isalnum()]
    for clave, campos_ in (("cuenta", ",".join(pedidos)), ("numeros", None)):
        ruta = f"{waba}" if campos_ else f"{waba}/phone_numbers"
        params = {"fields": campos_} if campos_ else {
            "fields": "display_phone_number,verified_name,quality_rating,status,code_verification_status,messaging_limit_tier"}
        r = httpx.get(f"https://graph.facebook.com/{version}/{ruta}", params=params,
                      headers={"Authorization": f"Bearer {token}"}, timeout=15)
        datos = r.json()
        salida[clave] = datos if r.status_code == 200 else {"error": datos.get("error", {}).get("message", r.status_code)}
    return salida


@app.get("/diagnostico/estados")
def estados_de_citas(_q: Quien = Depends(solo_admin)) -> dict:
    """Estados de cita que usa este centro en Koibox (id, nombre y cuántas citas), para
    saber qué id poner en ESTADO_ANULADA_ID. Solo lectura y sin datos de clientas."""
    clave = os.environ.get("KOIBOX_API_KEY", "").strip()
    if not clave:
        raise HTTPException(503, "Falta KOIBOX_API_KEY")
    k = KoiboxClient(clave, os.environ.get("KOIBOX_BASE_URL", Settings.koibox_base_url))
    hoy = date.today()
    citas = k.citas_entre((hoy - timedelta(days=30)).isoformat(), (hoy + timedelta(days=15)).isoformat())
    cuenta: dict[tuple, int] = {}
    for c in citas:
        e = c.get("estado")
        if isinstance(e, dict):
            clave_e = (e.get("id", e.get("value")), e.get("nombre") or e.get("text") or "")
            cuenta[clave_e] = cuenta.get(clave_e, 0) + 1
    return {"citas_revisadas": len(citas),
            "estados": [{"id": i, "nombre": n, "citas": c}
                        for (i, n), c in sorted(cuenta.items(), key=lambda x: -x[1])]}


@app.get("/diagnostico/nucleo")
def diagnostico_nucleo(_q: Quien = Depends(solo_admin)) -> dict:
    """Cuántos datos tiene el núcleo y cómo fueron las últimas copias de Koibox.
    Solo cifras: ni nombres, ni teléfonos, ni mensajes."""
    from sqlalchemy import func, select

    from .nucleo.importar import ORIGEN_EXPORTACION
    from .nucleo.modelos import (Categoria, Cita, Clienta, Conversacion, FaseServicio, LineaVenta, Mensaje, Profesional, Recurso, Servicio,
                                 Sincronizacion, Venta)

    n = nucleo_global()
    if n is None:
        return {"activo": False}
    with n.sesiones() as s:
        ultima_copia = s.scalar(select(Sincronizacion).where(Sincronizacion.tipo == "copia_seguridad").order_by(Sincronizacion.id.desc()).limit(1))
        copia = ({"cuando": ultima_copia.inicio.isoformat(), "ok": ultima_copia.ok, "error": ultima_copia.error,
                  "bytes": (ultima_copia.resumen or {}).get("bytes")} if ultima_copia else None)
        cuentas = {nombre: s.scalar(select(func.count()).select_from(modelo)) for nombre, modelo in (
            ("profesionales", Profesional), ("servicios", Servicio), ("clientas", Clienta), ("citas", Cita),
            ("conversaciones", Conversacion), ("mensajes", Mensaje), ("recursos", Recurso), ("ventas", Venta),
            ("lineas_venta", LineaVenta))}
        # Lo que llegó por las importaciones (exportaciones de Koibox subidas desde Equipo)
        cuentas["citas_importadas"] = s.scalar(select(func.count()).select_from(Cita)
                                               .where(Cita.origen == ORIGEN_EXPORTACION))
        cuentas["clientas_sin_id_koibox"] = s.scalar(select(func.count()).select_from(Clienta)
                                                     .where(Clienta.koibox_id.is_(None)))
        # Cómo van los servicios con fases (solo cifras)
        cuentas["servicios_activos"] = s.scalar(select(func.count()).select_from(Servicio).where(Servicio.activo.is_(True)))
        cuentas["servicios_con_fases"] = s.scalar(select(func.count(func.distinct(FaseServicio.servicio_id))))
        cuentas["servicios_de_combinado_koibox"] = s.scalar(select(func.count()).select_from(Servicio)
                                                            .where(Servicio.combinado_koibox_id.is_not(None)))
        cuentas["servicios_gestion_local"] = s.scalar(select(func.count()).select_from(Servicio)
                                                      .where(Servicio.gestion_local.is_(True)))
        cuentas["servicios_en_familia_combinados"] = s.scalar(
            select(func.count()).select_from(Servicio).join(Categoria, Categoria.id == Servicio.categoria_id)
            .where(Servicio.activo.is_(True), func.lower(Categoria.nombre).contains("combinad")))
        repetidos = select(func.lower(Servicio.nombre)).where(Servicio.activo.is_(True), Servicio.online.is_(True)) \
            .group_by(func.lower(Servicio.nombre)).having(func.count() > 1).subquery()
        cuentas["nombres_de_servicio_repetidos_online"] = s.scalar(select(func.count()).select_from(repetidos))
        cuentas["ventas_total_eur"] = float(s.scalar(select(func.coalesce(func.sum(Venta.total), 0))))
        copias = [{"tipo": r.tipo, "inicio": r.inicio.isoformat(), "ok": r.ok, "elementos": r.elementos,
                   "peticiones": r.peticiones, "error": (r.error or "")[:200] or None}
                  for r in s.scalars(select(Sincronizacion).order_by(Sincronizacion.id.desc()).limit(10))]
        privados = s.scalar(select(func.count()).select_from(Clienta).where(Clienta.privados_leidos_en.is_not(None)))
        revision = s.scalars(select(Sincronizacion).where(Sincronizacion.tipo == "revision_notas",
                                                          Sincronizacion.ok.is_(True))
                             .order_by(Sincronizacion.id.desc()).limit(1)).first()
    return {"activo": True, "base_de_datos": n.engine.dialect.name, "copia_koibox_activa": n.sync_activo,
            "token_api_puesto": bool(n.api_token), "secreto_avisos_puesto": bool(n.webhook_secreto),
            "cifrado_activo": bool(n.cifrador), "fichas_con_datos_privados": privados,
            "cuentas": cuentas, "copia_seguridad": copia, "ultimas_copias": copias,
            "revision_notas": ({"fecha": revision.inicio.isoformat(), **(revision.resumen or {})}
                               if revision else None)}


@app.get("/webhook")
def verificar(request: Request) -> Response:
    """Meta llama aquí una vez al configurar el webhook."""
    s = componentes()[0]
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == s.wa_verify_token:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=403)


def solo_nuestro_numero(payload: dict, phone_number_id: str) -> dict:
    """Quita los avisos de otros números de la app (p. ej. el de prueba de Meta):
    el asistente solo atiende, y solo contesta, por el número configurado."""
    if not phone_number_id:
        return payload
    entradas = []
    for entry in payload.get("entry", []):
        cambios = [c for c in entry.get("changes", [])
                   if (c.get("value", {}).get("metadata", {}) or {}).get("phone_number_id", phone_number_id)
                   == phone_number_id]
        if len(cambios) != len(entry.get("changes", [])):
            log.info("Ignorado aviso de otro número de WhatsApp (no es %s)", phone_number_id)
        entradas.append({**entry, "changes": cambios})
    return {**payload, "entry": entradas}


@app.post("/webhook")
async def recibir(request: Request, tareas: BackgroundTasks) -> dict:
    s, store, _, _ = componentes()
    cuerpo = await request.body()
    firma_ok = firma_valida(s.wa_app_secret, cuerpo, request.headers.get("X-Hub-Signature-256"))
    try:
        objeto = str(json.loads(cuerpo).get("object", "?"))
    except ValueError:
        objeto = "?"
    _AVISOS_RECIBIDOS.append({"cuando": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "objeto": objeto, "firma_ok": firma_ok})
    del _AVISOS_RECIBIDOS[:-30]
    if not firma_ok:
        raise HTTPException(status_code=401)
    crudo = json.loads(cuerpo)
    if crudo.get("object") == "instagram":
        return recibir_instagram(crudo, store, tareas)
    payload = solo_nuestro_numero(crudo, s.wa_phone_number_id)

    # Si recepción contesta desde la app del móvil (coexistencia), el asistente se calla.
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") == "smb_message_echoes":
                for eco in change.get("value", {}).get("message_echoes", []):
                    if eco.get("to"):
                        store.pasar_a_humano(eco["to"])
                        log.info("Recepción contestó a %s desde la app: asistente en pausa", eco["to"])
                        # Se guarda como ejemplo de cómo habla el equipo (ver app/estilo.py)
                        if eco.get("type") == "text":
                            store.anotar_respuesta_equipo(eco["to"], eco.get("text", {}).get("body", ""))
                        guardar_en_bandeja(telefono=eco["to"], sentido="saliente", autor="equipo",
                                           texto=_texto_eco(eco), id_externo=eco.get("id"))

    # Estados de entrega (sent/delivered/read/failed): si Meta no pudo entregar, que conste el motivo.
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []) or []:
                _ULTIMOS_ESTADOS.append({"hora": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                         "a": "…" + str(st.get("recipient_id", ""))[-4:], "estado": st.get("status"),
                                         "errores": [{"codigo": e.get("code"), "titulo": e.get("title"),
                                                      "detalle": str(e.get("error_data", {}).get("details", e.get("message", "")))[:200]}
                                                     for e in st.get("errors", []) or []]})
                del _ULTIMOS_ESTADOS[:-30]
                n = nucleo_global()
                if n is not None:
                    n.actualizar_estado_mensaje(st.get("id", ""), st.get("status", ""))
                if st.get("status") == "failed":
                    log.error("WhatsApp no pudo entregar a %s: %s", st.get("recipient_id"),
                              json.dumps(st.get("errors", []), ensure_ascii=False)[:500])
                else:
                    log.info("Estado del mensaje a %s: %s", st.get("recipient_id"), st.get("status"))

    for m in extraer_mensajes(payload):
        if m["id"] and store.marcar_procesado(m["id"]):
            tareas.add_task(procesar, m)
    # Meta necesita un 200 rápido; el trabajo se hace después.
    return {"ok": True}


SOLO_TEXTO_IG = ("Hola, por aquí solo podemos leer mensajes de texto. ¿Nos lo escribes, por favor? "
                 "Si prefieres, llámanos al 954 42 48 13.")


def recibir_instagram(payload: dict, store: Store, tareas: BackgroundTasks) -> dict:
    """Mensajes directos de Instagram: entran en el Chat y OlivIA contesta como en WhatsApp."""
    if instagram_cliente() is None:
        log.warning("Llegó un aviso de Instagram pero falta IG_TOKEN: se ignora")
        return {"ok": True}
    entrantes, ecos = extraer_directos(payload, os.environ.get("IG_CUENTA_ID", "").strip())
    for com in extraer_comentarios(payload, os.environ.get("IG_CUENTA_ID", "").strip()):
        tareas.add_task(procesar_comentario_instagram, com)
    for eco in ecos:
        tareas.add_task(procesar_eco_instagram, eco)
    for m in entrantes:
        if m["id"] and store.marcar_procesado(m["id"]):
            tareas.add_task(procesar_instagram, m)
    return {"ok": True}


def procesar_comentario_instagram(c: dict) -> None:
    """Palabra clave en un comentario: respuesta pública y mensaje privado (ver nucleo/instagram_marketing.py)."""
    n, ig = nucleo_global(), instagram_cliente()
    if n is None or ig is None:
        return
    try:
        with n.sesiones() as s:
            privado = atender_comentario(s, c, ig)
            s.commit()
        if privado:  # queda en el Chat, para que OlivIA tenga el contexto cuando la persona conteste
            guardar_en_bandeja(telefono=clave_ig(privado["igsid"]), sentido="saliente", autor="asistente",
                               texto=privado["texto"], nombre=privado["usuario"])
    except Exception:
        log.exception("Error procesando el comentario de Instagram %s", c.get("id"))


def procesar_eco_instagram(eco: dict, espera: float = 5.0) -> None:
    """Instagram también devuelve como «eco» lo que manda OlivIA o la app del equipo. Si el mensaje ya está en la
    bandeja (lo mandó OlivIA o se contestó desde la app), no es de recepción desde el móvil: se ignora."""
    import time
    time.sleep(espera)
    n, store = nucleo_global(), componentes()[1]
    if eco["id"] and n is not None and n.mensaje_guardado(eco["id"]):
        return
    k = clave_ig(eco["igsid"])
    store.pasar_a_humano(k)  # recepción contestó desde la app de Instagram: OlivIA se calla en ese chat
    log.info("Recepción contestó por Instagram a %s: asistente en pausa", eco["igsid"])
    store.anotar_respuesta_equipo(k, eco["texto"])
    guardar_en_bandeja(telefono=k, sentido="saliente", autor="equipo", texto=eco["texto"], id_externo=eco["id"])


def procesar_instagram(m: dict) -> None:
    _, store, wa, asistente = componentes()
    ig = instagram_cliente()
    k = clave_ig(m["igsid"])
    try:
        nombre = ig.usuario(m["igsid"]) if ig else ""
        guardar_en_bandeja(telefono=k, sentido="entrante", autor="clienta",
                           texto=m["texto"] or "[mensaje]", id_externo=m["id"], nombre=nombre)
        if ig is None or store.en_manos_humanas(k) or not envios_automaticos():
            return
        if m["tipo"] != "text" or not m["texto"].strip():
            enviado, texto = ig.enviar_texto(m["igsid"], SOLO_TEXTO_IG), SOLO_TEXTO_IG
        else:
            store.anotar_mensaje_clienta(k, m["texto"])
            respuesta = asistente.responder(k, nombre, m["texto"])
            if not respuesta:
                return
            texto = str(respuesta)
            opciones = getattr(respuesta, "opciones", None)
            if opciones:  # Instagram no tiene botones como WhatsApp: se ofrecen escritas
                texto += "\n" + "\n".join(f"- {o}" for o in opciones)
            enviado = ig.enviar_texto(m["igsid"], texto)
        guardar_en_bandeja(telefono=k, sentido="saliente", autor="asistente", texto=texto,
                           id_externo=(enviado or {}).get("message_id"))
    except Exception:
        log.exception("Error procesando el mensaje de Instagram %s", m.get("id"))


def _texto_eco(eco: dict) -> str:
    if eco.get("type") == "text":
        return eco.get("text", {}).get("body", "")
    return f"[{eco.get('type') or 'mensaje'}]"


def procesar(m: dict) -> None:
    _, store, wa, asistente = componentes()
    try:
        if m["tipo"] == "text" and reservas.es_peticion_de_codigo(m["texto"]):
            # «Quiero entrar» desde el botón de la web: código gratis dentro de la ventana de 24 h.
            # No se guarda en la bandeja: el Chat del equipo no se llena de conversaciones que solo piden el código.
            try:
                texto = ("Tu código de Selfie Beauty es *" + reservas.codigo_por_mensaje(m["telefono"])
                         + "*. Escríbelo en la web; vale 10 minutos. Si no lo has pedido tú, ignora este mensaje.")
            except HTTPException as e:
                texto = str(e.detail)
            wa.enviar_texto(m["telefono"], texto)
            return
        guardar_en_bandeja(telefono=m["telefono"], sentido="entrante", autor="clienta",
                           texto=m["texto"] or f"[{m['tipo']}]", id_externo=m["id"], nombre=m["nombre"])
        if not envios_automaticos():  # interruptor general: se guarda lo que escribe, no se contesta nada
            if m["tipo"] in ("text", "button") and baja_publicidad.es_baja(m["texto"]):
                n = nucleo_global()
                if n is not None:
                    baja_publicidad.dar_de_baja(n, m["telefono"])
            return
        if m["tipo"] not in ("text", "button", "interactive") or not m["texto"].strip():
            if not store.en_manos_humanas(m["telefono"]):
                wa.enviar_texto(m["telefono"], SOLO_TEXTO)
                guardar_en_bandeja(telefono=m["telefono"], sentido="saliente", autor="asistente", texto=SOLO_TEXTO)
            return
        if m["tipo"] in ("text", "button") and baja_publicidad.es_baja(m["texto"]):
            # «BAJA» a un mensaje comercial: se quita la publicidad en el acto (LSSI art. 21) y no pasa por la IA.
            n = nucleo_global()
            if n is not None:
                baja_publicidad.dar_de_baja(n, m["telefono"])
            enviado = wa.enviar_texto(m["telefono"], baja_publicidad.RESPUESTA_BAJA)
            wamid = ((enviado or {}).get("messages") or [{}])[0].get("id")
            guardar_en_bandeja(telefono=m["telefono"], sentido="saliente", autor="asistente",
                               texto=baja_publicidad.RESPUESTA_BAJA, id_externo=wamid)
            return
        store.anotar_mensaje_clienta(m["telefono"], m["texto"])
        respuesta = asistente.responder(m["telefono"], m["nombre"], m["texto"])
        if respuesta:
            opciones = getattr(respuesta, "opciones", None)
            if opciones:
                texto = f"{respuesta}\n[Opciones: {' | '.join(opciones)}]"
                try:
                    enviado = wa.enviar_opciones(m["telefono"], str(respuesta), opciones)
                except Exception:  # noqa: BLE001 - si Meta rechaza los botones, que le llegue el texto
                    log.exception("WhatsApp rechazó los botones; se envían como texto")
                    texto = f"{respuesta}\n" + "\n".join(f"- {o}" for o in opciones)
                    enviado = wa.enviar_texto(m["telefono"], texto)
            else:
                enviado = wa.enviar_texto(m["telefono"], str(respuesta))
                texto = str(respuesta)
            wamid = ((enviado or {}).get("messages") or [{}])[0].get("id")
            guardar_en_bandeja(telefono=m["telefono"], sentido="saliente", autor="asistente",
                               texto=texto, id_externo=wamid)
    except Exception:
        log.exception("Error procesando el mensaje %s", m.get("id"))


# Web pública (estática, generada con web/build.py). Va la última: lo que no es de la app se sirve desde aquí.
_WEB = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web", "site")
if os.path.isdir(_WEB):
    app.mount("/", StaticFiles(directory=_WEB, html=True), name="web")
