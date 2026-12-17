"""Recordatorios de cita: envío, respuestas, bajas y tope de gasto. Sin red."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import plantillas, recordatorios as rec
from app.config import Settings
from app.store import Store
from app.whatsapp import WhatsAppClient, extraer_cobros, extraer_mensajes

TZ = ZoneInfo("Europe/Madrid")
HOY = date.today()
MANANA = HOY + timedelta(days=1)
LUCIA = "34600111222"
ANA = "34655000111"


class Agenda:
    def __init__(self):
        f = MANANA.isoformat()
        self.citas = [
            {"id": 11, "fecha": f, "cliente": {"value": 7}, "hora_inicio": "17:00:00", "titulo": "Manicura",
             "estado": {"id": 2, "nombre": "Pendiente"}},
            {"id": 10, "fecha": f, "cliente": {"value": 7}, "hora_inicio": "16:00:00", "titulo": "Corte",
             "estado": {"id": 2, "nombre": "Pendiente"}, "observaciones": "Trae foto"},
            {"id": 20, "fecha": f, "cliente": {"value": 8}, "hora_inicio": "10:30:00",
             "titulo": "Láser\npiernas  completas", "estado": {"id": 2, "nombre": "Pendiente"}},
            {"id": 30, "fecha": f, "cliente": {"value": 9}, "hora_inicio": "12:00:00", "titulo": "Facial",
             "estado": {"id": 5, "nombre": "Anulada por el usuario"}},
            {"id": 40, "fecha": f, "cliente": {"value": 10}, "hora_inicio": "12:00:00", "titulo": "Uñas",
             "estado": {"id": 2, "nombre": "Pendiente"}},
        ]
        self.clientes = {7: {"id": 7, "nombre": "LUCÍA Pérez", "movil": "600111222"},
                         8: {"id": 8, "nombre": "ana", "movil": "+34 655 000 111"},
                         9: {"id": 9, "nombre": "Eva", "movil": "600999888"},
                         10: {"id": 10, "nombre": "Rosa", "movil": "954424813"}}  # fijo: sin WhatsApp
        self.parches: list[tuple[int, dict]] = []

    def citas_entre(self, desde, hasta):
        return [c for c in self.citas if desde <= c["fecha"] <= hasta]

    def cliente(self, cid):
        return self.clientes[cid]

    def actualizar_cita(self, cid, cambios):
        self.parches.append((cid, cambios))
        for c in self.citas:
            if c["id"] == cid and "estado" in cambios:
                c["estado"] = {"id": cambios["estado"], "nombre": "Anulada por el usuario"
                               if cambios["estado"] == 5 else "Confirmada"}
        return {"id": cid}


class WA:
    def __init__(self, falla_a: set[str] = frozenset()):
        self.plantillas: list[dict] = []
        self.textos: list[tuple[str, str]] = []
        self.botones: list[tuple[str, str, list]] = []
        self.falla_a = falla_a

    def enviar_plantilla(self, tel, nombre, parametros, idioma="es", botones=None):
        if tel in self.falla_a:
            raise httpx.HTTPError("rechazado")
        self.plantillas.append({"tel": tel, "nombre": nombre, "parametros": parametros, "idioma": idioma,
                                "botones": botones})
        return {"messages": [{"id": f"wamid.{len(self.plantillas)}"}]}

    def enviar_texto(self, tel, texto):
        self.textos.append((tel, texto))
        return {}

    def enviar_botones(self, tel, texto, botones):
        self.botones.append((tel, texto, botones))
        return {}


def ctx_con(**ajustes) -> rec.Contexto:
    base = dict(koibox_api_key="k", db_path=":memory:", recordatorios_activos=True)
    base.update(ajustes)
    avisos = []
    c = rec.Contexto(Settings(**base), Agenda(), Store(":memory:"), WA(),
                     avisar_equipo=lambda tel, motivo: avisos.append((tel, motivo)))
    c.avisos = avisos
    return c


# --- Apagado por defecto --------------------------------------------------------
def test_apagado_por_defecto(monkeypatch):
    for k in ("RECORDATORIOS_ACTIVOS", "RECORDATORIO_ANULAR", "ESTADO_CONFIRMADA_ID", "RECORDATORIOS_SOLO_A"):
        monkeypatch.delenv(k, raising=False)
    for k, v in {"KOIBOX_API_KEY": "k", "WA_TOKEN": "t", "WA_PHONE_NUMBER_ID": "1",
                 "WA_VERIFY_TOKEN": "v", "WA_APP_SECRET": "s"}.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert not s.recordatorios_activos and not s.recordatorio_anular and s.estado_confirmada_id is None
    c = ctx_con(recordatorios_activos=False)
    a_las_12 = datetime.combine(HOY, datetime.min.time(), TZ).replace(hour=12)
    assert rec.comprobar_y_enviar(c, a_las_12) is None
    assert c.wa.plantillas == []


def test_main_sin_activar_no_programa(monkeypatch):
    from app import main

    monkeypatch.delenv("RECORDATORIOS_ACTIVOS", raising=False)
    llamado = []
    monkeypatch.setattr(rec, "arrancar_programador", lambda *a, **k: llamado.append(1))
    main.programar_recordatorios()
    assert llamado == []
    monkeypatch.setenv("RECORDATORIOS_ACTIVOS", "si")
    main.programar_recordatorios()
    assert llamado == [1]


def test_cli_sin_activar_no_envia(monkeypatch):
    c = ctx_con(recordatorios_activos=False)
    monkeypatch.setattr(rec, "contexto_desde_entorno", lambda: c)
    rec.main([])
    assert c.wa.plantillas == []


# --- Plantilla ----------------------------------------------------------------
def test_plantilla_cumple_reglas_de_meta():
    d = plantillas.definicion()
    cuerpo = d["components"][0]["text"]
    variables = re.findall(r"\{\{(\d+)\}\}", cuerpo)
    assert d["category"] == "UTILITY" and variables == ["1", "2", "3", "4"]
    assert len(d["components"][0]["example"]["body_text"][0]) == 4
    assert not cuerpo.startswith("{{") and not cuerpo.rstrip("?.!").endswith("}}")
    assert len(cuerpo) <= 1024 and len(d["components"][1]["text"]) <= 60
    assert all(len(b["text"]) <= 25 for b in d["components"][2]["buttons"])
    assert "http" not in cuerpo  # sin enlaces: así cuenta como Utilidad
    assert cuerpo.startswith("Muy buenas, {{1}} 👋")
    assert plantillas.texto_final(["Ana", "martes 13 de enero", "17:30", "Corte"]).count("{{") == 0


def test_crear_plantilla_pide_confirmacion(monkeypatch):
    monkeypatch.setattr(plantillas.httpx, "post", lambda *a, **k: pytest.fail("no debe llamar a Meta"))
    with pytest.raises(SystemExit):
        plantillas.main(["crear"])


# --- Envío --------------------------------------------------------------------
def test_tanda_un_mensaje_por_clienta_con_botones():
    c = ctx_con()
    r = rec.enviar_tanda(c, HOY)
    assert r["enviados"] == 2 and r["clientas"] == 2 and r["errores"] == 0
    por_tel = {p["tel"]: p for p in c.wa.plantillas}
    lucia = por_tel[LUCIA]
    assert lucia["nombre"] == "recordatorio_cita" and lucia["idioma"] == "es_ES"
    assert lucia["parametros"] == ["Lucía", rec.texto_dia(MANANA), "16:00", "Corte, Manicura"]
    rid = c.store.recordatorio(1)["id"]
    assert lucia["botones"] == [f"REC:{rid}:SI", f"REC:{rid}:NO"]
    assert por_tel[ANA]["parametros"][3] == "Láser piernas completas"  # sin saltos de línea
    # El asistente sabe qué recordatorio recibió
    assert "Te recordamos tu cita" in json.dumps(c.store.historial(LUCIA), ensure_ascii=False)
    # Repetir la tanda no duplica
    assert rec.enviar_tanda(c, HOY)["enviados"] == 0 and len(c.wa.plantillas) == 2


def test_fallo_de_envio_se_reintenta_luego():
    c = ctx_con()
    c.wa.falla_a = {LUCIA}
    r = rec.enviar_tanda(c, HOY)
    assert r["enviados"] == 1 and r["errores"] == 1
    c.wa.falla_a = set()
    assert rec.enviar_tanda(c, HOY)["enviados"] == 1


def test_modo_prueba_solo_a_numeros_indicados():
    c = ctx_con(recordatorios_solo_a=(ANA,))
    r = rec.enviar_tanda(c, HOY)
    assert [p["tel"] for p in c.wa.plantillas] == [ANA] and r["omitidos"] == {"modo_prueba": 1}


def test_simular_no_envia():
    c = ctx_con()
    r = rec.enviar_tanda(c, HOY, simular=True)
    assert r["enviados"] == 2 and c.wa.plantillas == [] and c.store.recordatorio(1) is None


def test_baja():
    assert rec.es_baja("BAJA") and rec.es_baja(" baja. ") and rec.es_baja("Stop")
    assert not rec.es_baja("me doy de baja del gimnasio y quiero cita")
    c = ctx_con()
    rec.atender_baja(c, LUCIA)
    assert c.wa.textos == [(LUCIA, rec.TXT_BAJA)]
    r = rec.enviar_tanda(c, HOY)
    assert [p["tel"] for p in c.wa.plantillas] == [ANA] and r["omitidos"] == {"baja": 1}


# --- Coste ----------------------------------------------------------------------
def test_tope_de_gasto_para_la_tanda():
    c = ctx_con(tope_whatsapp_eur_mes=0.02)  # da para un solo recordatorio
    r = rec.enviar_tanda(c, HOY)
    assert r["enviados"] == 1 and r["parado_por_tope"]


def test_gasto_mes_cuenta_lo_que_cobra_meta():
    s = Store(":memory:")
    precios = {"utility": 0.02, "service": 0.01, "marketing": 0.06}
    rid = s.registrar_recordatorio(LUCIA, "2027-01-13", [1], "2027-01")
    s.confirmar_envio_recordatorio(rid, "wamid.R", [1])
    assert s.gasto_mes("2027-01", precios)["euros"] == 0.02  # aún sin aviso de Meta: se cuenta igual
    s.anotar_facturable("wamid.R", "utility", "2027-01")
    s.anotar_facturable("wamid.R", "utility", "2027-01")  # Meta repite avisos: no cuenta doble
    s.anotar_facturable("wamid.S", "service", "2027-01")
    g = s.gasto_mes("2027-01", precios)
    assert g["euros"] == 0.03 and g["recordatorios_sin_confirmar_cobro"] == 0
    assert s.gasto_mes("2027-02", precios)["euros"] == 0


def test_extraer_cobros():
    payload = {"entry": [{"changes": [{"value": {"statuses": [
        {"id": "wamid.1", "status": "sent", "pricing": {"billable": True, "category": "utility"}},
        {"id": "wamid.2", "status": "sent", "pricing": {"billable": False, "category": "service",
                                                        "subtype": "free_tier"}},
        {"id": "wamid.3", "status": "read"},
    ]}}]}]}
    assert extraer_cobros(payload) == [{"wamid": "wamid.1", "categoria": "utility"}]


# --- Programación --------------------------------------------------------------
def test_una_tanda_al_dia_en_su_horario():
    c = ctx_con()
    base = datetime.combine(HOY, datetime.min.time(), TZ)
    assert rec.comprobar_y_enviar(c, base.replace(hour=9)) is None
    assert rec.comprobar_y_enviar(c, base.replace(hour=11, minute=1))["enviados"] == 2
    assert rec.comprobar_y_enviar(c, base.replace(hour=11, minute=2)) is None
    c2 = ctx_con()
    assert rec.comprobar_y_enviar(c2, base.replace(hour=21)) is None  # pasada la hora límite


# --- Respuestas ------------------------------------------------------------------
def _enviado(**ajustes):
    c = ctx_con(**ajustes)
    rec.enviar_tanda(c, HOY)
    rid = next(p for p in c.wa.plantillas if p["tel"] == LUCIA)["botones"][0].split(":")[1]
    return c, rid


def test_confirmo():
    c, rid = _enviado()
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:SI", "Confirmo")
    assert c.wa.textos == [(LUCIA, rec.TXT_CONFIRMADA)]
    assert c.store.recordatorio(int(rid))["respuesta"] == "confirmada"
    assert c.koibox.parches == []  # sin ESTADO_CONFIRMADA_ID no toca Koibox


def test_confirmo_cambia_estado_si_se_configura():
    c, rid = _enviado(estado_confirmada_id=6)
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:SI")
    assert sorted(c.koibox.parches) == [(10, {"estado": 6}), (11, {"estado": 6})]


def test_no_puedo_ir_pregunta_con_botones():
    c, rid = _enviado()
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:NO", "No puedo ir")
    tel, texto, botones = c.wa.botones[0]
    assert tel == LUCIA and texto == rec.TXT_PREGUNTA_NO
    assert botones == [(f"REC:{rid}:CAMBIAR", "Otro día"), (f"REC:{rid}:ANULAR", "Anular cita")]


def test_anular_sin_activar_pasa_a_recepcion():
    c, rid = _enviado(estado_anulada_id=5)  # falta RECORDATORIO_ANULAR=si
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:ANULAR")
    assert c.koibox.parches == [] and c.wa.textos == [(LUCIA, rec.TXT_RECEPCION_ANULAR)]
    assert c.store.pausa(LUCIA) == "asistente" and c.avisos and c.avisos[0][0] == LUCIA


def test_anular_desde_recordatorio():
    c, rid = _enviado(recordatorio_anular=True, estado_anulada_id=5)
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:ANULAR")
    assert sorted(p[0] for p in c.koibox.parches) == [10, 11]
    assert all(p[1]["estado"] == 5 for p in c.koibox.parches)
    assert "Trae foto\nAnulada por la clienta" in dict(c.koibox.parches)[10]["observaciones"]
    assert c.wa.textos[-1] == (LUCIA, rec.TXT_ANULADA.format(dia=rec.texto_dia(MANANA)))
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:SI")  # pulsa otro botón después
    assert c.wa.textos[-1] == (LUCIA, rec.TXT_YA_ANULADA) and len(c.koibox.parches) == 2


def test_boton_de_otro_numero_se_ignora():
    c, rid = _enviado(recordatorio_anular=True, estado_anulada_id=5)
    rec.atender_boton(c, ANA, "Ana", f"REC:{rid}:ANULAR")
    rec.atender_boton(c, LUCIA, "Lucía", "REC:basura")
    assert c.koibox.parches == [] and c.wa.textos == []


def test_otro_dia():
    c, rid = _enviado()
    rec.atender_boton(c, LUCIA, "Lucía", f"REC:{rid}:CAMBIAR")
    assert c.wa.textos == [(LUCIA, rec.TXT_RECEPCION_CAMBIO)] and c.store.pausa(LUCIA) == "asistente"

    class Asis:
        def __init__(self):
            self.recibido = None

        def responder(self, tel, nombre, texto):
            self.recibido = texto
            return "¿Qué día te viene bien?"

    c2, rid2 = _enviado(cambios_citas=True)
    c2.asistente = Asis()
    rec.atender_boton(c2, LUCIA, "Lucía", f"REC:{rid2}:CAMBIAR")
    assert "cambiarla" in c2.asistente.recibido and c2.wa.textos == [(LUCIA, "¿Qué día te viene bien?")]


# --- WhatsApp -------------------------------------------------------------------
def test_whatsapp_plantilla_con_botones_y_botones_interactivos():
    enviados = []

    def handler(req):
        enviados.append(json.loads(req.content))
        return httpx.Response(200, json={"messages": [{"id": "wamid.X"}]})

    wa = WhatsAppClient("t", "1", http=httpx.Client(transport=httpx.MockTransport(handler)))
    wa.enviar_plantilla(LUCIA, "recordatorio_cita", ["a", "b", "c", "d"], idioma="es_ES",
                        botones=["REC:1:SI", "REC:1:NO"])
    comp = enviados[0]["template"]["components"]
    assert enviados[0]["template"]["language"] == {"code": "es_ES"}
    assert comp[1] == {"type": "button", "sub_type": "quick_reply", "index": "0",
                       "parameters": [{"type": "payload", "payload": "REC:1:SI"}]}
    assert comp[2]["index"] == "1"
    wa.enviar_botones(LUCIA, "¿Sí?", [("a", "Un título muy largo de más"), ("b", "No")])
    botones = enviados[1]["interactive"]["action"]["buttons"]
    assert botones[0]["reply"] == {"id": "a", "title": "Un título muy largo "}


def test_extraer_payload_de_botones():
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"id": "w1", "from": LUCIA, "type": "button", "button": {"text": "Confirmo", "payload": "REC:3:SI"}},
        {"id": "w2", "from": LUCIA, "type": "interactive",
         "interactive": {"type": "button_reply", "button_reply": {"id": "REC:3:ANULAR", "title": "Anular cita"}}},
    ]}}]}]}
    m = extraer_mensajes(payload)
    assert [x["payload"] for x in m] == ["REC:3:SI", "REC:3:ANULAR"]
    assert [x["texto"] for x in m] == ["Confirmo", "Anular cita"]


# --- Servidor ---------------------------------------------------------------------
@pytest.fixture
def servidor(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import main

    for k, v in {"KOIBOX_API_KEY": "k", "WA_TOKEN": "t", "WA_PHONE_NUMBER_ID": "1",
                 "WA_VERIFY_TOKEN": "v", "WA_APP_SECRET": "secreto",
                 "DB_PATH": str(tmp_path / "db.sqlite3")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("RECORDATORIOS_ACTIVOS", raising=False)
    monkeypatch.delenv("WA_WABA_ID", raising=False)
    main.componentes.cache_clear()
    c = ctx_con()
    c.store = main.componentes()[1]
    monkeypatch.setattr(main, "contexto_recordatorios", lambda: c)

    def enviar(cuerpo: dict):
        crudo = json.dumps(cuerpo).encode()
        firma = "sha256=" + hmac.new(b"secreto", crudo, hashlib.sha256).hexdigest()
        return TestClient(main.app).post("/webhook", content=crudo, headers={"X-Hub-Signature-256": firma})

    yield main, c, enviar, TestClient(main.app)
    main.componentes.cache_clear()


def test_webhook_boton_y_cobros(servidor):
    main, c, enviar, _ = servidor
    rec.enviar_tanda(c, HOY)
    rid = c.wa.plantillas[0]["botones"][0].split(":")[1]
    tel = c.wa.plantillas[0]["tel"]
    r = enviar({"entry": [{"changes": [{"value": {
        "messages": [{"id": "wb1", "from": tel, "type": "button",
                      "button": {"text": "Confirmo", "payload": f"REC:{rid}:SI"}}],
        "statuses": [{"id": "wamid.1", "status": "delivered", "recipient_id": tel,
                      "pricing": {"billable": True, "category": "utility"}}]}}]}]})
    assert r.status_code == 200
    assert c.wa.textos == [(tel, rec.TXT_CONFIRMADA)]
    mes = rec.mes_de(datetime.now(TZ))
    assert c.store.gasto_mes(mes, {"utility": 1.0})["mensajes_cobrados"] == {"utility": 1}


def test_webhook_baja(servidor):
    main, c, enviar, _ = servidor
    enviar({"entry": [{"changes": [{"value": {"messages": [
        {"id": "wb2", "from": LUCIA, "type": "text", "text": {"body": "BAJA"}}]}}]}]})
    assert c.store.de_baja(LUCIA) and c.wa.textos == [(LUCIA, rec.TXT_BAJA)]


def test_diagnostico_recordatorios_sin_datos_de_clientas(servidor):
    main, c, _, cliente = servidor
    r = cliente.get("/diagnostico/recordatorios").json()
    assert r["activos"] is True and r["proxima_tanda"]["se_mandarian"] == 2
    assert r["gasto_whatsapp_mes"]["tope_euros"] == 35.0
    texto = json.dumps(r, ensure_ascii=False)
    assert "Lucía" not in texto and "600111222" not in texto and "Corte" not in texto
