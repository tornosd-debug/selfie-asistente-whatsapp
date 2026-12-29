import httpx
import pytest

from app.whatsapp import EnviosPausados, WhatsAppClient, envio_manual


def _cliente():
    enviados = []

    def manejar(req):
        enviados.append(req)
        return httpx.Response(200, json={"messages": [{"id": "x"}]})

    return WhatsAppClient("t", "1", http=httpx.Client(transport=httpx.MockTransport(manejar))), enviados


def test_con_el_interruptor_apagado_no_sale_nada_automatico(monkeypatch):
    monkeypatch.setenv("ENVIOS_AUTOMATICOS", "no")
    wa, enviados = _cliente()
    with pytest.raises(EnviosPausados):
        wa.enviar_texto("34600000000", "hola")
    with pytest.raises(EnviosPausados):
        wa.enviar_plantilla("34600000000", "p", [])
    with pytest.raises(EnviosPausados):
        wa.enviar_opciones("34600000000", "hola", ["a"])
    assert enviados == []


def test_envio_manual_y_codigos_pasan(monkeypatch):
    monkeypatch.setenv("ENVIOS_AUTOMATICOS", "no")
    wa, enviados = _cliente()
    with envio_manual():
        wa.enviar_texto("34600000000", "hola")
    wa.enviar_codigo("34600000000", "codigo", "123456")
    assert len(enviados) == 2


def test_por_defecto_sigue_enviando(monkeypatch):
    monkeypatch.delenv("ENVIOS_AUTOMATICOS", raising=False)
    wa, enviados = _cliente()
    wa.enviar_texto("34600000000", "hola")
    assert len(enviados) == 1
