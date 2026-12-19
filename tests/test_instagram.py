"""Mensajes directos de Instagram: lectura del aviso, bandeja, contestar desde la app y ecos."""

import httpx

from app.instagram import InstagramClient, extraer_directos
from app.main import procesar_eco_instagram
from tests.test_equipo import ADMIN, crear, entrar  # noqa: F401
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures


def aviso(sender="777", recipient="999", **mensaje):
    ev = {"sender": {"id": sender}, "recipient": {"id": recipient}, "message": {"mid": "m1", **mensaje}}
    return {"object": "instagram", "entry": [{"id": "999", "messaging": [ev]}]}


def test_extraer_entrantes_y_ecos():
    entrantes, ecos = extraer_directos(aviso(text="Hola, ¿precio del láser?"))
    assert entrantes == [{"id": "m1", "igsid": "777", "tipo": "text", "texto": "Hola, ¿precio del láser?"}]
    assert ecos == []
    entrantes, ecos = extraer_directos(aviso(sender="999", recipient="777", text="Te llamamos", is_echo=True))
    assert entrantes == [] and ecos == [{"id": "m1", "igsid": "777", "texto": "Te llamamos"}]
    e, _ = extraer_directos(aviso(attachments=[{"type": "image"}]))
    assert e[0]["tipo"] == "otro" and e[0]["texto"] == "[image]"
    assert extraer_directos(aviso(text="x"), cuenta_id="123") == ([], [])  # otra cuenta
    assert extraer_directos({"object": "whatsapp_business_account", "entry": []}) == ([], [])


def test_enviar_y_responder_desde_la_app(cliente_api):
    _, n, c = cliente_api
    crear(c)
    h = entrar(c)
    n.registrar_whatsapp(telefono="ig:777", sentido="entrante", autor="clienta", texto="Hola", id_externo="m0",
                         nombre="eva.gil")
    conv = c.get("/api/v1/bandeja", headers=h).json()["conversaciones"][0]
    assert conv["canal"] == "instagram" and conv["contacto"] == "777"
    url = f"/api/v1/conversaciones/{conv['id']}/responder"
    assert c.post(url, headers=h, json={"texto": "Hola"}).status_code == 503  # Instagram sin conectar
    enviados, pausados = [], []
    n.enviar_instagram = lambda ig, txt: enviados.append((ig, txt)) or "mid.resp"
    n.pausar_asistente = pausados.append
    assert c.post(url, headers=h, json={"texto": "Te lo cuento"}).status_code == 200
    assert enviados == [("777", "Te lo cuento")] and pausados == ["ig:777"]
    assert c.get("/api/v1/yo", headers=h).json()["instagram_listo"] is True


def test_cliente_envia_con_token_de_pagina():
    vistas = []

    def h(req: httpx.Request) -> httpx.Response:
        vistas.append(req)
        return httpx.Response(200, json={"recipient_id": "777", "message_id": "mid.1"})

    ig = InstagramClient("tok", http=httpx.Client(transport=httpx.MockTransport(h)))
    assert ig.enviar_texto("777", "Hola")["message_id"] == "mid.1"
    assert vistas[0].url.path.endswith("/me/messages") and vistas[0].headers["Authorization"] == "Bearer tok"


def test_eco_de_olivia_no_pausa_pero_el_de_recepcion_si(cliente_api, monkeypatch):
    from app import main
    _, n, _ = cliente_api
    pausas = []
    store = type("S", (), {"pasar_a_humano": lambda self, k, **kw: pausas.append(k),
                           "anotar_respuesta_equipo": lambda self, k, t: True})()
    monkeypatch.setattr(main, "componentes", lambda: (None, store, None, None))
    monkeypatch.setattr(main, "nucleo_global", lambda: n)
    n.registrar_whatsapp(telefono="ig:777", sentido="saliente", autor="asistente", texto="Hola", id_externo="mid.olivia")
    procesar_eco_instagram({"id": "mid.olivia", "igsid": "777", "texto": "Hola"}, espera=0)
    assert pausas == []
    procesar_eco_instagram({"id": "mid.movil", "igsid": "777", "texto": "Escribe tú"}, espera=0)
    assert pausas == ["ig:777"] and n.mensaje_guardado("mid.movil")
