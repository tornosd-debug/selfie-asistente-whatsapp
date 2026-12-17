"""Recordatorios de cita por WhatsApp, con respuesta "Confirmo" / "No puedo ir".

Cómo funciona (todo apagado mientras RECORDATORIOS_ACTIVOS no valga "si"):

1. Cada día, a partir de RECORDATORIO_HORA (11:00), el servidor manda la plantilla
   aprobada por Meta (app/plantillas.py) a cada clienta con cita al día siguiente:
   un solo mensaje por clienta aunque tenga varias citas ese día.
   También se puede lanzar a mano:  python -m app.recordatorios  [--simular]
2. Si la clienta pulsa "Confirmo", se anota (y, si se configura, se cambia el estado en Koibox).
3. Si pulsa "No puedo ir", se le pregunta si quiere otro día o anularla:
   - "Anular cita": la anula en Koibox si RECORDATORIO_ANULAR=si; si no, pasa a recepción.
   - "Otro día": la lleva el asistente si CAMBIOS_CITAS=si; si no, pasa a recepción.
4. Si contesta escribiendo, el asistente normal le responde sabiendo qué recordatorio recibió.
5. Si contesta "BAJA", no se le vuelven a mandar recordatorios.

Coste: se lleva la cuenta de lo que Meta cobra en el mes (avisos de estado con
pricing.billable) y no se envía ningún recordatorio que haga pasar el gasto de
WhatsApp del mes de TOPE_WHATSAPP_EUR_MES.
"""

from __future__ import annotations

import argparse
import logging
import re
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from . import plantillas
from .assistant import ESTADOS_CERRADOS, _inicio_cita, _normalizar, _texto
from .config import Settings
from .store import Store
from .whatsapp import wamid_de

log = logging.getLogger("selfie.recordatorios")

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
PREFIJO = "REC:"

# Textos de respuesta, en el estilo del salón (cortos, de tú, máximo dos frases)
TXT_CONFIRMADA = "Perfecto, ¡te esperamos! 😊"
TXT_PREGUNTA_NO = "Vaya. ¿Te buscamos otro día o la anulamos?"
TXT_ANULADA = "Hecho, tu cita del {dia} queda anulada. Cuando quieras te buscamos otro hueco."
TXT_YA_ANULADA = "Esa cita ya está anulada. Si quieres, te buscamos otro día."
TXT_RECEPCION_ANULAR = "Vale, gracias por avisar. Una compañera te la anula en un momento."
TXT_RECEPCION_CAMBIO = "Vale, una compañera te escribe en un momento para buscarte otro día."
TXT_BAJA = "Hecho, no te mandaremos más recordatorios."
BOTON_OTRO_DIA = "Otro día"
BOTON_ANULAR = "Anular cita"


@dataclass
class Contexto:
    settings: Settings
    koibox: object          # KoiboxClient (o algo con citas_entre, cliente y actualizar_cita)
    store: Store
    wa: object              # WhatsAppClient
    avisar_equipo: Callable[[str, str], None] | None = None
    asistente: object | None = None   # Asistente, para "Otro día" con CAMBIOS_CITAS=si


# --- Utilidades ----------------------------------------------------------
def _id(valor) -> int | None:
    if isinstance(valor, dict):
        valor = valor.get("value") or valor.get("id")
    try:
        return int(valor) if valor else None
    except (TypeError, ValueError):
        return None


def _activa(cita: dict) -> bool:
    estado = _normalizar(_texto(cita.get("estado"), "nombre"))
    return not any(p in estado for p in ESTADOS_CERRADOS)


def texto_dia(fecha: date) -> str:
    """'martes 13 de enero'"""
    return f"{DIAS[fecha.weekday()]} {fecha.day} de {MESES[fecha.month - 1]}"


def mes_de(momento: datetime | date) -> str:
    return f"{momento.year:04d}-{momento.month:02d}"


def _param(texto: str, maximo: int = 60) -> str:
    """Meta no admite saltos de línea, tabuladores ni muchos espacios seguidos en las variables."""
    limpio = re.sub(r"\s+", " ", str(texto)).strip()
    return limpio if len(limpio) <= maximo else limpio[: maximo - 1].rstrip() + "…"


def _nombre_de_pila(cliente: dict) -> str:
    partes = str(cliente.get("nombre") or "").split()
    return partes[0].capitalize() if partes else ""


def _movil(cliente: dict) -> str:
    movil = "".join(ch for ch in str(cliente.get("movil") or "") if ch.isdigit())
    if len(movil) == 9 and movil[0] in "67":
        movil = "34" + movil
    # Solo móviles (los fijos no tienen WhatsApp normalmente)
    return movil if len(movil) >= 11 else ""


# --- Preparar la tanda ---------------------------------------------------
def preparar(koibox, dia: str) -> list[dict]:
    """Agrupa las citas vigentes del día por clienta: un solo recordatorio por persona."""
    por_clienta: dict[int, list[dict]] = defaultdict(list)
    for c in koibox.citas_entre(dia, dia):
        cid = _id(c.get("cliente"))
        if cid and _activa(c):
            por_clienta[cid].append(c)
    envios = []
    for cid, citas in por_clienta.items():
        citas.sort(key=lambda c: str(c.get("hora_inicio", "")))
        cliente = koibox.cliente(cid)
        movil = _movil(cliente)
        nombre = _nombre_de_pila(cliente)
        if not movil or not nombre or not cliente.get("is_active", True):
            continue
        titulos = list(dict.fromkeys(str(c.get("titulo") or "").strip() for c in citas if c.get("titulo")))
        envios.append({
            "cita_ids": [i for i in (_id(c.get("id")) for c in citas) if i],
            "fecha": dia,
            "telefono": movil,
            "nombre": _param(nombre, 30),
            "hora": str(citas[0].get("hora_inicio", ""))[:5],
            "servicios": _param(", ".join(titulos) or "tu servicio", 80),
        })
    return envios


def enviar_tanda(ctx: Contexto, hoy: date | None = None, simular: bool = False) -> dict:
    """Manda los recordatorios de las citas de dentro de RECORDATORIO_DIAS_ANTES días."""
    s = ctx.settings
    tz = ZoneInfo(s.timezone)
    ahora = datetime.now(tz)
    hoy = hoy or ahora.date()
    fecha = hoy + timedelta(days=s.recordatorio_dias_antes)
    mes = mes_de(ahora)
    precio = s.precios_eur.get("utility", 0.0)
    resumen = {"fecha_citas": fecha.isoformat(), "clientas": 0, "enviados": 0, "errores": 0,
               "omitidos": defaultdict(int), "parado_por_tope": False, "simulado": simular}
    envios = preparar(ctx.koibox, fecha.isoformat())
    resumen["clientas"] = len(envios)
    for e in envios:
        tel = e["telefono"]
        if any(ctx.store.recordatorio_enviado(c) for c in e["cita_ids"]):
            resumen["omitidos"]["ya_enviado"] += 1
            continue
        if s.recordatorios_solo_a and tel not in s.recordatorios_solo_a:
            resumen["omitidos"]["modo_prueba"] += 1
            continue
        if ctx.store.de_baja(tel):
            resumen["omitidos"]["baja"] += 1
            continue
        gasto = ctx.store.gasto_mes(mes, s.precios_eur)["euros"] + (resumen["enviados"] * precio if simular else 0)
        if gasto + precio > s.tope_whatsapp_eur_mes:
            resumen["parado_por_tope"] = True
            log.error("Recordatorios parados: el gasto de WhatsApp del mes (%.2f €) llegaría al tope de %.2f €",
                      gasto, s.tope_whatsapp_eur_mes)
            break
        parametros = [e["nombre"], texto_dia(fecha), e["hora"], e["servicios"]]
        if simular:
            resumen["enviados"] += 1
            continue
        rec_id = ctx.store.registrar_recordatorio(tel, e["fecha"], e["cita_ids"], mes,
                                                  plantillas.texto_final(parametros))
        try:
            r = ctx.wa.enviar_plantilla(tel, s.recordatorio_plantilla, parametros, idioma=s.recordatorio_idioma,
                                        botones=[f"{PREFIJO}{rec_id}:SI", f"{PREFIJO}{rec_id}:NO"])
        except Exception:
            ctx.store.borrar_recordatorio(rec_id)
            resumen["errores"] += 1
            log.exception("No se pudo enviar el recordatorio %s", rec_id)
            continue
        ctx.store.confirmar_envio_recordatorio(rec_id, wamid_de(r) or f"sin-id-{rec_id}", e["cita_ids"])
        ctx.store.anotar_intercambio(
            tel, "[Aviso interno: el salón le ha enviado a la clienta este recordatorio automático de su "
                 "cita, con los botones Confirmo / No puedo ir. Aún no ha contestado.]",
            plantillas.texto_final(parametros))
        resumen["enviados"] += 1
    resumen["omitidos"] = dict(resumen["omitidos"])
    log.info("Tanda de recordatorios: %s", resumen)
    return resumen


# --- Programación diaria dentro del servidor -----------------------------
def _hora(texto: str) -> time:
    h, m = (int(x) for x in texto.split(":")[:2])
    return time(h, m)


def toca_tanda(ahora: datetime, s: Settings) -> bool:
    return _hora(s.recordatorio_hora) <= ahora.time().replace(tzinfo=None) < _hora(s.recordatorio_hora_limite)


def comprobar_y_enviar(ctx: Contexto, ahora: datetime | None = None) -> dict | None:
    """Lanza la tanda del día si toca y no se ha lanzado ya (sobrevive a reinicios)."""
    s = ctx.settings
    if not s.recordatorios_activos:
        return None
    ahora = ahora or datetime.now(ZoneInfo(s.timezone))
    if not toca_tanda(ahora, s) or not ctx.store.empezar_tanda(ahora.date().isoformat()):
        return None
    return enviar_tanda(ctx, ahora.date())


def arrancar_programador(fabrica: Callable[[], Contexto], cada_segundos: int = 60) -> threading.Event:
    """Hilo que mira cada minuto si toca mandar la tanda. Devuelve un Event para pararlo."""
    parar = threading.Event()

    def bucle() -> None:
        while not parar.wait(cada_segundos):
            try:
                comprobar_y_enviar(fabrica())
            except Exception:
                log.exception("Fallo en la tanda de recordatorios")

    threading.Thread(target=bucle, name="recordatorios", daemon=True).start()
    log.info("Recordatorios activos: se comprueba cada %d s si toca la tanda del día", cada_segundos)
    return parar


# --- Respuestas de la clienta ---------------------------------------------
def es_respuesta(payload: str | None) -> bool:
    return bool(payload) and payload.startswith(PREFIJO)


def es_baja(texto: str) -> bool:
    limpio = re.sub(r"[^a-z ]", "", _normalizar(texto)).strip()
    return limpio in ("baja", "stop", "darme de baja", "dar de baja", "de baja")


def atender_baja(ctx: Contexto, telefono: str) -> None:
    ctx.store.dar_de_baja(telefono)
    log.info("%s no quiere más recordatorios", telefono)
    ctx.wa.enviar_texto(telefono, TXT_BAJA)


def atender_boton(ctx: Contexto, telefono: str, nombre_perfil: str, payload: str, texto_boton: str = "") -> None:
    try:
        _, rec_id, accion = payload.split(":", 2)
        rec = ctx.store.recordatorio(int(rec_id))
    except ValueError:
        rec = None
    if not rec or rec["telefono"] != telefono:
        log.warning("Botón de recordatorio desconocido o de otro número: %s", payload)
        return
    dia = texto_dia(date.fromisoformat(rec["fecha_cita"]))

    def contestar(texto: str) -> None:
        ctx.wa.enviar_texto(telefono, texto)
        ctx.store.anotar_intercambio(telefono, texto_boton or accion, texto)

    if rec["respuesta"] == "anulada":
        contestar(TXT_YA_ANULADA)
    elif accion == "SI":
        _confirmar(ctx, rec)
        contestar(TXT_CONFIRMADA)
    elif accion == "NO":
        ctx.store.anotar_respuesta_recordatorio(rec["id"], "no_puede")
        ctx.wa.enviar_botones(telefono, TXT_PREGUNTA_NO, [
            (f"{PREFIJO}{rec['id']}:CAMBIAR", BOTON_OTRO_DIA), (f"{PREFIJO}{rec['id']}:ANULAR", BOTON_ANULAR)])
        ctx.store.anotar_intercambio(telefono, texto_boton or "No puedo ir", TXT_PREGUNTA_NO)
    elif accion == "ANULAR":
        _anular(ctx, rec, dia, contestar)
    elif accion == "CAMBIAR":
        _cambiar(ctx, rec, dia, nombre_perfil, contestar)
    else:
        log.warning("Acción de recordatorio desconocida: %s", payload)


def _confirmar(ctx: Contexto, rec: dict) -> None:
    ctx.store.anotar_respuesta_recordatorio(rec["id"], "confirmada")
    estado = ctx.settings.estado_confirmada_id
    if not estado:
        return
    for cid in rec["cita_ids"]:
        try:
            ctx.koibox.actualizar_cita(cid, {"estado": estado})
        except Exception:
            log.exception("No se pudo marcar como confirmada la cita %s", cid)


def _a_recepcion(ctx: Contexto, rec: dict, motivo: str, texto: str, contestar, respuesta: str) -> None:
    ctx.store.anotar_respuesta_recordatorio(rec["id"], respuesta)
    ctx.store.pasar_a_humano(rec["telefono"], por="asistente")
    if ctx.avisar_equipo:
        try:
            ctx.avisar_equipo(rec["telefono"], motivo)
        except Exception:
            log.exception("No se pudo avisar al equipo")
    contestar(texto)


def _anular(ctx: Contexto, rec: dict, dia: str, contestar) -> None:
    s = ctx.settings
    motivo = f"quiere anular su cita del {dia} (contestó al recordatorio)"
    if not (s.recordatorio_anular and s.estado_anulada_id):
        _a_recepcion(ctx, rec, motivo, TXT_RECEPCION_ANULAR, contestar, "recepcion_anular")
        return
    tz = ZoneInfo(s.timezone)
    citas = [c for c in ctx.koibox.citas_entre(rec["fecha_cita"], rec["fecha_cita"])
             if _id(c.get("id")) in rec["cita_ids"]]
    vigentes = [c for c in citas if _activa(c)]
    if not vigentes:
        ctx.store.anotar_respuesta_recordatorio(rec["id"], "anulada")
        contestar(TXT_YA_ANULADA)
        return
    ahora = datetime.now(tz)
    if any((_inicio_cita(c, tz) or ahora) <= ahora for c in vigentes):
        _a_recepcion(ctx, rec, motivo, TXT_RECEPCION_ANULAR, contestar, "recepcion_anular")
        return
    try:
        for c in vigentes:
            notas = (c.get("observaciones") or "").strip()
            ctx.koibox.actualizar_cita(int(_id(c.get("id"))), {
                "estado": s.estado_anulada_id,
                "observaciones": (notas + "\n" if notas else "") + "Anulada por la clienta desde el recordatorio de WhatsApp",
            })
    except Exception:
        log.exception("No se pudo anular desde el recordatorio %s", rec["id"])
        _a_recepcion(ctx, rec, motivo + "; no se pudo anular sola", TXT_RECEPCION_ANULAR, contestar,
                     "recepcion_anular")
        return
    ctx.store.anotar_respuesta_recordatorio(rec["id"], "anulada")
    log.info("Recordatorio %s: citas %s anuladas por la clienta", rec["id"], rec["cita_ids"])
    contestar(TXT_ANULADA.format(dia=dia))


def _cambiar(ctx: Contexto, rec: dict, dia: str, nombre_perfil: str, contestar) -> None:
    if ctx.settings.cambios_citas and ctx.asistente is not None:
        ctx.store.anotar_respuesta_recordatorio(rec["id"], "cambio")
        respuesta = ctx.asistente.responder(rec["telefono"], nombre_perfil,
                                            f"No puedo ir a mi cita del {dia}. Quiero cambiarla a otro día.")
        if respuesta:
            ctx.wa.enviar_texto(rec["telefono"], respuesta)
        return
    _a_recepcion(ctx, rec, f"quiere cambiar su cita del {dia} a otro día (contestó al recordatorio)",
                 TXT_RECEPCION_CAMBIO, contestar, "recepcion_cambio")


# --- Uso a mano -------------------------------------------------------------
def contexto_desde_entorno() -> Contexto:
    from .koibox import KoiboxClient
    from .whatsapp import WhatsAppClient

    s = Settings.from_env()
    return Contexto(s, KoiboxClient(s.koibox_api_key, s.koibox_base_url), Store(s.db_path),
                    WhatsAppClient(s.wa_token, s.wa_phone_number_id, s.graph_api_version))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO)
    p = argparse.ArgumentParser(description="Recordatorios de cita por WhatsApp")
    p.add_argument("--simular", action="store_true", help="cuenta lo que se mandaría, sin mandar nada")
    args = p.parse_args(argv)
    ctx = contexto_desde_entorno()
    if not args.simular and not ctx.settings.recordatorios_activos:
        log.info("Recordatorios desactivados (RECORDATORIOS_ACTIVOS != si). Usa --simular para ver la tanda.")
        return
    print(enviar_tanda(ctx, simular=args.simular))


if __name__ == "__main__":
    main()
