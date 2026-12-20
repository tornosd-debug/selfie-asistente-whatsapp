"""Cuenta de la clienta (/api/clienta): alta, perfil, descarga de datos y solicitudes de privacidad. Sin red."""

from __future__ import annotations

from app import cuenta_clienta, mis_citas, reservas
from app.nucleo.modelos import Clienta, Tarea
from tests.test_mis_citas import TEL, _entrar, _montar
from tests.test_mis_citas import _con_nucleo, entorno  # noqa: F401


def _cuenta():
    c, ag = _montar()
    c.app.include_router(cuenta_clienta.router)
    ag.cambios = []
    ag.actualizar_cliente = lambda i, cambios: ag.cambios.append((i, cambios))
    return c, ag


DATOS = {"nombre": "Eva", "apellido1": "Ruiz", "apellido2": "", "email": "eva@correo.es", "fecha_nacimiento": "1990-05-04",
         "acepta_privacidad": True}


def _alta(c, tel="611 22 33 44", **extra):
    if not c.wa.enviados:
        assert c.post("/api/clienta/codigo-alta", json={"telefono": tel}).status_code == 200
    codigo = c.wa.enviados[-1][2]
    return c.post("/api/clienta/alta", json={**DATOS, "telefono": tel, "codigo": codigo, **extra})


def test_crear_cuenta_nueva():
    c, ag = _cuenta()
    ag.fichas = []
    r = _alta(c)
    assert r.status_code == 201, r.text
    assert r.json()["pase"]
    nuevo = ag.clientes_nuevos[0]
    assert nuevo["nombre"] == "Eva" and nuevo["origen"] == "Cuenta web" and nuevo["fecha_nacimiento"] == "1990-05-04"


def test_crear_cuenta_exige_privacidad_codigo_y_datos_validos():
    c, ag = _cuenta()
    ag.fichas = []
    assert _alta(c, acepta_privacidad=False).status_code == 400
    assert _alta(c, email="no-es-correo").status_code == 400
    assert _alta(c, fecha_nacimiento="2999-01-01").status_code == 400
    r = c.post("/api/clienta/alta", json={**DATOS, "telefono": "611 22 33 44", "codigo": "000000"})
    assert r.status_code in (400, 429)
    assert ag.clientes_nuevos == []


def test_si_ya_tiene_ficha_no_se_duplica():
    c, ag = _cuenta()
    r = _alta(c, tel=TEL)
    assert r.status_code == 409 and ag.clientes_nuevos == []


def test_robot_con_campo_trampa_no_crea_nada():
    c, ag = _cuenta()
    ag.fichas = []
    assert c.post("/api/clienta/alta", json={**DATOS, "telefono": TEL, "codigo": "123456", "web": "x"}).status_code == 201
    assert ag.clientes_nuevos == []


def test_perfil_ver_editar_y_publicidad(entorno):  # noqa: F811
    c, h, n, _ = _con_nucleo(entorno)
    c.app.include_router(cuenta_clienta.router)
    ag = c.app.dependency_overrides[reservas.get_asistente]().agenda
    ag.cambios = []
    ag.actualizar_cliente = lambda i, cambios: ag.cambios.append((i, cambios))
    p = c.get("/api/clienta/perfil?ficha=7", headers=h).json()
    assert p["nombre"] == "Lucía" and p["acepta_publicidad"] is False
    cuerpo = {"ficha": 7, "nombre": "Lucía", "apellido1": "Gil", "apellido2": "Paz", "email": "l@x.es",
              "fecha_nacimiento": "1985-02-03", "acepta_publicidad": True}
    assert c.put("/api/clienta/perfil", json=cuerpo, headers=h).status_code == 200
    assert ag.cambios[0][0] == 7 and ag.cambios[0][1]["email"] == "l@x.es"
    with n.sesiones() as s:
        f = s.query(Clienta).filter_by(koibox_id=7).one()
        assert f.apellido2 == "Paz" and f.acepta_email and f.acepta_sms and "retiró" not in f.notas and "aceptó la publicidad" in f.notas
    assert c.put("/api/clienta/perfil", json={**cuerpo, "email": "mal"}, headers=h).status_code == 400
    assert c.put("/api/clienta/perfil", json={**cuerpo, "ficha": 8}, headers=h).status_code == 403
    assert c.get("/api/clienta/perfil?ficha=7").status_code == 401


def test_descargar_datos_y_solicitud_de_borrado(entorno):  # noqa: F811
    c, h, n, _ = _con_nucleo(entorno)
    c.app.include_router(cuenta_clienta.router)
    d = c.get("/api/clienta/datos?ficha=7", headers=h).json()
    assert d["ficha"]["nombre"] == "Lucía" and len(d["citas"]) == 1 and d["bonos"][0]["nombre"] == "Bono 5 sesiones"
    assert "no se envían" in d["nota"] and "informacion_clinica" not in str(d)
    assert c.get("/api/clienta/datos?ficha=7").status_code == 401
    for _ in range(2):
        r = c.post("/api/clienta/solicitud-privacidad", json={"ficha": 7, "tipo": "borrar", "comentario": "ya no vengo"}, headers=h)
        assert r.status_code == 201
    assert c.post("/api/clienta/solicitud-privacidad", json={"ficha": 7, "tipo": "otra"}, headers=h).status_code == 400
    with n.sesiones() as s:
        t = s.query(Tarea).filter(Tarea.tipo == "privacidad_borrar").all()
        assert len(t) == 1 and "ya no vengo" in t[0].titulo


def test_codigo_por_mensaje_vale_para_entrar():
    c, ag = _cuenta()
    assert reservas.es_peticion_de_codigo("Quiero entrar") and reservas.es_peticion_de_codigo(" quiero  entrar. ".replace("  ", " "))
    assert not reservas.es_peticion_de_codigo("quiero entrar a las 5")
    codigo = reservas.codigo_por_mensaje("34600112233")
    from fastapi import HTTPException
    import pytest
    with pytest.raises(HTTPException):  # otro seguido, no
        reservas.codigo_por_mensaje("34600112233")
    r = c.post("/api/clienta/entrar", json={"telefono": TEL, "codigo": codigo})
    assert r.status_code == 200 and r.json()["pase"]


def test_info_da_el_enlace_de_whatsapp():
    c, _ = _cuenta()
    assert c.get("/api/clienta/info").json()["whatsapp_enlace"].endswith("?text=Quiero%20entrar")
