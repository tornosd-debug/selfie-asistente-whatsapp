from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.nucleo.modelos import BonoVendido, Cita, Clienta, EstadoCita, LineaVenta, Venta
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401

ZONA = ZoneInfo("Europe/Madrid")


def _momento(d: date) -> datetime:
    return datetime.combine(d, time(11), ZONA)


def _sembrar(n):
    hoy = date.today()
    with n.sesiones() as s:
        hecha = EstadoCita(nombre="Realizada")
        perdida_estado = EstadoCita(nombre="Perdida")
        eva = Clienta(nombre="Eva", apellido1="García", apellido2="Ruiz", movil="600111222",
                      movil_normalizado="34600111222", email="eva@x.es", fecha_nacimiento=date(1990, 3, 7),
                      acepta_rgpd=True, dni_cifrado="secreto", informacion_clinica_cifrada="secreto")
        ana = Clienta(nombre="Ana", apellido1="López", movil="611000000", movil_normalizado="34611000000")
        baja = Clienta(nombre="Baja", activa=False)
        s.add_all([hecha, perdida_estado, eva, ana, baja])
        s.flush()
        # Eva: dos tickets hace un año → perdida; Ana: un ticket hoy → nueva
        s.add_all([
            Venta(ticket="T1", fecha=_momento(hoy - timedelta(days=400)), clienta_id=eva.id, total=Decimal("50"),
                  lineas=[LineaVenta(concepto="Champú reparador", total=Decimal("50"))]),
            Venta(ticket="T2", fecha=_momento(hoy - timedelta(days=300)), clienta_id=eva.id, total=Decimal("30"),
                  deuda=Decimal("5"), origen="koibox_json",
                  lineas=[LineaVenta(concepto="Láser axilas", total=Decimal("30"))]),
            Venta(ticket="T3", fecha=_momento(hoy), clienta_id=ana.id, total=Decimal("20"),
                  lineas=[LineaVenta(concepto="Manicura", total=Decimal("20"))]),
            BonoVendido(clienta_id=ana.id, nombre="Bono 5 sesiones", caducidad=hoy + timedelta(days=30)),
            Cita(fecha=hoy - timedelta(days=400), hora_inicio=time(10), clienta_id=eva.id, estado=hecha),
            Cita(fecha=hoy - timedelta(days=300), hora_inicio=time(10), clienta_id=eva.id, estado=hecha),
            Cita(fecha=hoy - timedelta(days=200), hora_inicio=time(10), clienta_id=eva.id, estado=perdida_estado),
        ])
        s.commit()
        return eva.id, ana.id


def _nombres(c, filtros=""):
    r = c.get(f"/api/v1/clientas-lista?orden=nombre{filtros}", headers=ADMIN)
    assert r.status_code == 200, r.text
    return [x["nombre"] for x in r.json()["clientas"]]


def test_listado_y_filtros(cliente_api):
    _, n, c = cliente_api
    _sembrar(n)
    r = c.get("/api/v1/clientas-lista", headers=ADMIN).json()
    assert r["total"] == 2 and r["por_pagina"] == 50  # la inactiva no sale por defecto
    eva = next(x for x in r["clientas"] if x["nombre"] == "Eva")
    assert eva["ingresos"] == 80.0 and eva["tickets"] == 2
    assert eva["deuda"] == 5.0 and next(x for x in r["clientas"] if x["nombre"] == "Ana")["deuda"] == 0
    assert "dni" not in str(r).lower() and "secreto" not in str(r) and "clinica" not in str(r).lower()
    assert _nombres(c, "&activa=no") == ["Baja"]
    assert _nombres(c, "&q=eva garcía") == ["Eva"]
    assert _nombres(c, "&telefono=611") == ["Ana"]
    assert _nombres(c, "&importe_min=50") == ["Eva"]
    assert _nombres(c, "&producto=champú") == ["Eva"]
    assert _nombres(c, "&bonos_activos=si") == ["Ana"]
    assert _nombres(c, "&perdida=si") == ["Eva"]
    assert _nombres(c, "&nueva=si") == ["Ana"]
    assert _nombres(c, "&mes_cumple=3&dia_cumple=7") == ["Eva"]
    assert _nombres(c, "&con_email=si") == ["Eva"]
    assert _nombres(c, "&rgpd=no") == ["Ana"]
    assert _nombres(c, "&consentimientos=si") == []
    assert c.get("/api/v1/clientas-lista?pagina=2", headers=ADMIN).json()["clientas"] == []
    assert c.get("/api/v1/clientas-lista").status_code == 401


def test_exportar_solo_admin(cliente_api):
    _, n, c = cliente_api
    _sembrar(n)
    crear(c, "ana")
    assert c.get("/api/v1/clientas-lista/exportar", headers=entrar(c, "ana")).status_code == 403
    r = c.get("/api/v1/clientas-lista/exportar", headers=ADMIN)
    assert r.status_code == 200 and "Eva;García" in r.text and "secreto" not in r.text and "DNI" not in r.text


def test_resumen_citas_y_ventas_de_la_ficha(cliente_api):
    _, n, c = cliente_api
    eva, _ = _sembrar(n)
    r = c.get(f"/api/v1/clientas/{eva}/resumen", headers=ADMIN).json()
    assert r["ventas"] == 80.0 and r["deuda"] == 5.0 and r["citas"] == 3 and r["frecuencia_dias"] == 100
    assert {"estado": "Realizada", "n": 2} in r["citas_por_estado"]
    citas = c.get(f"/api/v1/clientas/{eva}/citas", headers=ADMIN).json()
    assert citas["total"] == 3 and citas["citas"][0]["estado"] == "Perdida"
    desde = (date.today() - timedelta(days=350)).isoformat()
    assert c.get(f"/api/v1/clientas/{eva}/citas?desde={desde}", headers=ADMIN).json()["total"] == 2
    ventas = c.get(f"/api/v1/clientas/{eva}/ventas", headers=ADMIN).json()
    assert ventas["total"] == 2 and ventas["ventas"][0]["importes_estimados"] is True
    assert ventas["ventas"][1]["lineas"][0]["concepto"] == "Champú reparador"
    assert c.get("/api/v1/clientas/99999/resumen", headers=ADMIN).status_code == 404


def test_foto_del_perfil(cliente_api):
    from app.nucleo.modelos import Profesional, Usuaria
    _, n, c = cliente_api
    with n.sesiones() as s:
        marga, laura = Profesional(nombre="Marga"), Profesional(nombre="Laura")
        s.add_all([marga, laura])
        s.commit()
        ids = marga.id, laura.id
    u = crear(c, "marga")
    with n.sesiones() as s:
        s.get(Usuaria, u["id"]).profesional_id = ids[0]
        s.commit()
    ella = entrar(c, "marga")
    assert c.get("/api/v1/yo", headers=ella).json()["profesional_id"] == ids[0]
    foto = "data:image/jpeg;base64,AAAA"
    assert c.put(f"/api/v1/profesionales/{ids[0]}/foto", json={"foto": foto}, headers=ella).status_code == 200
    assert c.put(f"/api/v1/profesionales/{ids[1]}/foto", json={"foto": foto}, headers=ella).status_code == 403
    assert c.put(f"/api/v1/profesionales/{ids[1]}/foto", json={"foto": "javascript:x"}, headers=ADMIN).status_code == 400
    fotos = {p["nombre"]: p["foto"] for p in c.get("/api/v1/profesionales", headers=ADMIN).json()}
    assert fotos == {"Marga": foto, "Laura": ""}


def test_ordenar_por_columnas_y_codigo(cliente_api):
    _, n, c = cliente_api
    _sembrar(n)
    with n.sesiones() as s:
        for cl in s.query(Clienta):
            cl.codigo = {"Eva": "10", "Ana": "9"}.get(cl.nombre, "")
        s.commit()
    assert _nombres(c, "&sentido=desc") == ["Eva", "Ana"]
    r = c.get("/api/v1/clientas-lista?orden=codigo&sentido=asc", headers=ADMIN).json()["clientas"]
    assert [x["codigo"] for x in r] == ["9", "10"]  # de menor a mayor, no como texto
    assert [x["nombre"] for x in c.get("/api/v1/clientas-lista?orden=ingresos&sentido=desc", headers=ADMIN)
            .json()["clientas"]] == ["Eva", "Ana"]
    assert _nombres(c, "&q=9") == ["Ana"]
    assert "Código" in c.get("/api/v1/clientas-lista/exportar", headers=ADMIN).text


def test_codigo_desde_koibox(cliente_api):
    k, n, c = cliente_api
    with n.sesiones() as s:
        fila = n.sync.guardar_clienta(s, {"value": 77, "text": "Rosa", "code": 2143, "manual_code": None}, completa=False)
        assert fila.codigo == "2143"


def test_clienta_nueva_menos_de_3_meses(cliente_api):
    _, n, c = cliente_api
    eva, ana = _sembrar(n)
    hoy = date.today()
    with n.sesiones() as s:
        s.get(Clienta, eva).fecha_alta = (hoy - timedelta(days=400)).isoformat()
        s.get(Clienta, ana).fecha_alta = (hoy - timedelta(days=20)).strftime("%d/%m/%Y")
        s.add(Cita(fecha=hoy, hora_inicio=time(9), clienta_id=ana))
        s.commit()
    filas = {x["nombre"]: x["nueva"] for x in c.get("/api/v1/clientas-lista", headers=ADMIN).json()["clientas"]}
    assert filas == {"Eva": False, "Ana": True}
    citas = c.get(f"/api/v1/clientas/{ana}/citas", headers=ADMIN).json()["citas"]
    assert citas[0]["clienta_nueva"] is True
    assert c.get(f"/api/v1/clientas/{ana}", headers=ADMIN).json()["clienta"]["nueva"] is True


def test_activos_segun_regla_de_david(cliente_api):
    _, n, c = cliente_api
    _sembrar(n)
    with n.sesiones() as s:
        s.add_all([
            Clienta(nombre="SinFecha"),  # sin última visita → no activa
            Clienta(nombre="Vieja", fecha_ultima_cita="2022-05-01", importe_ventas=Decimal("80")),  # ≤2023 y <100 €
            Clienta(nombre="ViejaGasta", fecha_ultima_cita="2022-05-01", importe_ventas=Decimal("250")),  # ≤2023 pero ≥100 €
            Clienta(nombre="Reciente", fecha_ultima_cita="2025-02-01", importe_ventas=Decimal("10")),
        ])
        s.commit()
    assert _nombres(c, "&activa=si") == ["Ana", "Eva", "Reciente", "ViejaGasta"]
    assert _nombres(c, "&activa=no") == ["Baja", "SinFecha", "Vieja"]
    assert len(_nombres(c, "&activa=todas")) == 7
    filas = c.get("/api/v1/clientas-lista?orden=nombre&activa=todas", headers=ADMIN).json()["clientas"]
    assert {x["nombre"]: x["activa"] for x in filas}["Vieja"] is False


def test_ficha_anonima_no_cuenta_como_clienta(cliente_api):
    _, n, c = cliente_api
    reciente = date.today().isoformat()
    with n.sesiones() as s:
        s.add(Clienta(nombre="Eva", apellido1="Ruiz", fecha_ultima_cita=reciente))
        s.commit()
    a = c.get("/api/v1/clientas/anonima", headers=ADMIN).json()
    assert a["nombre"] == "Anónimo"
    assert c.get("/api/v1/clientas/anonima", headers=ADMIN).json()["id"] == a["id"]  # siempre la misma ficha
    # No sale en búsquedas, ni entre las activas ni entre las no activas
    assert [x["id"] for x in c.get("/api/v1/clientas?q=An%C3%B3nimo", headers=ADMIN).json()] == []
    assert [x["id"] for x in c.get("/api/v1/clientas?q=An%C3%B3nimo&no_activas=true", headers=ADMIN).json()] == []
    with n.sesiones() as s:
        assert s.get(Clienta, a["id"]).es_anonima is True
