"""Pruebas sin red: Koibox y Claude simulados."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest
from anthropic.types import TextBlock, ToolUseBlock

from app.assistant import Asistente, _fecha_larga, mensaje_cita
from app.config import Settings
from app.koibox import KoiboxClient, _variantes_movil
from app.store import Store, recortar
from app.whatsapp import extraer_mensajes, firma_valida

MANANA = date.today() + timedelta(days=1)
if MANANA.weekday() == 6:
    MANANA += timedelta(days=1)
FECHA = MANANA.isoformat()


class FakeKoibox:
    """Simula la API de Koibox con httpx.MockTransport."""

    def __init__(self):
        self.citas_creadas: list[dict] = []
        self.clientes: list[dict] = [{"id": 7, "nombre": "Lucía", "movil": "600111222"}]
        self.peticiones: list[httpx.Request] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.peticiones.append(req)
        assert req.headers["X-Koibox-Key"] == "k"
        p = req.url.path
        if p == "/api/servicios/":
            return httpx.Response(200, json={"count": 3, "next": None, "results": [
                {"id": 1, "nombre": "Láser piernas completas", "precio": "60.00", "duracion": "00:45:00",
                 "categoria": {"nombre": "Laser Mujer"}},
                {"id": 2, "nombre": "Corte y peinado", "precio": "25.00", "duracion": "00:40:00",
                 "categoria": {"nombre": "Peluquería"}},
                {"id": 3, "nombre": "Incidencia", "precio": "0.00", "duracion": "00:15:00", "categoria": None},
            ]})
        if p == "/api/servicios-combinados/":
            return httpx.Response(200, json={"count": 1, "next": None, "results": [
                {"id": 40, "descripcion": "Corte y peinado", "is_active": True, "is_online": True,
                 "duracion_total": "00:50:00",
                 "items": [{"servicio": 2, "sort": 1, "duracion": None, "tipo": "s"},
                           {"servicio": None, "sort": 2, "duracion": "00:10:00", "tipo": "e"}]},
            ]})
        if p == "/api/agenda/horas-disponibles/":
            return httpx.Response(200, json=[{"user": 5, "hora": "10:00"}, {"user": 5, "hora": "11:30"}])
        if p == "/api/clientes/" and req.method == "GET":
            movil = req.url.params.get("movil")
            res = [c for c in self.clientes if c["movil"] == movil]
            return httpx.Response(200, json={"count": len(res), "next": None, "results": res})
        if p.startswith("/api/clientes/") and req.method == "PATCH":
            cuerpo = json.loads(req.content)
            self.parches = getattr(self, "parches", []) + [(p, cuerpo)]
            return httpx.Response(200, json={"id": 7, **cuerpo})
        if p == "/api/clientes/" and req.method == "POST":
            nuevo = {"id": 99, **json.loads(req.content)}
            self.clientes.append(nuevo)
            return httpx.Response(201, json=nuevo)
        if p == "/api/agenda/" and req.method == "POST":
            cuerpo = json.loads(req.content)
            self.citas_creadas.append(cuerpo)
            return httpx.Response(201, json={"id": 555, **cuerpo})
        if p == "/api/agenda/" and req.method == "GET":
            return httpx.Response(200, json={"count": 1, "next": None, "results": [
                {"id": 1, "fecha": FECHA, "hora_inicio": "10:00:00", "titulo": "Corte",
                 "user": {"value": 5, "text": "Marga"}, "estado": {"id": 1, "nombre": "Pendiente"}}]})
        return httpx.Response(404, json={"detail": "no"})


class FakeClaude:
    """Devuelve respuestas guionizadas y guarda lo que recibe."""

    def __init__(self, guion):
        self.guion = list(guion)
        self.llamadas = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.llamadas.append(json.loads(json.dumps(kw["messages"], default=str)))
        return self.guion.pop(0)


def resp(*bloques, stop="end_turn"):
    return SimpleNamespace(content=list(bloques), stop_reason=stop)


def texto(t):
    return TextBlock(type="text", text=t)


def herramienta(nombre, entrada, id_="tu_1"):
    return ToolUseBlock(type="tool_use", id=id_, name=nombre, input=entrada)


@pytest.fixture
def entorno():
    fk = FakeKoibox()
    koibox = KoiboxClient("k", http=httpx.Client(transport=httpx.MockTransport(fk.handler)))
    settings = Settings(koibox_api_key="k", empleadas={"5": "Marga"}, db_path=":memory:")
    store = Store(":memory:")
    return fk, koibox, settings, store


def test_servicios_excluye_internos(entorno):
    _, koibox, _, _ = entorno
    nombres = [s.nombre for s in koibox.servicios()]
    assert "Incidencia" not in nombres and len(nombres) == 3  # 2 normales + 1 combinado
    assert koibox.servicio(1).duracion_min == 45


def test_variantes_movil():
    assert _variantes_movil("34600111222")[0] == "600111222"


def test_flujo_reserva_completo(entorno):
    fk, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("buscar_servicios", {"texto": "láser piernas"}), stop="tool_use"),
        resp(herramienta("ver_huecos", {"servicio_ids": [1], "fecha": FECHA, "empleada_id": None}),
             stop="tool_use"),
        resp(texto("Mañana tengo a las 10:00 o 11:30 con Marga. ¿Cuál prefieres?")),
        resp(herramienta("reservar_cita", {"servicio_ids": [1], "fecha": FECHA, "hora": "11:30",
                                           "empleada_id": 5, "ficha_nueva": {"nombre": "", "apellido1": "", "apellido2": "", "email": "", "fecha_nacimiento": "", "sexo": ""},
                                           "confirmado_por_clienta": True}), stop="tool_use"),
        resp(texto("¡Listo! Te esperamos.")),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    r1 = a.responder("34600111222", "Lucía", "Quiero láser de piernas mañana")
    assert "10:00" in r1
    r2 = a.responder("34600111222", "Lucía", "Sí, a las 11:30 perfecto")
    assert r2 == (f"✅ *Cita reservada*\n\n📅 *Fecha*: {_fecha_larga(FECHA)}, *11:30*\n👤 *Profesional*: Marga\n"
                  "✂ *Servicios*: Láser piernas completas\n💰 *Precio*: 60 €\n\n¡Te esperamos! 😊")
    assert len(fk.citas_creadas) == 1
    cita = fk.citas_creadas[0]
    assert cita["hora_inicio"] == "11:30" and cita["hora_fin"] == "12:15"
    assert cita["cliente"] == 7 and cita["user"] == 5 and cita["servicios"] == [1]
    # El mensaje de confirmación lo compone el código: Claude no vuelve a escribir tras reservar
    assert len(claude.guion) == 1 and len(claude.llamadas[-1]) == 7
    # El historial se guarda y se reenvía completo, con la confirmación como último mensaje
    ultimo = store.historial("34600111222")[-1]
    assert ultimo["role"] == "assistant" and ultimo["content"][0]["text"] == r2


def test_no_reserva_hueco_no_consultado(entorno):
    fk, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("reservar_cita", {"servicio_ids": [1], "fecha": FECHA, "hora": "10:00",
                                           "empleada_id": 5, "ficha_nueva": {"nombre": "", "apellido1": "", "apellido2": "", "email": "", "fecha_nacimiento": "", "sexo": ""},
                                           "confirmado_por_clienta": True}), stop="tool_use"),
        resp(texto("Déjame mirar primero los huecos.")),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    a.responder("34611000000", "Ana", "Resérvame a las 10")
    assert fk.citas_creadas == []
    resultado = claude.llamadas[-1][-1]["content"][0]
    assert resultado["is_error"] is True


def test_crea_clienta_nueva(entorno):
    fk, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("ver_huecos", {"servicio_ids": [2], "fecha": FECHA, "empleada_id": 5}),
             stop="tool_use"),
        resp(herramienta("reservar_cita", {"servicio_ids": [2], "fecha": FECHA, "hora": "10:00",
                                           "empleada_id": 5, "ficha_nueva": {"nombre": "Ana", "apellido1": "Pérez", "apellido2": "Gil", "email": "ana@ejemplo.test", "fecha_nacimiento": "1990-05-03", "sexo": "m"},
                                           "confirmado_por_clienta": True}, id_="tu_2"), stop="tool_use"),
        resp(texto("Reservado.")),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    a.responder("34611000000", "Ana", "Sí, confirmo corte a las 10")
    nueva = next(c for c in fk.clientes if c["id"] == 99)
    assert nueva["nombre"] == "Ana" and nueva["apellido1"] == "Pérez" and nueva["movil"] == "611000000"
    assert nueva["apellido2"] == "Gil" and nueva["email"] == "ana@ejemplo.test"
    assert nueva["fecha_nacimiento"] == "1990-05-03" and nueva["sexo"] == "m" and "deducido" in nueva["notas"]
    assert nueva["is_suscrito_newsletter"] is False
    assert fk.citas_creadas[0]["cliente"] == 99


def test_pasar_a_persona_silencia_al_asistente(entorno):
    _, koibox, settings, store = entorno
    avisos = []
    claude = FakeClaude([
        resp(herramienta("pasar_a_persona", {"motivo": "Quiere cancelar"}), stop="tool_use"),
        resp(texto("Le paso tu mensaje a una compañera.")),
        resp(texto("SILENCIO")),
    ])
    a = Asistente(settings, koibox, store, claude=claude, avisar_equipo=lambda t, m: avisos.append((t, m)))
    a.responder("34600111222", "Lucía", "Quiero anular mi cita")
    assert avisos == [("34600111222", "Quiere cancelar")]
    # Lee el mensaje nuevo, pero si insiste en lo mismo no contesta
    assert a.responder("34600111222", "Lucía", "¿Hola?") is None


def test_si_promete_una_companera_sin_herramienta_se_pasa_igual(entorno):
    _, koibox, settings, store = entorno
    avisos = []
    claude = FakeClaude([resp(texto("Ahora el centro está cerrado y una compañera retomará tu caso mañana."))])
    a = Asistente(settings, koibox, store, claude=claude, avisar_equipo=lambda t, m: avisos.append((t, m)))
    a.responder("34600111333", "Lucía", "quiero cambiar mi cita")
    assert store.pausa("34600111333") == "asistente" and len(avisos) == 1
    # Una respuesta normal no pasa nada
    claude2 = FakeClaude([resp(texto("¿Qué servicio quieres?"))])
    b = Asistente(settings, koibox, store, claude=claude2, avisar_equipo=lambda t, m: avisos.append((t, m)))
    b.responder("34600111444", "Ana", "quiero cita")
    assert store.pausa("34600111444") is None and len(avisos) == 1


def test_rechaza_fecha_pasada_y_domingo(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    with pytest.raises(ValueError):
        a._validar_fecha("2020-01-01")
    domingo = date.today() + timedelta(days=(6 - date.today().weekday()) % 7 or 7)
    with pytest.raises(ValueError):
        a._validar_fecha(domingo.isoformat())


def test_mis_citas(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    r = a._mis_citas("34600111222")
    assert r["citas"][0]["profesional"] == "Marga" and r["citas"][0]["hora"] == "10:00"


def test_firma_webhook():
    cuerpo = b'{"a":1}'
    firma = "sha256=" + hmac.new(b"secreto", cuerpo, hashlib.sha256).hexdigest()
    assert firma_valida("secreto", cuerpo, firma)
    assert not firma_valida("otro", cuerpo, firma)
    assert not firma_valida("secreto", cuerpo, None)


def test_extraer_mensajes():
    payload = {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": "34600111222", "profile": {"name": "Lucía"}}],
        "messages": [{"id": "wamid.1", "from": "34600111222", "type": "text", "text": {"body": "Hola"}}],
    }}]}]}
    assert extraer_mensajes(payload) == [{"id": "wamid.1", "telefono": "34600111222", "nombre": "Lucía",
                                          "tipo": "text", "texto": "Hola"}]


def test_store_dedup_y_recorte():
    s = Store(":memory:")
    assert s.marcar_procesado("x") and not s.marcar_procesado("x")
    msgs = []
    for i in range(50):
        msgs.append({"role": "user", "content": f"m{i}"})
        msgs.append({"role": "assistant", "content": [{"type": "text", "text": "ok"}]})
    corto = recortar(msgs)
    assert len(corto) <= 80 and corto[0]["role"] == "user" and isinstance(corto[0]["content"], str)


def test_webhook_http(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import main

    for k, v in {"KOIBOX_API_KEY": "k", "WA_TOKEN": "t", "WA_PHONE_NUMBER_ID": "1",
                 "WA_VERIFY_TOKEN": "verifica", "WA_APP_SECRET": "secreto",
                 "DB_PATH": str(tmp_path / "db.sqlite3")}.items():
        monkeypatch.setenv(k, v)
    main.componentes.cache_clear()
    c = TestClient(main.app)
    ok = c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verifica",
                                   "hub.challenge": "123"})
    assert ok.status_code == 200 and ok.text == "123"
    assert c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "mal"}).status_code == 403
    assert c.post("/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=00"}).status_code == 401

    # Un eco de la app (recepción contesta) pone la conversación en manos humanas
    cuerpo = json.dumps({"entry": [{"changes": [{"field": "smb_message_echoes", "value": {
        "message_echoes": [{"to": "34600111222"}]}}]}]}).encode()
    firma = "sha256=" + hmac.new(b"secreto", cuerpo, hashlib.sha256).hexdigest()
    assert c.post("/webhook", content=cuerpo, headers={"X-Hub-Signature-256": firma}).status_code == 200
    assert main.componentes()[1].en_manos_humanas("34600111222")
    main.componentes.cache_clear()


def test_recordatorios_agrupa_por_clienta(entorno):
    from app.recordatorios import preparar

    fk, koibox, _, _ = entorno
    citas = [
        {"id": 1, "cliente": {"value": 7}, "hora_inicio": "12:00:00", "titulo": "Manicura",
         "estado": {"nombre": "Pendiente"}},
        {"id": 2, "cliente": {"value": 7}, "hora_inicio": "10:00:00", "titulo": "Corte",
         "estado": {"nombre": "Pendiente"}},
        {"id": 3, "cliente": {"value": 8}, "hora_inicio": "11:00:00", "titulo": "Láser",
         "estado": {"nombre": "Anulada por el usuario"}},
    ]
    original = fk.handler

    def handler(req):
        if req.url.path == "/api/agenda/" and req.method == "GET":
            return httpx.Response(200, json={"count": 3, "next": None, "results": citas})
        if req.url.path == "/api/clientes/7/":
            return httpx.Response(200, json={"id": 7, "nombre": "Lucía", "movil": "600111222", "is_active": True})
        return original(req)

    koibox._http = httpx.Client(transport=httpx.MockTransport(handler))
    envios = preparar(koibox, FECHA)
    assert envios == [{"cita_id": 2, "telefono": "34600111222", "nombre": "Lucía", "hora": "10:00",
                       "servicios": "Corte, Manicura"}]


def test_diagnostico_no_muestra_claves(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main

    for v in main.VARIABLES:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("WA_VERIFY_TOKEN", "secreto-de-prueba")
    r = TestClient(main.app).get("/diagnostico")
    assert r.status_code == 200
    assert "secreto-de-prueba" not in r.text
    assert r.json()["variables_puestas"]["WA_VERIFY_TOKEN"] is True
    assert r.json()["variables_puestas"]["WA_TOKEN"] is False


def test_ignora_mensajes_de_otro_numero():
    from app.main import solo_nuestro_numero
    payload = {"entry": [{"changes": [
        {"field": "messages", "value": {"metadata": {"phone_number_id": "PRUEBA"}, "messages": [{"id": "a"}]}},
        {"field": "messages", "value": {"metadata": {"phone_number_id": "NUESTRO"}, "messages": [{"id": "b"}]}},
    ]}]}
    limpio = solo_nuestro_numero(payload, "NUESTRO")
    cambios = limpio["entry"][0]["changes"]
    assert len(cambios) == 1
    assert cambios[0]["value"]["messages"][0]["id"] == "b"


# --- Estilo del salón -----------------------------------------------------
EXPORT_ANDROID = """\
12/11/26, 10:02 - Los mensajes y las llamadas están cifrados de extremo a extremo.
12/11/26, 10:02 - María López: Hola buenas! Teníais hueco para láser mañana?
12/11/26, 10:03 - María López: Soy María, mi móvil es 600 111 222
12/11/26, 10:05 - Selfie Beauty: Hola María!! 😊 Sí, mañana a las 11:30 con Marga, ¿te va bien?
Si no, a las 17:00 también.
12/11/26, 10:06 - María López: <Multimedia omitido>
12/11/26, 10:07 - María López: Perfecto a las 11:30
12/11/26, 10:08 - Selfie Beauty: Genial, te la dejo apuntada. Cualquier cosa nos dices, besitos 💕
"""

EXPORT_IPHONE = """\
[13/11/26, 18:40:11] Selfie Beauty: ‎Este chat es con una cuenta de empresa.
[13/11/26, 18:41:02] Ana Ruiz: Cuánto cuesta el corte? escribidme a ana.ruiz@gmail.com
[13/11/26, 18:45:30] Selfie Beauty: Hola Ana! El corte y peinado son 25 €. ¿Quieres que te busque hueco? 😊
"""


def test_parsear_export_y_anonimizar():
    from app.estilo import detectar_salon, intercambios, parsear_export

    a, b = parsear_export(EXPORT_ANDROID), parsear_export(EXPORT_IPHONE)
    assert all("Multimedia" not in m.texto and "cifrados" not in m.texto for m in a)
    assert a[2].texto.endswith("Si no, a las 17:00 también.")  # línea de continuación
    assert detectar_salon([a, b]) == "Selfie Beauty"

    pares = intercambios(a, "Selfie Beauty") + intercambios(b, "Selfie Beauty")
    assert len(pares) == 3
    todo = " ".join(p.clienta + p.salon for p in pares)
    for dato in ("María", "Maria", "López", "600 111 222", "Ana", "ana.ruiz@gmail.com"):
        assert dato not in todo
    assert "[nombre]" in pares[0].salon and "[teléfono]" in pares[0].clienta
    assert "Marga" in pares[0].salon  # los nombres del equipo se quedan


def test_generar_guia(tmp_path):
    from app import estilo

    (tmp_path / "a.txt").write_text(EXPORT_ANDROID, encoding="utf-8")
    (tmp_path / "b.txt").write_text(EXPORT_IPHONE, encoding="utf-8")
    salida = tmp_path / "estilo.md"
    assert estilo.main([str(tmp_path / "a.txt"), str(tmp_path / "b.txt"), "--salida", str(salida)]) == 0
    guia = salida.read_text(encoding="utf-8")
    assert "## Rasgos" in guia and "de tú" in guia and "😊" in guia
    assert guia.count("Selfie: ") == 3 and "López" not in guia


def test_asistente_usa_la_guia(entorno, tmp_path):
    fk, koibox, _, store = entorno
    guia = tmp_path / "estilo.md"
    guia.write_text("# Cómo hablamos\nSelfie: Hola guapa!! 😊", encoding="utf-8")
    settings = Settings(koibox_api_key="k", db_path=":memory:", estilo_path=str(guia))
    claude = FakeClaude([resp(texto("Hola guapa!!"))])
    capturado = {}

    def create(**kw):
        capturado.update(kw)
        return claude._create(**kw)

    claude.messages.create = create
    Asistente(settings, koibox, store, claude=claude).responder("34600111222", "Ana", "hola")
    system = capturado["system"]
    assert "Hola guapa!!" in system[-1]["text"] and system[-1]["cache_control"]
    # Sin guía, el asistente funciona igual
    settings2 = Settings(koibox_api_key="k", db_path=":memory:", estilo_path=str(tmp_path / "no.md"))
    assert len(Asistente(settings2, koibox, store, claude=claude)._system("Ana")) == 2


def test_guarda_respuestas_del_equipo(tmp_path):
    from app.estilo import intercambios_de_bd

    ruta = str(tmp_path / "db.sqlite3")
    s = Store(ruta)
    assert not s.anotar_respuesta_equipo("34600", "Hola!")  # sin mensaje previo de la clienta
    s.anotar_mensaje_clienta("34600", "Hola, precio del láser?")
    s.anotar_mensaje_clienta("34600", "de piernas")
    assert s.anotar_respuesta_equipo("34600", "Hola guapa! Piernas completas son 60 € 😊")
    assert s.ejemplos_equipo() == [("Hola, precio del láser?\nde piernas", "Hola guapa! Piernas completas son 60 € 😊")]
    pares = intercambios_de_bd(ruta)
    assert pares[0].salon.startswith("Hola guapa")


def test_tinte_es_color_raiz_de_combinados(tmp_path):
    from app.koibox import Servicio

    class AgendaFalsa:
        def servicios(self):
            return [
                Servicio(1, "Color raíz", 30.0, 60, "Peluquería"),
                Servicio(2, "Corte + color raíz", 45.0, 90, "Servicios combinados"),
                Servicio(3, "Lavar y peinar + color completo", 60.0, 120, "Servicios combinados"),
                Servicio(4, "Lavar y peinar + color raíz", 40.0, 90, "Servicios combinados"),
            ]

    a = Asistente.__new__(Asistente)
    a.agenda = AgendaFalsa()
    ids = [s["id"] for s in a._buscar_servicios("quiero un tinte")]
    assert 1 not in ids and 3 not in ids[:2] and set(ids[:2]) == {2, 4}
    ids = [s["id"] for s in a._buscar_servicios("tinte completo")]
    assert ids[0] == 3 and 1 not in ids


def test_prefiere_servicio_combinado(tmp_path):
    from app.koibox import Servicio

    class AgendaFalsa:
        def servicios(self):
            return [
                Servicio(1, "Manicura semipermanente", 20.0, 45, "Uñas"),
                Servicio(2, "Manicura semipermanente", 20.0, 45, "Servicios combinados"),
                Servicio(3, "Manicura normal", 12.0, 30, "Uñas"),
            ]

    a = Asistente.__new__(Asistente)
    a.agenda = AgendaFalsa()
    ids = [s["id"] for s in a._buscar_servicios("manicura semipermanente")]
    assert ids[0] == 2 and 1 not in ids


def test_reserva_pone_primero_el_combinado():
    from app.koibox import Servicio

    servicios = {1: Servicio(1, "Manicura", 12.0, 30, "Uñas"),
                 2: Servicio(2, "Corte + color raíz", 45.0, 90, "Servicios combinados")}

    class AgendaFalsa:
        creada = None

        def servicio(self, i):
            return servicios[i]

        def horas_disponibles(self, fecha, ids, emp):
            return [{"hora": "10:00", "user": emp}]

        def buscar_cliente_por_movil(self, tel):
            return {"id": 7}

        def clientes_por_movil(self, tel, maximo=10):
            return [{"id": 7, "nombre": "Lucía"}]

        def crear_cita(self, **kw):
            AgendaFalsa.creada = kw
            return {"id": 99}

    a = Asistente.__new__(Asistente)
    a.agenda = AgendaFalsa()
    a.s = Settings(koibox_api_key="k", empleadas={"5": "Marga"}, db_path=":memory:")
    a.store, a.fichas = Store(":memory:"), None
    fecha = (date.today() + timedelta(days=3)).isoformat()
    a._validar_fecha = lambda f: None
    a._huecos_vistos = {"34600": {(fecha, "10:00", 5)}}
    r = a._reservar("34600", {"servicio_ids": [1, 2], "fecha": fecha, "hora": "10:00",
                              "empleada_id": 5, "ficha_nueva": {"nombre": "", "apellido1": "", "apellido2": "", "email": "", "fecha_nacimiento": "", "sexo": ""}, "confirmado_por_clienta": True})
    assert AgendaFalsa.creada["servicio_ids"] == [2, 1]
    assert r["servicio"] == "Corte + color raíz + Manicura"


def test_combinados_de_koibox(entorno):
    fk, koibox, settings, store = entorno
    comb = koibox.servicio(-40)
    assert comb.categoria == "Servicios combinados" and comb.precio == 25.0 and comb.duracion_min == 50
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    ids = [s["id"] for s in a._buscar_servicios("corte y peinado")]
    assert ids == [-40]  # el normal con el mismo nombre no se ofrece
    koibox.horas_disponibles(FECHA, [-40, 1])
    q = fk.peticiones[-1].url.params
    assert q.get_list("servicios_combinados") == ["40"] and q.get_list("servicios") == ["1"]
    koibox.crear_cita(fecha=FECHA, hora_inicio="10:00", servicio_ids=[-40, 1], empleada_id=5,
                      cliente_id=7, titulo="x")
    cuerpo = fk.citas_creadas[-1]
    assert cuerpo["servicios_combinados"] == [40] and cuerpo["servicios"] == [1]
    assert "hora_fin" not in cuerpo
    assert list(cuerpo).index("servicios_combinados") < list(cuerpo).index("servicios")


# --- Cambiar y anular citas -------------------------------------------------

class AgendaCambios:
    """Agenda falsa con citas de dos clientas para probar cambiar/anular."""

    def __init__(self, citas):
        self.citas = citas
        self.parches: list[tuple[int, dict]] = []

    def buscar_cliente_por_movil(self, tel):
        return {"id": 7} if tel == "34600111222" else {"id": 8}

    def clientes_por_movil(self, tel, maximo=10):
        return [{"id": self.buscar_cliente_por_movil(tel)["id"], "nombre": "Clienta"}]

    def citas_de_cliente(self, cliente_id, desde):
        return [c for c in self.citas if c["cliente"] == cliente_id]

    def horas_disponibles(self, fecha, ids, emp):
        return [{"hora": "17:00", "user": emp}]

    def servicio(self, i):
        from app.koibox import Servicio
        return Servicio(2, "Corte y peinado", 25.5, 40, "Peluquería") if i == 2 else None

    def actualizar_cita(self, cita_id, cambios):
        self.parches.append((cita_id, cambios))
        return {"id": cita_id}


def _cita(id_, dias, cliente=7, **extra):
    f = (date.today() + timedelta(days=dias)).isoformat()
    return {"id": id_, "cliente": cliente, "fecha": f, "hora_inicio": "10:00:00", "hora_fin": "11:30:00",
            "titulo": "Corte y color", "user": {"value": 5, "text": "Marga"},
            "estado": {"id": 1, "nombre": "Pendiente"}, "servicios": [{"id": 2}], **extra}


def _asistente_cambios(agenda, **ajustes):
    s = Settings(koibox_api_key="k", db_path=":memory:", empleadas={"5": "Marga"},
                 cambios_citas=True, estado_anulada_id=4, **ajustes)
    return Asistente(s, agenda, Store(":memory:"), claude=FakeClaude([]))


def test_sin_activar_no_hay_cambios():
    a = Asistente(Settings(koibox_api_key="k", db_path=":memory:"), AgendaCambios([]),
                  Store(":memory:"), claude=FakeClaude([]))
    nombres = {h["name"] for h in a.herramientas}
    assert "cambiar_cita" not in nombres and "anular_cita" not in nombres
    assert "tú no puedes hacerlo" in a._prompt_negocio()
    with pytest.raises(ValueError):
        a._ejecutar("34600111222", "anular_cita", {"cita_id": 1, "confirmado_por_clienta": True})


def test_anular_cita_propia():
    ag = AgendaCambios([_cita(1, 3), _cita(2, 3, cliente=8),
                        _cita(3, 4, estado={"id": 9, "nombre": "Eliminada"})])
    a = _asistente_cambios(ag)
    assert {"cambiar_cita", "anular_cita"} <= {h["name"] for h in a.herramientas}
    citas = a._mis_citas("34600111222")["citas"]
    assert [c["cita_id"] for c in citas] == [1] and citas[0]["se_puede_cambiar"] is True
    with pytest.raises(ValueError):  # sin confirmar
        a._anular("34600111222", {"cita_id": 1, "confirmado_por_clienta": False})
    with pytest.raises(ValueError):  # cita de otra clienta
        a._anular("34600111222", {"cita_id": 2, "confirmado_por_clienta": True})
    r = a._anular("34600111222", {"cita_id": 1, "confirmado_por_clienta": True})
    assert ag.parches[0][0] == 1 and ag.parches[0][1]["estado"] == 4
    assert r["mensaje_whatsapp"].startswith("❌ *Cita anulada*\n\n📅 *Fecha*: ")
    assert "👤 *Profesional*: Marga\n✂ *Servicios*: Corte y peinado" in r["mensaje_whatsapp"]
    assert "Precio" not in r["mensaje_whatsapp"] and r["mensaje_whatsapp"].endswith("Cuando quieras, te busco otra cita 😊")


def test_no_cambia_con_poca_antelacion_ni_citas_enlazadas():
    ag = AgendaCambios([_cita(1, 0), _cita(2, 5), _cita(3, 5, parent=2)])
    a = _asistente_cambios(ag)
    estados = {c["cita_id"]: c["se_puede_cambiar"] for c in a._mis_citas("34600111222")["citas"]}
    assert estados == {1: False, 2: False, 3: False}
    for i in (1, 2, 3):
        with pytest.raises(ValueError):
            a._anular("34600111222", {"cita_id": i, "confirmado_por_clienta": True})
    assert ag.parches == []


def test_cambiar_cita():
    ag = AgendaCambios([_cita(1, 3)])
    a = _asistente_cambios(ag)
    nueva = (date.today() + timedelta(days=5)).isoformat()
    e = {"cita_id": 1, "fecha": nueva, "hora": "17:00", "empleada_id": 5, "confirmado_por_clienta": True}
    with pytest.raises(ValueError):  # hueco no consultado
        a._cambiar("34600111222", e)
    a._huecos_vistos.setdefault("34600111222", set()).add((nueva, "17:00", 5))
    r = a._cambiar("34600111222", e)
    assert r["ok"] and ag.parches == [(1, {"fecha": nueva, "hora_inicio": "17:00", "user": 5,
                                           "titulo": "Corte y color", "hora_fin": "18:30"})]
    assert r["mensaje_whatsapp"] == (f"✅ *Cita cambiada*\n\n📅 *Fecha*: {_fecha_larga(nueva)}, *17:00*\n"
                                     "👤 *Profesional*: Marga\n✂ *Servicios*: Corte y peinado\n💰 *Precio*: 25,50 €\n\n"
                                     "¡Te esperamos! 😊")


def test_koibox_actualizar_cita(entorno):
    fk, koibox, _, _ = entorno
    peticiones = []

    def handler(req):
        peticiones.append(req)
        return httpx.Response(200, json={"id": 555})

    koibox._http = httpx.Client(transport=httpx.MockTransport(handler))
    koibox.actualizar_cita(555, {"estado": 4})
    assert peticiones[0].method == "PATCH" and peticiones[0].url.path == "/api/agenda/555/"
    assert json.loads(peticiones[0].content) == {"estado": 4}


def test_diagnostico_estados(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    class KFalso:
        def __init__(self, *a, **k):
            pass

        def citas_entre(self, desde, hasta):
            return [{"estado": {"id": 1, "nombre": "Pendiente", "cliente": "x"}},
                    {"estado": {"id": 4, "nombre": "Anulada cliente"}},
                    {"estado": {"id": 1, "nombre": "Pendiente"}}]

    monkeypatch.setenv("KOIBOX_API_KEY", "k")
    monkeypatch.setattr(main, "KoiboxClient", KFalso)
    main.app.dependency_overrides[main.solo_admin] = lambda: main.Quien(None, "Administración", "admin", True)
    try:
        r = TestClient(main.app).get("/diagnostico/estados").json()
    finally:
        main.app.dependency_overrides.pop(main.solo_admin, None)
    assert r["estados"] == [{"id": 1, "nombre": "Pendiente", "citas": 2},
                            {"id": 4, "nombre": "Anulada cliente", "citas": 1}]


def test_tras_pasarla_lee_antes_de_callar(entorno):
    _, koibox, settings, store = entorno
    claude = FakeClaude([resp(texto("SILENCIO")),
                         resp(texto("Abrimos de 10:00 a 20:30."))])
    a = Asistente(settings, koibox, store, claude=claude)
    a._pasar("34600111222", "quiere hablar de una queja")
    assert store.pausa("34600111222") == "asistente"
    assert a.responder("34600111222", "Lucía", "¿me contestáis?") is None
    assert "Ya pasaste esta conversación" in json.dumps(claude.llamadas[0], ensure_ascii=False)
    assert a.responder("34600111222", "Lucía", "¿a qué hora abrís?") == "Abrimos de 10:00 a 20:30."
    # Si ya contesta una persona del equipo, el asistente no lee ni habla
    store.pasar_a_humano("34600111222")
    assert store.pausa("34600111222") == "equipo"
    assert a.responder("34600111222", "Lucía", "otra cosa") is None
    assert len(claude.llamadas) == 2


def test_no_ofrece_descuentos(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    prompt = a._prompt_negocio()
    assert "10 %" not in prompt and "No ofrezcas descuentos" in prompt


def test_numero_compartido_pregunta_quien_es(entorno):
    fk, koibox, settings, store = entorno
    fk.clientes.append({"id": 8, "nombre": "Carmen", "apellido1": "Ruiz", "movil": "600111222"})

    class Nucleo:
        elegida = None

        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "Lucía"},
                                                {"koibox_id": 8, "nombre": "Carmen Ruiz"}]}

        def elegir_ficha(self, tel, kid):
            Nucleo.elegida = kid
            return True

    claude = FakeClaude([
        resp(herramienta("mis_citas", {}), stop="tool_use"),
        resp(texto("¿Eres Lucía o Carmen?")),
        resp(herramienta("elegir_ficha", {"cliente_id": 8}), stop="tool_use"),
        resp(herramienta("mis_citas", {}, id_="tu_2"), stop="tool_use"),
        resp(texto("Tienes cita mañana a las 10:00.")),
        resp(texto("¡De nada!")),
    ])
    a = Asistente(settings, koibox, store, claude=claude, fichas=Nucleo())
    a.responder("34600111222", "Lucía", "¿Cuándo tengo cita?")
    primero = claude.llamadas[0][-1]["content"][0]["text"]
    assert "varias fichas" in primero and "Carmen Ruiz (cliente_id 8)" in primero
    error = claude.llamadas[1][-1]["content"][0]
    assert error["is_error"] and "elegir_ficha" in error["content"]
    a.responder("34600111222", "Lucía", "Soy Carmen")
    assert Nucleo.elegida == 8 and store.ficha_elegida("34600111222") == 8
    # Ya elegida: ni error ni aviso en el contexto
    assert not claude.llamadas[4][-1]["content"][0].get("is_error")
    a.responder("34600111222", "Lucía", "Gracias")
    assert "varias fichas" not in claude.llamadas[5][-1]["content"][0]["text"]
    # Un id que no es de este número no vale
    with pytest.raises(ValueError):
        a._elegir_ficha("34600111222", 12345)


def test_franja_y_horas_con_botones(entorno):
    fk, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("ofrecer_opciones", {"texto": "¿Mañana, mediodía o tarde?",
                                              "opciones": ["Mañana", "Mediodía", "Tarde"]}), stop="tool_use"),
        resp(herramienta("ver_huecos", {"servicio_ids": [1], "fecha": FECHA, "empleada_id": None,
                                        "franja": "mañana"}), stop="tool_use"),
        resp(herramienta("ofrecer_opciones", {"texto": "Tengo estas horas:",
                                              "opciones": ["10:00 Marga", "11:30 Marga"]}), stop="tool_use"),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    r = a.responder("34600111222", "Lucía", "Quiero láser piernas mañana")
    assert r == "¿Mañana, mediodía o tarde?" and r.opciones == ["🌅 Mañana", "☀️ Mediodía", "🌙 Tarde"]
    r = a.responder("34600111222", "Lucía", "Mañana")
    assert r.opciones == ["🕐 10:00 Marga", "🕐 11:30 Marga"]
    huecos = json.loads(claude.llamadas[2][-1]["content"][0]["content"])
    assert [h["hora"] for h in huecos["huecos"]] == ["10:00", "11:30"]
    # El historial alterna bien y recuerda lo que se ofreció
    historial = store.historial("34600111222")
    assert "[Opciones: 🕐 10:00 Marga | 🕐 11:30 Marga]" in historial[-1]["content"][0]["text"]
    roles = [m["role"] for m in historial]
    assert all(x != y for x, y in zip(roles, roles[1:]))


def test_franja_filtra_huecos(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    assert a._ver_huecos("346", [1], FECHA, None, "tarde")["huecos"] == []
    assert len(a._ver_huecos("346", [1], FECHA, None, None)["huecos"]) == 2


def test_enviar_opciones_botones_o_lista():
    from app.whatsapp import WhatsAppClient
    enviados = []

    def handler(req):
        enviados.append(json.loads(req.content))
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    wa = WhatsAppClient("t", "123", http=httpx.Client(transport=httpx.MockTransport(handler)))
    wa.enviar_opciones("346", "¿Cuándo?", ["Mañana", "Mediodía", "Tarde"])
    wa.enviar_opciones("346", "Horas:", [f"{h}:00 Marga" for h in range(10, 15)])
    botones, lista = enviados[0]["interactive"], enviados[1]["interactive"]
    assert botones["type"] == "button" and [b["reply"]["title"] for b in botones["action"]["buttons"]] == \
        ["Mañana", "Mediodía", "Tarde"]
    assert lista["type"] == "list" and len(lista["action"]["sections"][0]["rows"]) == 5


def test_horas_pegadas_no_dejan_huecos():
    from app.assistant import _horas_pegadas
    # Marga: libre 10:00-11:00 (tramo seguido cada 15 min) y 12:30; Laura: solo 17:00
    huecos = [{"user": 5, "hora": h} for h in ("10:00", "10:15", "10:30", "10:45", "11:00", "12:30")] + \
             [{"user": 6, "hora": "17:00"}]
    assert _horas_pegadas(huecos) == {(5, "10:00"), (5, "11:00"), (5, "12:30"), (6, "17:00")}


def test_ver_huecos_pone_primero_las_pegadas(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    a.agenda = SimpleNamespace(
        servicio=koibox.servicio,
        horas_disponibles=lambda f, s, e: [{"user": 5, "hora": h} for h in ("10:00", "10:30", "11:00", "11:30")])
    r = a._ver_huecos("346", [1], FECHA, None, "mañana")
    assert [(h["hora"], h["sin_dejar_hueco"]) for h in r["huecos"]] == \
        [("10:00", True), ("11:30", True), ("10:30", False), ("11:00", False)]
    assert r["duracion_total_min"] == 45


def test_pone_botones_aunque_conteste_con_texto(entorno):
    _, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(texto("¿Te viene mejor por la mañana, a mediodía o por la tarde?")),
        resp(herramienta("ver_huecos", {"servicio_ids": [1], "fecha": FECHA, "empleada_id": None,
                                        "franja": "mañana"}), stop="tool_use"),
        resp(texto("Tengo a las 10:00 o a las 11:30 con Marga, ¿cuál prefieres?")),
        resp(texto("Perfecto, te espero.")),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    assert a.responder("34600111222", "Lucía", "Quiero láser").opciones == ["🌅 Mañana", "☀️ Mediodía", "🌙 Tarde"]
    assert a.responder("34600111222", "Lucía", "Mañana").opciones == ["🕐 10:00 Marga", "🕐 11:30 Marga"]
    assert a.responder("34600111222", "Lucía", "Vale").opciones == []


def test_ofrece_lo_mismo_que_la_ultima_vez(entorno):
    fk, koibox, settings, store = entorno

    class Fichas:
        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "Lucía"}]}

        def ultimos_servicios(self, kid):
            assert kid == 7
            return {"fecha": "2026-11-20", "servicios": [{"id": 1, "nombre": "Láser piernas completas"},
                                                         {"id": 999, "nombre": "Servicio retirado"}]}

    claude = FakeClaude([
        resp(herramienta("servicios_ultima_vez", {}), stop="tool_use"),
        resp(herramienta("ofrecer_opciones", {"texto": "¿Láser piernas como la última vez?",
                                              "opciones": ["Sí, lo mismo", "Otros servicios"]}), stop="tool_use"),
    ])
    a = Asistente(settings, koibox, store, claude=claude, fichas=Fichas())
    r = a.responder("34600111222", "Lucía", "Quiero cita")
    assert r.opciones == ["✅ Sí, lo mismo", "✏️ Otros servicios"]
    ultima = json.loads(claude.llamadas[1][-1]["content"][0]["content"])
    assert ultima == {"fecha": "2026-11-20", "servicios": [{"id": 1, "nombre": "Láser piernas completas"}]}


def test_ultima_vez_con_numero_compartido_pregunta_quien_es(entorno):
    fk, koibox, settings, store = entorno

    class Fichas:
        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "Lucía"},
                                                {"koibox_id": 8, "nombre": "Carmen"}]}

        def ultimos_servicios(self, kid):
            raise AssertionError("no debe leer la visita de nadie sin saber quién es")

    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=Fichas())
    with pytest.raises(ValueError):
        a._servicios_ultima_vez("34600111222")


def test_la_llama_por_su_nombre_de_pila_solo_si_sabe_quien_es(entorno):
    fk, koibox, settings, store = entorno

    class Fichas:
        fichas = [{"koibox_id": 7, "nombre": "LUCÍA PÉREZ", "nombre_pila": "LUCÍA"}]

        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": self.fichas}

    f = Fichas()
    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=f)
    assert "llámala Lucía, solo el nombre" in a._nota_nombre("34600111222")
    f.fichas = []
    assert "no la llames por ningún nombre" in a._nota_nombre("34600111222")
    f.fichas = [{"koibox_id": 7, "nombre": "Lucía Pérez", "nombre_pila": "Lucía"},
                {"koibox_id": 8, "nombre": "Carmen Pérez", "nombre_pila": "Carmen"}]
    assert "ningún nombre" in a._nota_nombre("34600111222")
    store.elegir_ficha("34600111222", 8)
    assert "llámala Carmen" in a._nota_nombre("34600111222")


def test_botones_con_icono():
    from app.assistant import con_iconos
    assert con_iconos(["Mañana", "Mediodía", "Tarde"]) == ["🌅 Mañana", "☀️ Mediodía", "🌙 Tarde"]
    assert con_iconos(["10:00 Marga", "🗓 Reservar cita", "Otros servicios"]) == \
        ["🕐 10:00 Marga", "🗓 Reservar cita", "✏️ Otros servicios"]
    assert con_iconos(["Sí, lo mismo", "Sin preferencia", "Ver mis citas"]) == \
        ["✅ Sí, lo mismo", "Sin preferencia", "👁 Ver mis citas"]


def test_saludo_segun_la_hora():
    from app.assistant import saludo_de_hora
    assert [saludo_de_hora(h) for h in (9, 13, 14, 20, 21, 2)] == \
        ["Buenos días", "Buenos días", "Buenas tardes", "Buenas tardes", "Buenas noches", "Buenas noches"]


def test_historial_sin_notas_viejas_ni_silencios():
    from app.assistant import _sin_razonamiento
    h = [{"role": "user", "content": [{"type": "text", "text": "[Contexto: lunes. Ya pasaste… contesta SILENCIO]"},
                                      {"type": "text", "text": "¿Hola?"}]},
         {"role": "assistant", "content": [{"type": "text", "text": "SILENCIO"}]}]
    limpio = _sin_razonamiento(h)
    assert limpio[0]["content"] == [{"type": "text", "text": "¿Hola?"}]
    assert "SILENCIO" not in json.dumps(limpio)


def test_ultima_visita_sale_de_koibox_si_el_nucleo_no_la_tiene(entorno):
    fk, koibox, settings, store = entorno

    class Fichas:
        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "Lucía", "nombre_pila": "Lucía"}]}

        def ultimos_servicios(self, kid):
            return None  # el núcleo solo guarda los últimos 30 días

    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=Fichas())
    pedidas = []

    def citas_de_cliente(cid, desde):
        pedidas.append(cid)
        return [{"fecha": "2026-03-02", "servicios": [{"id": 1}], "estado": {"nombre": "Realizada"}},
                {"fecha": "2026-06-10", "servicios": [{"id": 2}], "estado": {"nombre": "Anulada por el usuario"}}]
    a.agenda.citas_de_cliente = citas_de_cliente
    r = a._servicios_ultima_vez("34600111222")
    assert pedidas == [7] and r["fecha"] == "2026-03-02" and [s["id"] for s in r["servicios"]] == [1]


def test_al_devolverle_el_chat_olivia_sabe_que_vuelve_a_ser_suyo(entorno):
    _, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("pasar_a_persona", {"motivo": "No encuentra su última visita"}), stop="tool_use"),
        resp(texto("Le paso tu consulta a una compañera.")),
        resp(texto("Claro, dime qué servicio quieres.")),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    a.responder("34600111222", "David", "quiero cita")
    store.devolver_al_asistente("34600111222")
    assert store.pausa("34600111222") is None
    assert a.responder("34600111222", "David", "quiero que me la des tú") == "Claro, dime qué servicio quieres."
    enviado = json.dumps(claude.llamadas[-1], ensure_ascii=False)
    assert "Ya NO está con ninguna compañera" in enviado and "Ya pasaste" not in enviado
    roles = [m["role"] for m in claude.llamadas[-1]]
    assert all(x != y for x, y in zip(roles, roles[1:]))


def test_si_tiene_ficha_no_le_pide_nombre_ni_apellidos(entorno):
    fk, koibox, settings, store = entorno

    class Fichas:
        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "DAVID", "nombre_pila": "DAVID",
                                                 "nombre_completo": "DAVID GARCÍA LÓPEZ"}]}

    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=Fichas())
    nota = a._nota_nombre("34600111222")
    assert "llámala David" in nota and "David García López" in nota and "no le pidas nombre ni apellidos" in nota
    a.agenda.citas_de_cliente = lambda cid, desde: []
    r = a._mis_citas("34600111222")
    assert r["tiene_ficha"] is True and "Tiene ficha" in r["nota"]


def test_sin_ficha_no_reserva_sin_correo_ni_nacimiento():
    from app.assistant import _datos_ficha_nueva
    with pytest.raises(ValueError, match="correo electrónico, fecha de nacimiento"):
        _datos_ficha_nueva({"nombre": "Ana", "apellido1": "Pérez", "apellido2": "", "email": "",
                            "fecha_nacimiento": "", "sexo": ""})
    with pytest.raises(ValueError, match="no parece válido"):
        _datos_ficha_nueva({"nombre": "Ana", "apellido1": "Pérez", "email": "ana", "fecha_nacimiento": "1990-01-01"})
    d = _datos_ficha_nueva({"nombre": "Alex", "apellido1": "Ruiz", "email": "a@b.es",
                            "fecha_nacimiento": "1990-01-01", "sexo": "x"})
    assert d["sexo"] == ""


def test_mensaje_de_cita_con_la_estructura_del_centro():
    """Estructura exacta que pidió el centro; lo que va entre asteriscos sale en negrita en WhatsApp."""
    m = mensaje_cita("✅ *Cita reservada*", "2026-12-23", "19:15", "Carmen",
                     ["Piernas enteras zona XL hombre", "Brazos completo"], 50.0, "¡Te esperamos, David! 😊")
    assert m == ("✅ *Cita reservada*\n\n"
                 "📅 *Fecha*: miércoles 23 de diciembre, *19:15*\n"
                 "👤 *Profesional*: Carmen\n"
                 "✂ *Servicios*: Piernas enteras zona XL hombre\nBrazos completo\n"
                 "💰 *Precio*: 50 €\n\n"
                 "¡Te esperamos, David! 😊")


def test_confirmar_servicio_con_botones_si_y_otro(entorno):
    """Al confirmar el servicio van dos botones, «Sí» y «Otro», y el prompt manda seguir con las horas."""
    fk, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("ofrecer_opciones", {"texto": "¿Te hago Láser piernas completas?", "opciones": ["Sí", "Otro"]}),
             stop="tool_use"),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    r = a.responder("34600111222", "Lucía", "Quiero láser de piernas")
    assert r.opciones == ["✅ Sí", "✏️ Otro"]
    prompt = a._prompt_negocio()
    assert 'exactamente dos botones: "✅ Sí" y "✏️ Otro"' in prompt
    assert "pasa directo a las horas" in prompt and "Nunca des horas sin tener todos los servicios" in prompt
    assert "Sí, lo mismo" not in prompt and "Otros servicios" not in prompt


def test_orden_en_cita_mechas_tras_color_y_resto_tras_lavado():
    from app.assistant import _orden_en_cita
    from app.koibox import Servicio

    corte = Servicio(1, "Lady's Cut - Corte Señora", 20.0, 30, "Peluquería")
    mechas = Servicio(2, "Focused Shine - Mechas Semi-lights (10 Paquetes)", 50.0, 60, "Peluquería")
    color = Servicio(3, "Color raíz + lavado", 40.0, 90, "Servicios combinados")
    orden = sorted([corte, mechas, color], key=_orden_en_cita)
    assert [s.id for s in orden] == [3, 2, 1]


def test_cita_sola_con_parent_igual_a_su_id_si_se_puede_cambiar():
    # Koibox devuelve parent == id en las citas que no están enlazadas (el 80 % de las reales)
    ag = AgendaCambios([_cita(2, 5, parent=2), _cita(3, 6, parent=3), _cita(4, 7, parent=3)])
    a = _asistente_cambios(ag)
    estados = {c["cita_id"]: c["se_puede_cambiar"] for c in a._mis_citas("34600111222")["citas"]}
    assert estados == {2: True, 3: False, 4: False}
    a._anular("34600111222", {"cita_id": 2, "confirmado_por_clienta": True})
    assert ag.parches and ag.parches[0][0] == 2


def test_si_koibox_rechaza_anular_pasa_a_recepcion_sin_repetir():
    from app.koibox import KoiboxError

    class Rechaza(AgendaCambios):
        def actualizar_cita(self, cita_id, cambios):
            raise KoiboxError("Koibox PATCH agenda/2/ -> 405: Method not allowed")

    ag = Rechaza([_cita(2, 5)])
    a = _asistente_cambios(ag)
    avisos = []
    a.avisar_equipo = lambda tel, motivo: avisos.append(motivo)
    r = a._ejecutar("34600111222", "anular_cita", {"cita_id": 2, "confirmado_por_clienta": True})
    assert r["ok"] is False and r["pasada_a_recepcion"] is True
    assert avisos and "405" in avisos[0]


def test_anular_reintenta_con_el_estado_solo_si_koibox_rechaza_las_observaciones():
    from app.koibox import KoiboxError

    class Exigente(AgendaCambios):
        def actualizar_cita(self, cita_id, cambios):
            if "observaciones" in cambios:
                raise KoiboxError("Koibox PATCH agenda/2/ -> 400: observaciones")
            return super().actualizar_cita(cita_id, cambios)

    ag = Exigente([_cita(2, 5)])
    a = _asistente_cambios(ag)
    r = a._anular("34600111222", {"cita_id": 2, "confirmado_por_clienta": True})
    assert r["ok"] and ag.parches == [(2, {"estado": 4})]


class NucleoDatos:
    def __init__(self, faltan):
        self.faltan, self.guardado = faltan, None

    def fichas_de_telefono(self, tel):
        return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "Lucía", "nombre_pila": "Lucía"}]}

    def datos_que_faltan(self, kid):
        return self.faltan

    def completar_ficha(self, kid, **datos):
        self.guardado = datos


def test_pregunta_datos_una_sola_vez_y_con_motivos_ciertos(entorno):
    _, koibox, settings, store = entorno
    nucleo = NucleoDatos({"nacimiento": True, "apellido2": True, "ficha_igual": False})
    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=nucleo)
    q = a._pregunta_datos(7)
    assert "opcional" in q and "estadísticas" in q and "cumple" in q and "no te confundimos con nadie" in q
    assert "otra ficha" not in q
    assert a._pregunta_datos(7) == ""  # ya se pidió: no se repite


def test_pregunta_datos_menciona_otra_ficha_solo_si_existe(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]),
                  fichas=NucleoDatos({"nacimiento": False, "apellido2": True, "ficha_igual": True}))
    q = a._pregunta_datos(7)
    assert "otra ficha con tu mismo nombre" in q and "estadísticas" not in q


def test_no_pregunta_si_la_ficha_esta_completa_o_sin_nucleo(entorno):
    _, koibox, settings, store = entorno
    completa = Asistente(settings, koibox, store, claude=FakeClaude([]),
                         fichas=NucleoDatos({"nacimiento": False, "apellido2": False, "ficha_igual": False}))
    assert completa._pregunta_datos(7) == ""
    assert not store.datos_ya_pedidos(7)
    sin = Asistente(settings, koibox, store, claude=FakeClaude([]))
    assert sin._pregunta_datos(7) == ""


def test_completar_ficha_guarda_en_koibox_y_nucleo(entorno):
    fk, koibox, settings, store = entorno
    nucleo = NucleoDatos({"nacimiento": True, "apellido2": True, "ficha_igual": False})
    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=nucleo)
    r = a._completar_ficha("34600111222", {"apellido2": "García", "fecha_nacimiento": "1990-05-17"})
    assert r["guardado"] == ["apellido2", "fecha_nacimiento"]
    assert fk.parches == [("/api/clientes/7/", {"apellido2": "García", "fecha_nacimiento": "1990-05-17"})]
    assert nucleo.guardado["apellido2"] == "García"
    with pytest.raises(ValueError):
        a._completar_ficha("34600111222", {"apellido2": "", "fecha_nacimiento": "1850-01-01"})


def test_completar_ficha_no_pisa_lo_que_ya_hay(entorno):
    fk, koibox, settings, store = entorno
    nucleo = NucleoDatos({"nacimiento": False, "apellido2": True, "ficha_igual": False})
    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=nucleo)
    a._completar_ficha("34600111222", {"apellido2": "Ruiz", "fecha_nacimiento": "1990-05-17"})
    assert fk.parches == [("/api/clientes/7/", {"apellido2": "Ruiz"})]


def test_ficha_nueva_en_koibox_se_ve_aunque_la_copia_solo_tenga_una(entorno):
    fk, koibox, settings, store = entorno
    fk.clientes.append({"id": 8, "nombre": "Carmen", "apellido1": "Ruiz", "movil": "600111222"})
    a = Asistente(settings, koibox, store, claude=FakeClaude([]),
                  fichas=NucleoDatos({"nacimiento": False, "apellido2": False, "ficha_igual": False}))
    fichas, _ = a._fichas_y_elegida("34600111222")
    assert {f["koibox_id"] for f in fichas} == {7, 8}
    with pytest.raises(ValueError, match="varias fichas"):
        a._cliente("34600111222")


def test_abrir_ficha_por_whatsapp_en_cuanto_da_los_datos(entorno):
    fk, koibox, settings, store = entorno
    vacia = {"nombre": "", "apellido1": "", "apellido2": "", "email": "", "fecha_nacimiento": "", "sexo": ""}
    datos = {"nombre": "Ana", "apellido1": "Pérez", "apellido2": "Gil", "email": "ana@ejemplo.test",
             "fecha_nacimiento": "1990-05-03", "sexo": "m", "acepta_privacidad": True, "acepta_publicidad": False}
    claude = FakeClaude([
        resp(herramienta("abrir_ficha", {**datos, "acepta_privacidad": False}, id_="a1"), stop="tool_use"),
        resp(herramienta("abrir_ficha", datos, id_="a2"), stop="tool_use"),
        resp(texto("Ficha abierta.")),
    ])
    a = Asistente(settings, koibox, store, claude=claude)
    a.responder("34611000000", "Ana", "Mis datos")
    nuevas = [c for c in fk.clientes if c["id"] == 99]
    assert len(nuevas) == 1  # sin privacidad no se abre; con ella, una sola
    assert nuevas[0]["nombre"] == "Ana" and nuevas[0]["movil"] == "611000000"
    assert nuevas[0]["is_suscrito_newsletter"] is False
    assert store.ficha_elegida("34611000000") == 99
    assert a._cliente("34611000000") == {"id": 99}
