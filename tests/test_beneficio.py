from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.nucleo.modelos import Venta
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

ZONA = ZoneInfo("Europe/Madrid")
DIA = date(2026, 12, 16)  # miércoles


def _venta(n, ticket, d, total, origen="koibox_api", impuestos=None):
    total = Decimal(str(total))
    iva = Decimal(str(impuestos)) if impuestos is not None else (total * 21 / 121).quantize(Decimal("0.01"))
    with n.sesiones() as s:
        s.add(Venta(ticket=ticket, fecha=datetime.combine(d, time(11), ZONA), total=total, impuestos=iva,
                    subtotal=total - iva, origen=origen))
        s.commit()


GASTOS = {"gastos": [{"categoria": "alquiler", "concepto": "Local", "importe_mensual": 1500},
                     {"categoria": "personal", "importe_mensual": 9000},
                     {"categoria": "marketing", "importe_mensual": 300}],
          "pct_producto": 10, "pct_comisiones": 5, "dias_abiertos": [0, 1, 2, 3, 4, 5]}


def test_gastos_solo_administracion_y_por_categoria(cliente_api):
    _, n, c = cliente_api
    assert c.put("/api/v1/caja/gastos", json=GASTOS).status_code in (401, 403)
    r = c.put("/api/v1/caja/gastos", json=GASTOS, headers=ADMIN).json()
    assert [g["tipo"] for g in r["gastos"]] == ["fijo", "personal", "marketing"]
    assert r["gastos"][1]["concepto"] == "Nóminas y Seguridad Social" and r["fuente"] == "a mano"
    assert "producto" in r["categorias"] and r["dias_abiertos"] == [0, 1, 2, 3, 4, 5]
    malo = {**GASTOS, "gastos": [{"categoria": "inventada", "importe_mensual": 1}]}
    assert c.put("/api/v1/caja/gastos", json=malo, headers=ADMIN).status_code == 422


def test_beneficio_real_del_dia_y_marcha_del_mes(cliente_api):
    _, n, c = cliente_api
    c.put("/api/v1/caja/gastos", json=GASTOS, headers=ADMIN)
    _venta(n, "1", DIA, 1210)
    _venta(n, "2", DIA, 605)
    _venta(n, "OLIVIA-000001", DIA, 500, origen="olivia")  # no es ticket: no cuenta
    _venta(n, "3", date(2026, 11, 10), 20000)               # noviembre = mes normal
    r = c.get("/api/v1/caja/beneficio", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    assert r["cobrado"] == 1815.0 and r["iva"] == 315.0 and r["base"] == 1500.0 and r["tickets"] == 2
    assert r["producto"] == 150.0 and r["comisiones"] == 75.0
    claves = [x["clave"] for x in r["camino"]]
    assert claves == ["facturado", "iva", "bonos_por_servir", "bonos_servidos", "ventas_sin_iva", "material",
                      "comisiones", "equipo", "fijos", "marketing", "otros_efectivo", "queda"]
    camino = {x["clave"]: x for x in r["camino"]}
    assert camino["iva"]["importe"] == -315.0 and camino["material"]["estimado"] and not r["como_mucho"]
    assert camino["equipo"]["detalle"] == [["Nóminas y Seguridad Social", round(9000 / 25, 2)]]
    # Diciembre 2026 tiene 27 días de lunes a sábado: cada gasto mensual ÷ 26
    assert r["fijos"] == round(1500 / 25, 2) and r["personal"] == round(9000 / 25, 2)
    assert r["queda"] == round(1500 - 150 - 75 - (1500 + 9000 + 300) / 25, 2)
    m = r["mes_en_curso"]
    assert m["dias_abiertos"] == 25 and m["dia_abierto"] == 13 and m["vendido"] == 1815.0
    # Sin historia todos los días pesan 1; el 24 y el 31 (media jornada) pesan 0,5: el mes pesa 24
    assert m["prevision"] == round(1815 / 13 * 24, 2) and m["citas_que_faltan"] > 0
    # Noviembre (25 días abiertos) se escala a los 24 de diciembre para comparar
    assert m["mes_normal"] == round(20000 / 25 * 24, 2) and m["mes_normal_origen"].startswith("media de 1 mes")
    assert {"fecha": "2026-12-24", "tipo": "media", "nombre": "Nochebuena"} in m["dias_especiales"]
    assert {"fecha": "2026-12-08", "tipo": "festivo", "nombre": "Inmaculada"} in m["dias_especiales"]
    semana = c.get("/api/v1/caja/beneficio", params={"fecha": DIA.isoformat(), "vista": "semana"}, headers=ADMIN).json()
    assert semana["desde"] == "2026-12-14" and semana["fijos"] == round(1500 / 25 * 3, 2)
    # Con gasto mensual de producto, ese sustituye al porcentaje
    c.put("/api/v1/caja/gastos", json={**GASTOS, "gastos": GASTOS["gastos"] + [
        {"categoria": "producto", "importe_mensual": 2500}]}, headers=ADMIN)
    r = c.get("/api/v1/caja/beneficio", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    assert r["producto"] == 100.0
    assert c.get("/api/v1/caja/beneficio", params={"vista": "año"}, headers=ADMIN).status_code == 422


def test_beneficio_sin_configurar_no_inventa_gastos(cliente_api):
    _, n, c = cliente_api
    _venta(n, "1", DIA, 121)
    r = c.get("/api/v1/caja/beneficio", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    assert r["configurado"] is False and r["queda"] == 100.0 and r["mes_en_curso"]["mes_normal"] is None
    camino = {x["clave"]: x for x in r["camino"]}
    assert camino["fijos"]["sin_contar"] and camino["material"]["importe"] is None and r["como_mucho"]


def test_camino_bonos_y_extracciones(cliente_api):
    from app.nucleo.modelos import Cita, EstadoCita, LineaVenta, MovimientoCaja
    _, n, c = cliente_api
    with n.sesiones() as s:
        v = Venta(ticket="9", fecha=datetime.combine(DIA, time(10), ZONA), total=Decimal("242"),
                  impuestos=Decimal("42"), subtotal=Decimal("200"), origen="koibox_api")
        v.lineas = [LineaVenta(concepto="Bono 6 sesiones láser", categoria="Bonos", total=Decimal("121"),
                               impuesto_pct=Decimal("21")),
                    LineaVenta(concepto="Corte", categoria="Peluquería", total=Decimal("121"), impuesto_pct=Decimal("21"))]
        e = EstadoCita(nombre="Bonificada")
        s.add_all([v, e])
        s.flush()
        s.add(Cita(fecha=DIA, estado_id=e.id, precio=Decimal("60.50")))
        s.add(MovimientoCaja(fecha=datetime.combine(DIA, time(12), ZONA), tipo="extraccion", importe=Decimal("-12"),
                             origen="koibox"))
        s.commit()
    r = c.get("/api/v1/caja/beneficio", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    camino = {x["clave"]: x["importe"] for x in r["camino"]}
    assert camino["bonos_por_servir"] == -100.0 and camino["bonos_servidos"] == 50.0
    assert camino["ventas_sin_iva"] == 150.0 and camino["otros_efectivo"] == -12.0
    assert camino["queda"] == 138.0


def test_calendario_editable(cliente_api):
    _, n, c = cliente_api
    dias = c.get("/api/v1/caja/calendario", headers=ADMIN).json()["dias"]
    assert {"fecha": None, "mes_dia": "12-25", "tipo": "festivo", "nombre": "Navidad",
            "hora_apertura": "", "hora_cierre": ""} in dias
    assert {"fecha": None, "mes_dia": "12-24", "tipo": "media", "nombre": "Nochebuena",
            "hora_apertura": "", "hora_cierre": "15:00"} in dias
    assert any(d["fecha"] == "2027-03-01" and d["tipo"] == "festivo" for d in dias)
    assert any(d["fecha"] == "2026-04-22" for d in dias)
    nuevo = dias + [{"fecha": "2027-04-14", "mes_dia": "", "tipo": "media", "nombre": "Feria"}]
    r = c.put("/api/v1/caja/calendario", json={"dias": nuevo}, headers=ADMIN)
    assert r.status_code == 200 and len(r.json()["dias"]) == len(dias) + 1
    al_reves = {"dias": [{"fecha": "2027-04-14", "tipo": "media", "hora_apertura": "16:00", "hora_cierre": "15:00"}]}
    assert c.put("/api/v1/caja/calendario", json=al_reves, headers=ADMIN).status_code == 422
    malo = {"dias": [{"fecha": "2027-04-14", "mes_dia": "04-14", "tipo": "media"}]}
    assert c.put("/api/v1/caja/calendario", json=malo, headers=ADMIN).status_code == 422
    assert c.get("/api/v1/caja/calendario").status_code in (401, 403)


def test_un_sabado_no_pesa_como_un_martes(cliente_api):
    from datetime import timedelta
    _, n, c = cliente_api
    for k in range(4):  # noviembre: martes de 1.000 € y sábados de 500 €
        _venta(n, f"m{k}", date(2026, 11, 3) + timedelta(days=7 * k), 1000)
        _venta(n, f"s{k}", date(2026, 11, 7) + timedelta(days=7 * k), 500)
    m = c.get("/api/v1/caja/beneficio", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()["mes_en_curso"]
    assert m["pesos"]["martes"] == round(1000 / 750, 2) and m["pesos"]["sábado"] == round(500 / 750, 2)
