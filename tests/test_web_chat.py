from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import web_chat
from app.main import app

cliente = TestClient(app)


def _resp(texto="Depilar axilas cuesta 12 € en láser.", entrada=7000, salida=100, hit=0, escritura=0):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=texto)],
        usage=SimpleNamespace(input_tokens=entrada, output_tokens=salida, cache_read_input_tokens=hit,
                              cache_creation_input_tokens=escritura))


class _Falso:
    def __init__(self, resp):
        self.resp, self.llamadas = resp, []
        self.messages = SimpleNamespace(create=self._crear)

    def _crear(self, **kw):
        self.llamadas.append(kw)
        return self.resp


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    web_chat._golpes.clear()
    web_chat._gasto.update(dia="", eur=0.0)
    falso = _Falso(_resp())
    monkeypatch.setattr(web_chat, "_cliente", falso)
    monkeypatch.setattr(web_chat, "_conocimiento", ["TARIFAS: axilas 12 €"])
    return falso


def _msg(texto="¿cuánto cuesta el láser de axilas?"):
    return {"mensajes": [{"rol": "usuaria", "texto": texto}]}


def test_responde_y_suma_gasto(limpio):
    r = cliente.post("/api/web-chat", json=_msg())
    assert r.status_code == 200 and "12 €" in r.json()["respuesta"] and r.json()["tope"] is False
    assert 0 < web_chat.gastado_hoy() < 0.01
    llamada = limpio.llamadas[0]
    assert "axilas 12 €" in llamada["system"][0]["text"] and "tools" not in llamada
    assert llamada["messages"][-1]["content"].startswith("[Ahora:")


def test_tope_diario_no_llama_a_claude(limpio):
    web_chat._gasto.update(dia=web_chat._hoy(), eur=web_chat.TOPE_EUR)
    r = cliente.post("/api/web-chat", json=_msg())
    assert r.json()["tope"] is True and "954 42 48 13" in r.json()["respuesta"]
    assert limpio.llamadas == []


def test_coste_con_precios_haiku():
    # 7.700 tokens de entrada sin caché + 120 de salida ≈ 0,00083 $ → ≈ 0,00076 €
    c = web_chat.coste_eur(SimpleNamespace(input_tokens=7700, output_tokens=120, cache_read_input_tokens=0,
                                           cache_creation_input_tokens=0))
    assert c == pytest.approx((7700 * 0.10 + 120 * 0.50) / 1e6 * web_chat.EUR_POR_USD)


def test_limite_por_ip(limpio):
    for _ in range(web_chat.LIMITE_IP[0]):
        assert cliente.post("/api/web-chat", json=_msg()).status_code == 200
    assert cliente.post("/api/web-chat", json=_msg()).status_code == 429


def test_validaciones():
    assert cliente.post("/api/web-chat", json={"mensajes": []}).status_code == 422
    assert cliente.post("/api/web-chat", json=_msg("x" * 301)).status_code == 422
    ultimo_olivia = {"mensajes": [{"rol": "usuaria", "texto": "hola"}, {"rol": "olivia", "texto": "hola"}]}
    assert cliente.post("/api/web-chat", json=ultimo_olivia).status_code == 400


def test_cors_solo_para_la_web_del_centro():
    ok = cliente.options("/api/web-chat", headers={"Origin": "https://selfie-beauty.com",
                                                   "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "https://selfie-beauty.com"
    otro = cliente.options("/api/web-chat", headers={"Origin": "https://malo.example",
                                                     "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in otro.headers
