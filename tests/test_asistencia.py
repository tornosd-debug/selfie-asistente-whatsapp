"""Control de asistencia: fichar con hora propuesta y confirmada, tramos, correcciones con historial y permisos."""
from datetime import datetime

import pytest
from sqlalchemy import select

from app.nucleo import asistencia
from app.nucleo.modelos import Fichaje, Profesional, Usuaria
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

LUNES = "2026-12-21"
PARTIDO = {"lunes": [["09:00", "14:00"], ["16:00", "20:00"]]}


def reloj(monkeypatch, hhmm, dia=LUNES):
    h, m = hhmm.split(":")
    y, mo, d = (int(x) for x in dia.split("-"))
    monkeypatch.setattr(asistencia, "_ahora_local", lambda: datetime(y, mo, d, int(h), int(m), tzinfo=asistencia.ZONA))


def montar(c, n, rol="empleada"):
    n.sync.profesionales()
    with n.sesiones() as s:
        pid = s.scalar(select(Profesional.id).order_by(Profesional.id).limit(1))
    c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN, json={"fecha": LUNES, "tramos": PARTIDO, "semanas": 1})
    crear(c, "ana", rol=rol)
    with n.sesiones() as s:
        s.scalar(select(Usuaria).where(Usuaria.usuario == "ana")).profesional_id = pid
        s.commit()
    return pid, entrar(c, "ana")


def test_propone_la_hora_prevista_y_ella_la_confirma(cliente_api, monkeypatch):
    _, n, c = cliente_api
    pid, h = montar(c, n)
    reloj(monkeypatch, "09:07")
    hoy = c.get("/api/v1/asistencia/hoy", headers=h).json()
    assert hoy["aplica"] and hoy["debe_fichar"] and hoy["propuesta"] == "09:00" and hoy["previsto"] == PARTIDO["lunes"]
    # No ficha sola: sin confirmar no hay registro
    assert c.get(f"/api/v1/asistencia/{pid}/mes?mes=2026-12", headers=h).json()["dias"][0]["tramos"] == []
    # Futura: no
    assert c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "09:30"}).status_code == 422
    r = c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "09:05"})
    assert r.status_code == 200 and r.json()["propuesta"] == "09:00" and r.json()["entrada"] == "09:05"
    assert c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "09:06"}).status_code == 409
    hoy = c.get("/api/v1/asistencia/hoy", headers=h).json()
    assert not hoy["debe_fichar"] and hoy["abierto"]["entrada"] == "09:05"
    # Salida y segundo tramo (turno partido)
    reloj(monkeypatch, "14:02")
    assert c.post("/api/v1/asistencia/salida", headers=h, json={"hora": "09:00"}).status_code == 422
    assert c.post("/api/v1/asistencia/salida", headers=h, json={"hora": "14:00"}).status_code == 200
    assert not c.get("/api/v1/asistencia/hoy", headers=h).json()["debe_fichar"]  # descanso
    reloj(monkeypatch, "16:03")
    hoy = c.get("/api/v1/asistencia/hoy", headers=h).json()
    assert hoy["debe_fichar"] and hoy["propuesta"] == "16:00"
    assert c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "13:00"}).status_code == 422  # antes de su salida
    assert c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "16:00"}).status_code == 200
    reloj(monkeypatch, "20:01")
    c.post("/api/v1/asistencia/salida", headers=h, json={"hora": "20:00"})
    mes = c.get(f"/api/v1/asistencia/{pid}/mes?mes=2026-12", headers=h).json()
    assert mes["dias"][0]["minutos"] == 295 + 240 and len(mes["dias"][0]["tramos"]) == 2


def test_dia_libre_solo_ficha_al_cobrar_y_ausencia(cliente_api, monkeypatch):
    _, n, c = cliente_api
    pid, h = montar(c, n)
    reloj(monkeypatch, "10:00", "2026-12-22")  # martes: sin turno
    assert not c.get("/api/v1/asistencia/hoy", headers=h).json()["debe_fichar"]
    hoy = c.get("/api/v1/asistencia/hoy?motivo=cobro", headers=h).json()
    assert hoy["debe_fichar"] and hoy["propuesta"] == "10:00"
    r = c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "10:00", "origen": "cobro"})
    assert r.json()["origen"] == "cobro"
    # Vacaciones: no se fuerza el lunes
    c.post("/api/v1/ausencias", headers=ADMIN, json={"profesional_id": pid, "desde": "2026-12-28", "hasta": "2026-12-28", "tipo": "vacaciones"})
    c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN, json={"fecha": "2026-12-28", "tramos": PARTIDO, "semanas": 1})
    reloj(monkeypatch, "10:00", "2026-12-28")
    hoy = c.get("/api/v1/asistencia/hoy", headers=h).json()
    assert not hoy["debe_fichar"] and hoy["ausencia"] == "vacaciones"


def test_salida_olvidada_de_ayer_se_cierra_con_su_hora(cliente_api, monkeypatch):
    _, n, c = cliente_api
    pid, h = montar(c, n)
    reloj(monkeypatch, "16:00")
    c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "16:00"})
    reloj(monkeypatch, "09:00", "2026-12-22")
    hoy = c.get("/api/v1/asistencia/hoy", headers=h).json()
    assert len(hoy["sin_cerrar"]) == 1
    fid = hoy["sin_cerrar"][0]["id"]
    assert c.post("/api/v1/asistencia/salida", headers=h, json={"hora": "15:00", "fichaje_id": fid}).status_code == 422
    assert c.post("/api/v1/asistencia/salida", headers=h, json={"hora": "20:00", "fichaje_id": fid}).status_code == 200
    assert c.get("/api/v1/asistencia/hoy", headers=h).json()["sin_cerrar"] == []


def test_correcciones_con_motivo_historial_y_sin_borrar(cliente_api, monkeypatch):
    _, n, c = cliente_api
    pid, h = montar(c, n)
    reloj(monkeypatch, "09:05")
    f = c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "09:05"}).json()["id"]
    reloj(monkeypatch, "14:00", "2026-12-22")
    url = f"/api/v1/asistencia/fichajes/{f}"
    # La empleada no corrige ni anula
    assert c.put(url, headers=h, json={"entrada": "09:00", "salida": "14:00", "motivo": "yo"}).status_code == 403
    assert c.post(url + "/anular", headers=h, json={"motivo": "yo"}).status_code == 403
    # Sin motivo no hay corrección
    assert c.put(url, headers=ADMIN, json={"entrada": "09:00", "salida": "14:00", "motivo": ""}).status_code == 422
    assert c.put(url, headers=ADMIN, json={"entrada": "09:00", "salida": "08:00", "motivo": "mal"}).status_code == 422
    assert c.put(url, headers=ADMIN, json={"entrada": "09:00", "salida": "14:00", "motivo": "Olvidó fichar la salida"}).status_code == 200
    mes = c.get(f"/api/v1/asistencia/{pid}/mes?mes=2026-12", headers=h).json()
    dia = mes["dias"][0]
    assert dia["minutos"] == 300 and "Corregido" in dia["avisos"]
    ca = dia["tramos"][0]["cambios"]
    assert [x["accion"] for x in ca] == ["entrada", "corregir"] and ca[1]["antes"]["entrada"] == "09:05" and ca[1]["motivo"].startswith("Olvidó")
    # Añadir un tramo olvidado y anular: nada se borra
    nuevo = c.post("/api/v1/asistencia/fichajes", headers=ADMIN, json={"profesional_id": pid, "fecha": LUNES, "entrada": "16:00", "salida": "20:00", "motivo": "Móvil sin batería"}).json()
    assert nuevo["origen"] == "manual"
    assert c.post("/api/v1/asistencia/fichajes", headers=ADMIN, json={"profesional_id": pid, "fecha": "2027-01-05", "entrada": "09:00", "motivo": "futuro"}).status_code == 422
    assert c.post(f"/api/v1/asistencia/fichajes/{nuevo['id']}/anular", headers=ADMIN, json={"motivo": "Era de otro día"}).status_code == 200
    assert c.post(f"/api/v1/asistencia/fichajes/{nuevo['id']}/anular", headers=ADMIN, json={"motivo": "otra vez"}).status_code == 409
    with n.sesiones() as s:
        assert s.query(Fichaje).count() == 2 and s.get(Fichaje, nuevo["id"]).anulado
    mes = c.get(f"/api/v1/asistencia/{pid}/mes?mes=2026-12", headers=ADMIN).json()
    assert mes["dias"][0]["minutos"] == 300 and len(mes["dias"][0]["tramos"]) == 2
    inf = c.get("/api/v1/asistencia/informe?mes=2026-12", headers=ADMIN).json()
    assert next(x for x in inf["profesionales"] if x["profesional_id"] == pid)["corregidos"] == 1


def test_informe_avisos_exportar_y_permisos(cliente_api, monkeypatch):
    _, n, c = cliente_api
    pid, h = montar(c, n)
    reloj(monkeypatch, "10:00", "2026-12-23")  # lunes pasado sin fichar
    inf = c.get("/api/v1/asistencia/informe?mes=2026-12", headers=ADMIN).json()
    fila = next(x for x in inf["profesionales"] if x["profesional_id"] == pid)
    assert fila["sin_fichar"] == 1 and fila["minutos_previstos"] == 540 and fila["corregidos"] == 0
    # Entrada a las 09:00 declarada a las 11:00 reales: aviso de diferencia
    reloj(monkeypatch, "11:30", "2026-12-28")
    c.put(f"/api/v1/horarios/profesional/{pid}", headers=ADMIN, json={"fecha": "2026-12-28", "tramos": PARTIDO, "semanas": 1})
    r = c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "09:00"})
    assert r.status_code == 200
    with n.sesiones() as s:  # el instante real del servidor fue las 11:30
        f = s.get(Fichaje, r.json()["id"])
        f.registrada_entrada = datetime(2026, 12, 28, 11, 30, tzinfo=asistencia.ZONA)
        s.commit()
    m = c.get(f"/api/v1/asistencia/{pid}/mes?mes=2026-12", headers=ADMIN).json()
    assert any("Hora declarada distinta de la real" in d["avisos"] for d in m["dias"])
    csv = c.get("/api/v1/asistencia/exportar?mes=2026-12", headers=ADMIN)
    assert csv.status_code == 200 and "28/12/2026" in csv.text and "text/csv" in csv.headers["content-type"]
    # Permisos: la empleada ve lo suyo, no el informe ni el de otra
    assert c.get("/api/v1/asistencia/informe", headers=h).status_code == 403
    assert c.get("/api/v1/asistencia/exportar?mes=2026-12", headers=h).status_code == 403
    with n.sesiones() as s:
        otra = s.scalar(select(Profesional.id).where(Profesional.id != pid).limit(1))
    assert c.get(f"/api/v1/asistencia/{otra}/mes", headers=h).status_code == 403
    assert c.put(f"/api/v1/asistencia/ajuste/{pid}", headers=h, json={"registra_jornada": False}).status_code == 403


def test_quien_no_ficha_y_cuentas_sin_agenda(cliente_api, monkeypatch):
    _, n, c = cliente_api
    pid, h = montar(c, n)
    reloj(monkeypatch, "09:10")
    assert c.get("/api/v1/asistencia/hoy", headers=ADMIN).json()["aplica"] is False  # administración sin agenda
    assert c.put(f"/api/v1/asistencia/ajuste/{pid}", headers=ADMIN, json={"registra_jornada": False}).status_code == 200
    assert c.get("/api/v1/asistencia/hoy", headers=h).json()["aplica"] is False
    assert c.post("/api/v1/asistencia/entrada", headers=h, json={"hora": "09:00"}).status_code == 403
    c.put(f"/api/v1/asistencia/ajuste/{pid}", headers=ADMIN, json={"registra_jornada": True})
    assert c.get("/api/v1/asistencia/hoy", headers=h).json()["debe_fichar"]
