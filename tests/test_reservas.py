"""Reservas online (/api/reservas): sin red, con una agenda simulada."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import reservas
from app.assistant import Asistente
from app.config import Settings
from app.koibox import Servicio
from app.whatsapp import WhatsAppClient


def _lunes() -> str:
    d = date.today() + timedelta(days=2)
    while d.weekday() != 0:
        d += timedelta(days=1)
    return d.isoformat()


class AgendaFalsa:
    def __init__(self):
        self.creadas, self.clientes_nuevos = [], []
        self.fichas = [{"id": 7, "nombre": "Lucía"}]
        self.citas = []

    def servicios(self):
        return [Servicio(1, "Corte", 20.0, 30, "Peluquería"), Servicio(2, "Manicura", 15.0, 45, "Uñas")]

    def servicio(self, i):
        return next((s for s in self.servicios() if s.id == i), None)

    def horas_disponibles(self, fecha, ids, emp=None):
        todas = [{"user": 5, "hora": "10:00"}, {"user": 6, "hora": "10:00"}, {"user": 6, "hora": "11:30"},
                 {"user": 9, "hora": "12:00"}]  # 9 no es profesional visible
        return [h for h in todas if emp in (None, h["user"])]

    def clientes_por_movil(self, tel, maximo=10):
        return self.fichas

    def crear_cliente(self, **kw):
        self.clientes_nuevos.append(kw)
        return {"id": 99}

    def crear_cita(self, **kw):
        self.creadas.append(kw)
        return {"id": 1234}

    def citas_de_cliente(self, cliente_id, desde):
        return self.citas


class WaFalso:
    def __init__(self):
        self.enviados, self.falla = [], False

    def enviar_codigo(self, tel, plantilla, codigo):
        if self.falla:
            raise RuntimeError("Meta dice que no")
        self.enviados.append((tel, plantilla, codigo))


@pytest.fixture
def entorno():
    reservas._golpes.clear()
    reservas._codigos.clear()
    agenda = AgendaFalsa()
    a = Asistente.__new__(Asistente)
    a.agenda, a.fichas = agenda, None
    a.s = Settings(koibox_api_key="k", empleadas={"5": "Marga", "6": "Ana"})
    a.tz = ZoneInfo("Europe/Madrid")
    app = FastAPI()
    app.include_router(reservas.router)
    app.dependency_overrides[reservas.get_asistente] = lambda: a
    wa = WaFalso()
    app.dependency_overrides[reservas.get_whatsapp] = lambda: wa
    c = TestClient(app)
    c.wa = wa
    return c, agenda


def _con_codigo(c, tel="600 11 22 33"):
    assert c.post("/api/reservas/codigo", json={"telefono": tel}).status_code == 200
    return c.wa.enviados[-1][2]


def _datos(codigo="", **extra):
    return {"servicio_ids": [1], "fecha": _lunes(), "hora": "10:00", "nombre": "Eva", "apellido1": "Ruiz",
            "telefono": "600 11 22 33", "email": "eva@ejemplo.es", "fecha_nacimiento": "1990-05-01",
            "acepta_privacidad": True, "codigo": codigo, **extra}


def test_catalogo_y_huecos_agrupados_por_hora(entorno):
    c, _ = entorno
    cat = c.get("/api/reservas/catalogo").json()
    assert [x["nombre"] for x in cat["categorias"]] == ["Peluquería", "Uñas"]
    assert reservas._nombre_categoria("---") == reservas._nombre_categoria("") == reservas._nombre_categoria(None) == "Otros servicios"
    assert reservas._nombre_categoria(" Faciales ") == "Faciales"
    assert cat["privacidad_url"] == ""
    assert [p["nombre"] for p in cat["profesionales"]] == ["Marga", "Ana"]
    r = c.get(f"/api/reservas/huecos?servicios=1,2&fecha={_lunes()}").json()
    assert [h["hora"] for h in r["horas"]] == ["10:00", "11:30"]  # la 12:00 es de alguien que no se muestra
    assert r["horas"][0]["profesionales"] == [5, 6] and r["duracion_min"] == 75 and r["precio"] == 35.0


def test_huecos_rechaza_domingo_pasado_servicio_raro(entorno):
    c, _ = entorno
    domingo = date.today() + timedelta(days=(6 - date.today().weekday()) % 7 or 7)
    assert c.get(f"/api/reservas/huecos?servicios=1&fecha={domingo}").status_code == 400
    assert c.get("/api/reservas/huecos?servicios=1&fecha=2020-01-06").status_code == 400
    assert c.get(f"/api/reservas/huecos?servicios=99&fecha={_lunes()}").status_code == 400
    assert c.get(f"/api/reservas/huecos?servicios=a&fecha={_lunes()}").status_code == 400
    lejos = (date.today() + timedelta(days=200)).isoformat()
    assert c.get(f"/api/reservas/huecos?servicios=1&fecha={lejos}").status_code == 400


def test_reserva_ficha_nueva(entorno):
    c, ag = entorno
    r = c.post("/api/reservas/reservar", json=_datos(_con_codigo(c)))
    assert r.status_code == 201, r.text
    assert ag.clientes_nuevos[0]["origen"] == "Reserva online" and ag.clientes_nuevos[0]["telefono"] == "34600112233"
    cita = ag.creadas[0]
    assert cita["cliente_id"] == 99 and cita["empleada_id"] == 5 and cita["hora_inicio"] == "10:00"
    assert r.json()["profesional"] == "Marga" and "Cita reservada" in r.json()["mensaje"]


def test_reserva_usa_ficha_existente_con_mismo_nombre_y_profesional_elegida(entorno):
    c, ag = entorno
    r = c.post("/api/reservas/reservar", json=_datos(_con_codigo(c), nombre="Lucía", empleada_id=6))
    assert r.status_code == 201 and not ag.clientes_nuevos
    assert ag.creadas[0]["cliente_id"] == 7 and ag.creadas[0]["empleada_id"] == 6


def test_reserva_validaciones(entorno):
    c, ag = entorno
    k = _con_codigo(c)
    assert c.post("/api/reservas/reservar", json=_datos(k, acepta_privacidad=False)).status_code == 400
    assert c.post("/api/reservas/reservar", json=_datos(k, telefono="123456789")).status_code == 400
    assert c.post("/api/reservas/reservar", json=_datos(k, email="malo")).status_code == 400
    assert c.post("/api/reservas/reservar", json=_datos(k, hora="15:00")).status_code == 409
    assert c.post("/api/reservas/reservar", json=_datos(k, servicio_ids=[])).status_code == 400
    assert not ag.creadas


def test_trampa_de_robots_y_limite_de_ip(entorno):
    c, ag = entorno
    assert c.post("/api/reservas/reservar", json=_datos(web="http://spam")).status_code == 201
    assert not ag.creadas and not ag.clientes_nuevos
    for _ in range(reservas.LIMITE_IP[0]):
        c.post("/api/reservas/reservar", json=_datos(hora="15:00"))
    assert c.post("/api/reservas/reservar", json=_datos()).status_code == 429


def test_muchas_citas_futuras_pasan_a_recepcion(entorno):
    c, ag = entorno
    ag.citas = [{"id": i, "fecha": _lunes(), "hora_inicio": "10:00:00", "estado": {"nombre": "Pendiente"}} for i in range(4)]
    assert c.post("/api/reservas/reservar", json=_datos(_con_codigo(c), nombre="Lucía")).status_code == 409
    assert not ag.creadas


def test_sin_codigo_o_con_codigo_malo_no_se_reserva(entorno):
    c, ag = entorno
    assert c.post("/api/reservas/reservar", json=_datos()).status_code == 400
    k = _con_codigo(c)
    malo = "000000" if k != "000000" else "111111"
    assert c.post("/api/reservas/reservar", json=_datos(malo)).status_code == 400
    # el código es del móvil que lo pidió, no de otro
    assert c.post("/api/reservas/reservar", json=_datos(k, telefono="611 22 33 44")).status_code == 400
    assert not ag.creadas
    assert c.wa.enviados[0][:2] == ("34600112233", "codigo_verificacion")


def test_codigo_de_un_solo_uso_y_se_anula_tras_cinco_fallos(entorno):
    c, ag = entorno
    k = _con_codigo(c)
    assert c.post("/api/reservas/reservar", json=_datos(k, hora="15:00")).status_code == 409  # sigue vivo
    assert c.post("/api/reservas/reservar", json=_datos(k)).status_code == 201
    assert c.post("/api/reservas/reservar", json=_datos(k)).status_code == 400  # ya gastado
    reservas._codigos.clear()
    k = _con_codigo(c)
    malo = "000000" if k != "000000" else "111111"
    for _ in range(reservas.CODIGO_INTENTOS):
        c.post("/api/reservas/reservar", json=_datos(malo))
    assert c.post("/api/reservas/reservar", json=_datos(k)).status_code == 400


def test_limites_y_fallos_al_pedir_codigo(entorno):
    c, _ = entorno
    _con_codigo(c)
    assert c.post("/api/reservas/codigo", json={"telefono": "600112233"}).status_code == 429  # muy seguido
    reservas._codigos["34600112233"]["enviado"] -= 100
    reservas._codigos["34600112233"]["envios"] = [time.monotonic()] * reservas.CODIGO_POR_HORA
    assert c.post("/api/reservas/codigo", json={"telefono": "600112233"}).status_code == 429
    assert c.post("/api/reservas/codigo", json={"telefono": "123"}).status_code == 422
    c.wa.falla = True
    assert c.post("/api/reservas/codigo", json={"telefono": "611223344"}).status_code == 503
    assert "34611223344" not in reservas._codigos


def test_enlace_de_privacidad_solo_si_es_https(entorno, monkeypatch):
    c, _ = entorno
    monkeypatch.setenv("POLITICA_PRIVACIDAD_URL", "https://selfie-beauty.com/privacidad/")
    assert c.get("/api/reservas/catalogo").json()["privacidad_url"] == "https://selfie-beauty.com/privacidad/"
    monkeypatch.setenv("POLITICA_PRIVACIDAD_URL", "javascript:alert(1)")
    assert c.get("/api/reservas/catalogo").json()["privacidad_url"] == ""


def test_codigo_por_sms_con_respaldo_de_whatsapp(entorno, monkeypatch):
    c, _ = entorno
    sms = []
    monkeypatch.setenv("CODIGO_CANALES", "sms,whatsapp")
    monkeypatch.setenv("SMS_GATEWAY_USER", "u")
    monkeypatch.setenv("SMS_GATEWAY_PASSWORD", "p")
    monkeypatch.setattr(reservas, "enviar_sms", lambda tel, texto: sms.append((tel, texto)))
    assert c.post("/api/reservas/codigo", json={"telefono": "600112233"}).status_code == 200
    assert sms and sms[0][0] == "34600112233" and not c.wa.enviados

    def roto(tel, texto):
        raise RuntimeError("móvil apagado")
    monkeypatch.setattr(reservas, "enviar_sms", roto)
    assert c.post("/api/reservas/codigo", json={"telefono": "611223344"}).status_code == 200
    assert c.wa.enviados and c.wa.enviados[0][0] == "34611223344"  # respaldo por WhatsApp

    c.wa.falla = True
    assert c.post("/api/reservas/codigo", json={"telefono": "622334455"}).status_code == 503


def test_sms_sin_configurar_usa_whatsapp(entorno, monkeypatch):
    c, _ = entorno
    monkeypatch.setenv("CODIGO_CANALES", "sms")
    monkeypatch.delenv("SMS_GATEWAY_USER", raising=False)
    assert c.post("/api/reservas/codigo", json={"telefono": "600112233"}).status_code == 200
    assert c.wa.enviados


def test_reserva_de_reincidente_devuelve_enlace_de_pago(entorno, monkeypatch):
    from app import assistant
    from app.store import Store
    c, ag = entorno
    store = Store(":memory:")
    store.marcar_aviso_cita("falta:1:2026-12-01", "falta", "34600112233")
    app_dep = c.app.dependency_overrides[reservas.get_asistente]
    a = app_dep()
    a.store = store
    llamadas = []
    monkeypatch.setattr(assistant, "enlace_de_pago", lambda tel, importe, concepto: llamadas.append((tel, importe)) or "https://pago/x")
    r = c.post("/api/reservas/reservar", json=_datos(_con_codigo(c)))
    assert r.status_code == 201 and r.json()["pago_enlace"] == "https://pago/x" and llamadas == [("34600112233", 10.0)]
    # clienta sin avisos previos: sin enlace
    ag.creadas.clear()
    a.store = Store(":memory:")
    r = c.post("/api/reservas/reservar", json=_datos(_con_codigo(c), hora="11:30", empleada_id=6))
    assert r.status_code == 201 and r.json()["pago_enlace"] is None


def test_alta_por_la_web_sin_ficha_con_ese_movil_lleva_descuento_de_bienvenida(entorno, monkeypatch):
    c, ag = entorno
    ag.fichas = []
    marcadas = []
    monkeypatch.setattr(reservas, "marcar_alta_web", lambda n, ficha: marcadas.append(ficha) or 10)
    assert c.get("/api/reservas/catalogo").json()["bienvenida_pct"] == 10
    r = c.post("/api/reservas/reservar", json=_datos(_con_codigo(c))).json()
    assert marcadas == [{"id": 99}]
    assert r["bienvenida_pct"] == 10 and r["precio"] == 18.0 and r["precio_original"] == 20.0
    assert "10 % de bienvenida" in r["mensaje"] and r["pago_opcional_enlace"] is None  # sin TPV no hay enlace


def test_sin_descuento_si_el_movil_ya_tenia_ficha_o_ya_es_clienta(entorno, monkeypatch):
    c, ag = entorno  # el móvil ya tiene la ficha de Lucía: Eva (familiar) no estrena descuento
    monkeypatch.setattr(reservas, "marcar_alta_web", lambda n, ficha: pytest.fail("no debía marcarse"))
    r = c.post("/api/reservas/reservar", json=_datos(_con_codigo(c))).json()
    assert r["bienvenida_pct"] == 0 and r["precio"] == 20.0
