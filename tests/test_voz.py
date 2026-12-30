"""Llamadas por voz (Retell): modo voz del asistente, websocket y aviso de fin. Sin red."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import voz
from app.assistant import Asistente, _para_voz
from app.main import app
from app.nucleo.modelos import Mensaje, Tarea
from app.nucleo.nucleo import nucleo_global
from tests.test_asistente import FECHA, FakeClaude, entorno, herramienta, resp, texto  # noqa: F401

FICHA_VACIA = {"nombre": "", "apellido1": "", "apellido2": "", "email": "", "fecha_nacimiento": "", "sexo": ""}


def test_para_voz_limpia_emojis_y_markdown():
    assert _para_voz("✅ *Listo*\n\nTe esperamos 😊") == "Listo Te esperamos"
    assert _para_voz("🙂") == "¿Me lo repites, por favor?"


def test_voz_reserva_detalle_por_whatsapp_y_frase_corta(entorno):
    fk, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("ver_huecos", {"servicio_ids": [1], "fecha": FECHA, "empleada_id": None}), stop="tool_use"),
        resp(texto("Tengo a las diez o a las once y media. ¿Cuál?")),
        resp(herramienta("reservar_cita", {"servicio_ids": [1], "fecha": FECHA, "hora": "11:30", "empleada_id": 5,
                                           "ficha_nueva": FICHA_VACIA, "confirmado_por_clienta": True}),
             stop="tool_use"),
        resp(texto("Hecho, mañana a las once y media. Te llega el detalle por WhatsApp. 😊")),
    ])
    enviados = []
    a = Asistente(settings, koibox, store, claude=claude)
    a.enviar_texto = lambda tel, t: enviados.append((tel, t))
    a._ventana_whatsapp_abierta = lambda tel: True
    dicho, pasada = a.responder_voz("c1", "34600111222", "Quiero láser de piernas mañana")
    assert dicho == "Tengo a las diez o a las once y media. ¿Cuál?" and not pasada
    dicho, pasada = a.responder_voz("c1", "34600111222", "A las once y media")
    assert dicho == "Hecho, mañana a las once y media. Te llega el detalle por WhatsApp." and not pasada
    assert len(enviados) == 1 and enviados[0][0] == "34600111222" and "Cita reservada" in enviados[0][1]
    assert fk.citas_creadas
    # la conversación de voz no toca el historial del WhatsApp y se suelta al colgar
    assert store.historial("34600111222") == []
    assert "c1" in a._voz
    a.cerrar_voz("c1")
    assert "c1" not in a._voz


def test_voz_sin_botones_y_marca_la_nota(entorno):
    _, koibox, settings, store = entorno
    herramientas = []
    claude = FakeClaude([resp(texto("Dime."))])
    original = claude.messages.create

    def espia(**kw):
        herramientas.append([h["name"] for h in kw["tools"]])
        return original(**kw)

    claude.messages.create = espia
    a = Asistente(settings, koibox, store, claude=claude)
    a.responder_voz("c2", "34600111222", "Hola")
    assert "ofrecer_opciones" not in herramientas[0]
    assert "LLAMADA de teléfono" in str(claude.llamadas[0])


def test_voz_pasar_a_persona_se_nota(entorno):
    _, koibox, settings, store = entorno
    claude = FakeClaude([
        resp(herramienta("pasar_a_persona", {"motivo": "Quiere que la llamen mañana por la tarde"}), stop="tool_use"),
        resp(texto("Anotado, te llaman en cuanto puedan.")),
    ])
    avisos = []
    a = Asistente(settings, koibox, store, claude=claude, avisar_equipo=lambda t, m: avisos.append((t, m)))
    dicho, pasada = a.responder_voz("c3", "34600111222", "Que me llamen mañana por la tarde")
    assert pasada and avisos and "mañana por la tarde" in avisos[0][1]


def test_ultima_frase_une_lo_dicho_tras_el_agente():
    tr = [{"role": "agent", "content": "Selfie Beauty, dime."}, {"role": "user", "content": "Hola, quería"},
          {"role": "user", "content": "una cita"}]
    assert voz.ultima_frase(tr) == "Hola, quería una cita"
    assert voz.ultima_frase([{"role": "agent", "content": "Hola"}]) == ""


def test_telefono_de():
    assert voz.telefono_de("+34600111222") == "34600111222"
    assert voz.telefono_de("600 11 12 22") == "34600111222"
    assert voz.telefono_de("anonymous") == "" and voz.telefono_de(None) == ""


@pytest.fixture
def ws(monkeypatch):
    monkeypatch.setenv("RETELL_WS_TOKEN", "secreto-largo")
    voz._llamadas.clear()
    llamadas = []

    def falso(call_id, telefono, texto_):
        llamadas.append((call_id, telefono, texto_))
        return ("Tengo a las diez.", "recado" in texto_)

    monkeypatch.setattr(voz, "_responder", falso)

    class Cerrable:
        def cerrar_voz(self, _, __=""):
            pass

        def pila_de(self, telefono):
            return "Lucía" if telefono == "34600111222" else ""

    monkeypatch.setattr(voz, "_asistente", lambda: Cerrable())
    return llamadas


def test_websocket_rechaza_token_malo(ws):
    with TestClient(app) as c:
        with pytest.raises(Exception):
            with c.websocket_connect("/api/v1/voz/llm/otro/abc"):
                pass


def test_websocket_turno_completo(ws):
    with TestClient(app) as c, c.websocket_connect("/api/v1/voz/llm/secreto-largo/abc") as s:
        assert s.receive_json()["response_type"] == "config"
        s.send_json({"interaction_type": "call_details", "call": {"from_number": "+34600111222"}})
        saludo = s.receive_json()
        assert saludo["content"] == "Selfie Beauty. Hola, Lucía. " + voz.AVISO + " Dime." and saludo["response_id"] == 0
        s.send_json({"interaction_type": "response_required", "response_id": 1,
                     "transcript": [{"role": "agent", "content": "Selfie Beauty. Hola, Lucía. " + voz.AVISO + " Dime."},
                                    {"role": "user", "content": "Quiero una cita"}]})
        r = s.receive_json()
        assert r == {"response_type": "response", "response_id": 1, "content": "Tengo a las diez.",
                     "content_complete": True}
        s.send_json({"interaction_type": "reminder_required", "response_id": 2, "transcript": []})
        assert s.receive_json()["content"] == voz.REMINDER
    assert ws == [("abc", "34600111222", "Quiero una cita")]


def test_momentito_si_tarda(ws, monkeypatch):
    import time as _t

    def lento(call_id, telefono, texto_):
        _t.sleep(0.4)
        return ("Tengo a las diez.", False)

    monkeypatch.setattr(voz, "_responder", lento)
    monkeypatch.setattr(voz, "ESPERA_MOMENTITO", 0.1)
    with TestClient(app) as c, c.websocket_connect("/api/v1/voz/llm/secreto-largo/lento") as s:
        s.receive_json()
        s.send_json({"interaction_type": "call_details", "call": {"from_number": "anonymous"}})
        s.receive_json()
        s.send_json({"interaction_type": "response_required", "response_id": 1,
                     "transcript": [{"role": "user", "content": "Una cita"}]})
        a, b = s.receive_json(), s.receive_json()
        assert a["content"].startswith("Un momentito") and a["content_complete"] is False
        assert b["content"] == "Tengo a las diez." and b["content_complete"] is True and b["response_id"] == 1


def test_saludo_corto_si_no_se_sabe_quien_es(ws):
    with TestClient(app) as c, c.websocket_connect("/api/v1/voz/llm/secreto-largo/def") as s:
        s.receive_json()
        s.send_json({"interaction_type": "call_details", "call": {"from_number": "anonymous"}})
        assert s.receive_json()["content"] == voz.SALUDO


def test_servicios_ultima_vez_con_profesional_habitual(entorno):
    _, koibox, settings, store = entorno

    class Fichas:
        def fichas_de_telefono(self, tel):
            return {"elegida": 7, "fichas": [{"koibox_id": 7, "nombre": "Lucía", "nombre_pila": "Lucía"}]}

        def ultimos_servicios(self, kid):
            return {"fecha": "2026-12-01", "servicios": [{"id": 1, "nombre": "Láser"}],
                    "profesional": {"id": 5, "nombre": "Marga"}}

    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=Fichas())
    r = a._servicios_ultima_vez("34600111222")
    assert r["profesional_habitual"] == {"id": 5, "nombre": "Marga"} and "lo de siempre" in r["nota"]
    assert a.pila_de("34600111222") == "Lucía"


def test_evento_guarda_transcripcion_y_tarea_si_dejo_recado(ws):
    voz._llamadas["z9"] = {"telefono": "34611222333", "pasada": True}
    call = {"call_id": "z9", "from_number": "+34611222333", "start_timestamp": 1_800_000_000_000,
            "end_timestamp": 1_800_000_042_000, "recording_url": "https://r.example/a.wav",
            "transcript_object": [{"role": "agent", "content": "Selfie Beauty, dime."},
                                  {"role": "user", "content": "Que me llamen mañana"}]}
    with TestClient(app) as c:
        assert c.post("/api/v1/voz/evento/mal", json={"event": "call_ended", "call": call}).status_code == 401
        r = c.post("/api/v1/voz/evento/secreto-largo", json={"event": "call_ended", "call": call})
        assert r.json() == {"ok": True}
        # repetido: no duplica
        c.post("/api/v1/voz/evento/secreto-largo", json={"event": "call_ended", "call": call})
        n = nucleo_global()
        with n.sesiones() as s:
            msgs = s.scalars(select(Mensaje).where(Mensaje.id_externo == "retell:z9")).all()
            tareas = s.scalars(select(Tarea).where(Tarea.tipo == "devolver_llamada")).all()
        assert len(msgs) == 1 and "42 s" in msgs[0].texto and "Clienta: Que me llamen mañana" in msgs[0].texto
        assert any("+34611222333" in t.titulo for t in tareas)


def test_purgar_audios_llamadas_quita_enlace_viejo():
    from datetime import timedelta
    from app.nucleo.comunicacion import purgar_audios_llamadas, registrar_mensaje
    from app.nucleo.modelos import Mensaje, ahora
    from app.nucleo.nucleo import Nucleo
    n = Nucleo("sqlite://")
    with n.sesiones() as s:
        viejo = registrar_mensaje(s, canal="telefono", contacto="34600000001", sentido="entrante", autor="sistema",
                                  texto="Llamada atendida por OlivIA (20 s) · Audio: https://x.test/a.wav\nhola",
                                  id_externo="retell:a", cuando=ahora() - timedelta(days=31))
        nuevo = registrar_mensaje(s, canal="telefono", contacto="34600000002", sentido="entrante", autor="sistema",
                                  texto="Llamada atendida por OlivIA (20 s) · Audio: https://x.test/b.wav\nhola",
                                  id_externo="retell:b", cuando=ahora())
        s.commit()
        assert purgar_audios_llamadas(s) == 1
        s.commit()
        assert "https://" not in s.get(Mensaje, viejo.id).texto and "hola" in s.get(Mensaje, viejo.id).texto
        assert "https://x.test/b.wav" in s.get(Mensaje, nuevo.id).texto


def test_confirmacion_de_llamada_usa_plantilla_si_el_texto_libre_falla(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    plantillas = []

    def rechaza(tel, t):
        raise RuntimeError("131047 fuera de la ventana de 24 h")

    a.enviar_texto = rechaza
    a._ventana_whatsapp_abierta = lambda tel: True  # ventana abierta pero Meta rechaza: plantilla igualmente
    a.enviar_plantilla = lambda tel, nombre, params: plantillas.append((tel, nombre, params))
    a._confirmar_por_whatsapp("34600111222", "✅ *Cita reservada*\n\n📅 *Fecha*: martes, *11:30*\n✂ *Servicios*: Láser\n\n¡Te esperamos! 😊")
    assert len(plantillas) == 1
    tel, nombre, params = plantillas[0]
    assert nombre == "confirmacion_llamada" and "\n" not in params[1]
    assert "Cita reservada" in params[1] and "11:30" in params[1] and "Te esperamos" not in params[1]


def test_despedida_con_marca_fin_cuelga(ws, monkeypatch):
    monkeypatch.setattr(voz, "_responder", lambda c, t, x: ("Perfecto, hasta luego. [FIN]", False))
    with TestClient(app) as c, c.websocket_connect("/api/v1/voz/llm/secreto-largo/fin") as s:
        s.receive_json()
        s.send_json({"interaction_type": "call_details", "call": {"from_number": "anonymous"}})
        s.receive_json()
        s.send_json({"interaction_type": "response_required", "response_id": 1,
                     "transcript": [{"role": "user", "content": "No, nada más"}]})
        r = s.receive_json()
        assert r["content"] == "Perfecto, hasta luego." and r["end_call"] is True


def test_confirmacion_de_llamada_va_directa_con_plantilla_si_ventana_cerrada(entorno):
    _, koibox, settings, store = entorno
    a = Asistente(settings, koibox, store, claude=FakeClaude([]))
    textos, plantillas = [], []
    a.enviar_texto = lambda tel, t: textos.append(t)
    a._ventana_whatsapp_abierta = lambda tel: False
    a.enviar_plantilla = lambda tel, nombre, params: plantillas.append(nombre)
    a._confirmar_por_whatsapp("34600111222", "✅ *Cita reservada*\n\n📅 *Fecha*: martes\n\n¡Te esperamos! 😊")
    assert textos == [] and plantillas == ["confirmacion_llamada"]


def test_al_colgar_sin_ficha_manda_whatsapp_para_dejar_datos(entorno):
    _, koibox, settings, store = entorno

    class SinFicha:
        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": []}

    class ConFicha:
        def fichas_de_telefono(self, tel):
            return {"elegida": None, "fichas": [{"koibox_id": 7, "nombre": "Lucía"}]}

    enviados, plantillas = [], []
    a = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=SinFicha())
    a.enviar_texto = lambda tel, t: enviados.append((tel, t))
    a.enviar_plantilla = lambda tel, p, ps: plantillas.append((tel, p, ps))
    a._guardar_saliente = lambda *x: None
    a._ventana_whatsapp_abierta = lambda tel: True
    a._voz["c1"] = [{"role": "user", "content": "hola"}]
    a.cerrar_voz("c1", "34600111222")
    assert len(enviados) == 1 and "contéstame por aquí" in enviados[0][1]
    # una sola vez por número, y sin ventana abierta va con la plantilla de reapertura
    a._voz["c2"] = [{"role": "user", "content": "hola"}]
    a.cerrar_voz("c2", "34600111222")
    assert len(enviados) == 1
    a._ventana_whatsapp_abierta = lambda tel: False
    a._voz["c3"] = [{"role": "user", "content": "hola"}]
    a.cerrar_voz("c3", "34600333444")
    assert plantillas == [("34600333444", "reabrir_conversacion", ["de nuevo"])]
    # con ficha, no manda nada
    b = Asistente(settings, koibox, store, claude=FakeClaude([]), fichas=ConFicha())
    b.enviar_texto = lambda tel, t: enviados.append((tel, t))
    b._voz["c4"] = [{"role": "user", "content": "hola"}]
    b.cerrar_voz("c4", "34600555666")
    assert len(enviados) == 1


def test_voz_apagada_o_vip_no_atiende(ws, monkeypatch):
    for modo in ("apagada", "vip"):
        monkeypatch.setattr(voz, "modo_de", lambda tel, m=modo: m)
        with TestClient(app) as c, c.websocket_connect("/api/v1/voz/llm/secreto-largo/zzz") as s:
            assert s.receive_json()["response_type"] == "config"
            s.send_json({"interaction_type": "call_details", "call": {"from_number": "+34600111222"}})
            r = s.receive_json()
            assert r["content"] == voz.SIN_VOZ and r["end_call"] is True
    assert ws == []
