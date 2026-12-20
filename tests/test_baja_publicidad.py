"""BAJA por WhatsApp quita la publicidad y los textos comerciales llevan la forma de darse de baja."""

from app.nucleo import baja_publicidad as bp
from app.nucleo.marketing import PIE_BAJA, TEXTO_CUMPLE, TEXTO_RESENA, _con_baja
from app.nucleo.modelos import Clienta
from tests.test_equipo import ADMIN, entrar
from tests.test_marketing import _datos
from tests.test_nucleo import cliente_api, entorno  # noqa: F401


def test_reconoce_la_baja_y_no_confunde():
    for t in ("BAJA", "Baja.", "baja!!", "Stop", "Darme de baja", "no quiero publicidad", "No quiero recibir más mensajes"):
        assert bp.es_baja(t), t
    for t in ("Quiero dar de baja mi cita del jueves por favor, no puedo ir", "estoy de baja médica", "hola", "",
              "quiero reservar"):
        assert not bp.es_baja(t), t


def test_dar_de_baja_quita_publicidad_y_deja_nota(cliente_api):
    _, n, _ = cliente_api
    ana_id, eva_id = _datos(n)
    assert bp.dar_de_baja(n, "34600000001") == 1
    with n.sesiones() as s:
        ana = s.get(Clienta, ana_id)
        assert not ana.acepta_sms and not ana.acepta_email and "baja de la publicidad" in ana.notas
        assert "baja" not in (s.get(Clienta, eva_id).notas or "")
    assert bp.dar_de_baja(n, "699999999") == 0  # un móvil que no es de ninguna ficha no rompe nada


def test_textos_comerciales_llevan_la_baja(cliente_api):
    _, n, c = cliente_api
    assert PIE_BAJA in TEXTO_RESENA and PIE_BAJA in TEXTO_CUMPLE
    assert _con_baja("Hola {nombre}, tenemos novedades") == f"Hola {{nombre}}, tenemos novedades {PIE_BAJA}"
    assert _con_baja(f"Texto {PIE_BAJA}") == f"Texto {PIE_BAJA}"
    h = {"Authorization": "Bearer t0k3n"}
    # Un texto propio del equipo sin la baja se guarda y se sirve con ella
    r = c.put("/api/v1/marketing/ajustes", headers=h, json={"enlace_resenas": "", "texto_resena": "Gracias {nombre}", "texto_cumple": ""})
    assert r.status_code == 200, r.text
    assert PIE_BAJA in c.get("/api/v1/marketing/resenas", headers=h).json()["texto"]
    assert c.get("/api/v1/marketing/cumpleanos/proximos", headers=h).json()["texto"] == TEXTO_CUMPLE


def test_procesar_baja_responde_sin_pasar_por_la_ia(cliente_api, monkeypatch):
    from app import main
    _, n, _ = cliente_api
    ana_id, _ = _datos(n)
    enviados, guardados = [], []

    class WA:
        def enviar_texto(self, tel, texto):
            enviados.append((tel, texto))
            return {"messages": [{"id": "wamid.1"}]}

    class Asistente:
        def responder(self, *a):
            raise AssertionError("«BAJA» no debe llegar a la IA")

    class Store:
        def en_manos_humanas(self, tel):
            return False

    monkeypatch.setattr(main, "componentes", lambda: (None, Store(), WA(), Asistente()))
    monkeypatch.setattr(main, "nucleo_global", lambda: n)
    monkeypatch.setattr(main, "guardar_en_bandeja", lambda **k: guardados.append(k))
    main.procesar({"id": "m1", "tipo": "text", "texto": "BAJA", "telefono": "34600000001", "nombre": "Ana"})
    assert enviados == [("34600000001", bp.RESPUESTA_BAJA)]
    assert [g["sentido"] for g in guardados] == ["entrante", "saliente"]
    with n.sesiones() as s:
        assert not s.get(Clienta, ana_id).acepta_sms
