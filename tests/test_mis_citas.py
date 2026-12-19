"""Mis citas (/api/clienta): entrar con código por WhatsApp, ver, cambiar y anular. Sin red."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import mis_citas, reservas
from app.assistant import Asistente
from app.config import Settings
from tests.test_reservas import AgendaFalsa, WaFalso, _lunes

TEL = "600 11 22 33"


class Agenda(AgendaFalsa):
    def __init__(self):
        super().__init__()
        self.parches = []
        self.fichas = [{"id": 7, "nombre": "Lucía", "apellido1": "Gil"}]
        pasado_manana = (date.today() + timedelta(days=5)).isoformat()
        self.citas = [
            {"id": 11, "fecha": pasado_manana, "hora_inicio": "10:00:00", "hora_fin": "10:30:00", "titulo": "Corte",
             "servicios": [{"id": 1}], "user": {"text": "Marga"}, "estado": {"nombre": "Pendiente"}, "parent": 11},
            {"id": 12, "fecha": date.today().isoformat(), "hora_inicio": (datetime.now() + timedelta(hours=1)).strftime("%H:%M:00"),
             "hora_fin": "23:59:00", "titulo": "Hoy", "servicios": [{"id": 1}], "user": {"text": "Ana"},
             "estado": {"nombre": "Pendiente"}, "parent": 12},
        ]

    def actualizar_cita(self, cita_id, cambios):
        self.parches.append((cita_id, cambios))
        return {"id": cita_id}


def _montar(cambios=True):
    reservas._golpes.clear()
    reservas._codigos.clear()
    ag = Agenda()
    a = Asistente.__new__(Asistente)
    a.agenda, a.fichas = ag, None
    a.s = Settings(koibox_api_key="k", wa_app_secret="s3cr3t", empleadas={"5": "Marga", "6": "Ana"},
                   cambios_citas=cambios, estado_anulada_id=3 if cambios else None)
    a.tz = ZoneInfo("Europe/Madrid")
    app = FastAPI()
    app.include_router(reservas.router)
    app.include_router(mis_citas.router)
    wa = WaFalso()
    app.dependency_overrides[reservas.get_asistente] = lambda: a
    app.dependency_overrides[reservas.get_whatsapp] = lambda: wa
    c = TestClient(app)
    c.wa = wa
    return c, ag


def _entrar(c, tel=TEL):
    assert c.post("/api/clienta/codigo", json={"telefono": tel}).status_code == 200
    codigo = c.wa.enviados[-1][2]
    r = c.post("/api/clienta/entrar", json={"telefono": tel, "codigo": codigo})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["pase"]}, r.json()["fichas"]


@pytest.fixture
def e():
    return _montar()


def test_entrar_y_ver_citas(e):
    c, _ = e
    h, fichas = _entrar(c)
    assert fichas == [{"id": 7, "nombre": "Lucía Gil"}]
    assert c.get("/api/clienta/fichas", headers=h).json()["fichas"] == fichas
    assert c.get("/api/clienta/fichas").status_code == 401
    r = c.get("/api/clienta/citas?ficha=7", headers=h).json()["citas"]
    assert [x["id"] for x in r] == [12, 11] or [x["id"] for x in r] == [11, 12]
    por_id = {x["id"]: x for x in r}
    assert por_id[11]["se_puede_cambiar"] and por_id[11]["duracion_min"] == 30 and por_id[11]["profesional"] == "Marga"
    assert not por_id[12]["se_puede_cambiar"] and "24 horas" in por_id[12]["motivo"]


def test_sin_pase_o_pase_falso_o_ficha_ajena(e):
    c, _ = e
    assert c.get("/api/clienta/citas?ficha=7").status_code == 401
    assert c.get("/api/clienta/citas?ficha=7", headers={"Authorization": "Bearer a.b"}).status_code == 401
    h, _ = _entrar(c)
    assert c.get("/api/clienta/citas?ficha=8", headers=h).status_code == 403
    # el pase de otro móvil no sirve para esta ficha
    c.wa.enviados.clear()
    otro = mis_citas._firmar(c.app.dependency_overrides[reservas.get_asistente](), "34699999999")
    c.app.dependency_overrides[reservas.get_asistente]().agenda.fichas = []
    assert c.get("/api/clienta/citas?ficha=7", headers={"Authorization": "Bearer " + otro}).status_code == 403


def test_codigo_no_revela_si_es_clienta(e):
    c, ag = e
    ag.fichas = []
    r = c.post("/api/clienta/codigo", json={"telefono": "611 22 33 44"})
    assert r.status_code == 200 and not c.wa.enviados
    assert c.post("/api/clienta/entrar", json={"telefono": "611 22 33 44", "codigo": "123456"}).status_code == 400


def test_pase_caducado(e, monkeypatch):
    c, _ = e
    h, _ = _entrar(c)
    ahora = mis_citas.time.time()
    monkeypatch.setattr(mis_citas.time, "time", lambda: ahora + mis_citas.PASE_VALE_S + 5)
    assert c.get("/api/clienta/citas?ficha=7", headers=h).status_code == 401


def test_anular(e):
    c, ag = e
    h, _ = _entrar(c)
    assert c.post("/api/clienta/citas/11/anular", json={"ficha": 7}, headers=h).json() == {"ok": True}
    assert ag.parches[0][0] == 11 and ag.parches[0][1]["estado"] == 3
    assert "por la clienta desde la web" in ag.parches[0][1]["observaciones"]
    assert c.post("/api/clienta/citas/12/anular", json={"ficha": 7}, headers=h).status_code == 409  # menos de 24 h
    assert c.post("/api/clienta/citas/99/anular", json={"ficha": 7}, headers=h).status_code == 404
    assert len(ag.parches) == 1


def test_cambiar(e):
    c, ag = e
    h, _ = _entrar(c)
    lunes = _lunes()
    r = c.get(f"/api/clienta/citas/11/huecos?ficha=7&fecha={lunes}", headers=h).json()
    assert [x["hora"] for x in r["horas"]] == ["10:00", "11:30"]
    r = c.post("/api/clienta/citas/11/cambiar", json={"ficha": 7, "fecha": lunes, "hora": "11:30"}, headers=h)
    assert r.status_code == 200, r.text
    cita_id, cambios = ag.parches[0]
    assert cita_id == 11 and cambios["fecha"] == lunes and cambios["hora_inicio"] == "11:30" and cambios["hora_fin"] == "12:00"
    assert cambios["user"] == 6 and r.json()["profesional"] == "Ana"
    assert c.post("/api/clienta/citas/11/cambiar", json={"ficha": 7, "fecha": lunes, "hora": "15:00"}, headers=h).status_code == 409


def test_con_cambios_apagados_todo_pasa_a_recepcion():
    c, ag = _montar(cambios=False)
    h, _ = _entrar(c)
    r = c.get("/api/clienta/citas?ficha=7", headers=h).json()["citas"]
    assert not any(x["se_puede_cambiar"] for x in r)
    assert c.post("/api/clienta/citas/11/anular", json={"ficha": 7}, headers=h).status_code == 409
    assert c.post("/api/clienta/citas/11/cambiar", json={"ficha": 7, "fecha": _lunes(), "hora": "10:00"}, headers=h).status_code == 409
    assert not ag.parches
