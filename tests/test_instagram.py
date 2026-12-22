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
    crear(c, rol="recepcion")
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


# --- Palabras clave en comentarios --------------------------------------------------------------------

def aviso_comentario(texto="Quiero información LÁSER!", autor="777", cuenta="999", **extra):
    valor = {"id": "c1", "text": texto, "from": {"id": autor, "username": "eva.gil"}, "media": {"id": "p1"}, **extra}
    return {"object": "instagram", "entry": [{"id": cuenta, "changes": [{"field": "comments", "value": valor}]}]}


def test_extraer_comentarios_y_coincidencia():
    from app.instagram import coincide, extraer_comentarios
    assert extraer_comentarios(aviso_comentario()) == [
        {"id": "c1", "igsid": "777", "usuario": "eva.gil", "texto": "Quiero información LÁSER!", "media_id": "p1"}]
    assert extraer_comentarios(aviso_comentario(autor="999")) == []  # el propio salón
    assert extraer_comentarios(aviso_comentario(parent_id="c0")) == []  # respuesta a otro comentario
    assert extraer_comentarios(aviso_comentario(), cuenta_id="123") == []
    assert coincide("LASER", "info LÁSER!") and coincide("laser", "LASER")
    assert not coincide("CITA", "citar") and not coincide("CITA", "solicitar")
    assert coincide("DEPILACION LASER", "depilación  láser, por favor")


class IgFalso:
    def __init__(self, falla_privado=False):
        self.publicos, self.privados, self.falla_privado = [], [], falla_privado

    def responder_comentario(self, cid, texto):
        self.publicos.append((cid, texto))

    def respuesta_privada(self, cid, texto):
        if self.falla_privado:
            raise httpx.ConnectError("sin conexión")
        self.privados.append((cid, texto))


def test_comentario_con_palabra_clave_contesta_una_sola_vez(cliente_api):
    from app.nucleo.instagram_marketing import atender_comentario, sembrar
    _, n, _ = cliente_api
    ig = IgFalso()
    c = {"id": "c1", "igsid": "777", "usuario": "eva.gil", "texto": "Info LÁSER por favor"}
    with n.sesiones() as s:
        sembrar(s)
        privado = atender_comentario(s, c, ig)
        s.commit()
        assert privado["igsid"] == "777" and "láser" in privado["texto"].lower()
        assert ig.publicos[0][0] == "c1" and ig.privados[0][0] == "c1"
        assert atender_comentario(s, c, ig) is None  # el mismo comentario no se contesta dos veces
        assert len(ig.publicos) == 1
        assert atender_comentario(s, {**c, "id": "c2", "texto": "qué bonito"}, ig) is None
        assert len(ig.publicos) == 1  # sin palabra clave: no se contesta


def test_fallo_del_privado_queda_apuntado(cliente_api):
    from app.nucleo.instagram_marketing import atender_comentario, sembrar
    from app.nucleo.modelos import ComentarioInstagram
    _, n, _ = cliente_api
    ig = IgFalso(falla_privado=True)
    with n.sesiones() as s:
        sembrar(s)
        assert atender_comentario(s, {"id": "c9", "igsid": "5", "texto": "FACIAL"}, ig) is None
        fila = s.query(ComentarioInstagram).one()
        assert fila.estado == "parcial" and "privado" in fila.detalle


def test_api_de_palabras_clave(cliente_api):
    _, n, c = cliente_api
    crear(c)
    h = ADMIN
    reglas = c.get("/api/v1/marketing/instagram/reglas", headers=h).json()["reglas"]
    assert {r["palabra"] for r in reglas} >= {"LASER", "FACIAL", "CITA"}
    nueva = c.post("/api/v1/marketing/instagram/reglas", headers=h, json={
        "palabra": "masaje", "respuesta_publica": "Te escribimos", "mensaje_privado": "Hola"})
    assert nueva.status_code == 200 and nueva.json()["palabra"] == "MASAJE"
    assert c.post("/api/v1/marketing/instagram/reglas", headers=h, json={"palabra": "Masaje"}).status_code == 409
    assert c.post("/api/v1/marketing/instagram/reglas", headers=h, json={"palabra": "a-b!"}).status_code == 422
    rid = nueva.json()["id"]
    editada = c.put(f"/api/v1/marketing/instagram/reglas/{rid}", headers=h, json={
        "palabra": "MASAJE", "respuesta_publica": "", "mensaje_privado": "Otro", "activa": False})
    assert editada.json()["activa"] is False and editada.json()["mensaje_privado"] == "Otro"
    assert c.delete(f"/api/v1/marketing/instagram/reglas/{rid}", headers=h).status_code == 200
    assert c.get("/api/v1/marketing/instagram/comentarios", headers=h).json() == {"comentarios": []}
    assert c.get("/api/v1/marketing/instagram/estadisticas", headers=h).json() == {"conectado": False}


def test_cliente_responde_comentarios_y_lee_cuenta():
    llamadas = []

    def falso(req: httpx.Request) -> httpx.Response:
        llamadas.append((req.method, req.url.path, req.content.decode()))
        if req.url.path.endswith("/media"):
            return httpx.Response(200, json={"data": [{"id": "p1", "like_count": 3}]})
        if req.method == "GET":
            return httpx.Response(200, json={"username": "selfie", "followers_count": 10})
        return httpx.Response(200, json={"id": "x"})

    ig = InstagramClient("tok", http=httpx.Client(transport=httpx.MockTransport(falso)), envio_id="999")
    ig.responder_comentario("c1", "Hola")
    ig.respuesta_privada("c1", "Privado")
    assert ig.perfil()["followers_count"] == 10 and ig.publicaciones()[0]["id"] == "p1"
    assert llamadas[0][1].endswith("/c1/replies") and "message=Hola" in llamadas[0][2]
    assert llamadas[1][1].endswith("/999/messages") and '"comment_id":"c1"' in llamadas[1][2].replace(" ", "")


def test_token_en_la_url_solo_con_graph_instagram():
    vistas = []

    def falso(req: httpx.Request) -> httpx.Response:
        vistas.append(dict(req.url.params))
        return httpx.Response(200, json={"username": "selfie"})

    http = httpx.Client(transport=httpx.MockTransport(falso))
    InstagramClient("tok", http=http, envio_id="999", host="graph.instagram.com").perfil()
    InstagramClient("tok", http=http, envio_id="999", host="graph.facebook.com").perfil()
    assert vistas[0]["access_token"] == "tok" and "access_token" not in vistas[1]


def test_comentario_contesta_aunque_nadie_haya_abierto_la_pestana(cliente_api):
    """Las palabras de partida deben existir en la base de datos sin haber abierto Marketing › Instagram."""
    from app.nucleo.instagram_marketing import atender_comentario
    _, n, _ = cliente_api
    ig = IgFalso()
    with n.sesiones() as s:
        privado = atender_comentario(s, {"id": "z1", "igsid": "9", "usuario": "ana", "texto": "LASER"}, ig)
        s.commit()
    assert privado is not None and ig.publicos[0][0] == "z1"
