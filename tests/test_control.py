from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.nucleo.modelos import FacturaProveedor, MovimientoBanco, MovimientoCaja, MovimientoReserva, Venta
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

ZONA = ZoneInfo("Europe/Madrid")
DIA = date(2026, 12, 16)


def _datos(n):
    with n.sesiones() as s:
        s.add(Venta(ticket="1", fecha=datetime.combine(DIA, time(11), ZONA), total=Decimal("1210"), impuestos=Decimal("210"),
                    subtotal=Decimal("1000"), origen="koibox_api"))
        s.add(Venta(ticket="O-1", fecha=datetime.combine(DIA, time(12), ZONA), total=Decimal("500"), origen="olivia"))
        s.add(FacturaProveedor(estado="confirmada", proveedor="Luz", numero="1", fecha=date(2026, 12, 3), categoria="suministros",
                               base=Decimal("100"), iva_importe=Decimal("21"), total=Decimal("121")))
        s.add(FacturaProveedor(estado="borrador", proveedor="X", fecha=date(2026, 12, 4), categoria="otros", base=Decimal("50")))
        s.add(MovimientoCaja(fecha=datetime.combine(DIA, time(10), ZONA), tipo="extraccion", importe=Decimal("-30"), origen="olivia-ticket"))
        s.add(MovimientoReserva(fecha=DIA, tipo="extraccion", motivo="pago", importe=Decimal("20")))
        s.add(MovimientoReserva(fecha=DIA, tipo="extraccion", motivo="adelanto", importe=Decimal("200")))
        s.add(MovimientoBanco(fecha=DIA, concepto="Cargo", importe=Decimal("-80"), huella="h1", estado="pendiente"))
        s.commit()


def test_control_junta_ingresos_gastos_iva_y_pendientes(cliente_api):
    _, n, c = cliente_api
    c.put("/api/v1/caja/gastos", headers=ADMIN, json={"gastos": [
        {"categoria": "alquiler", "importe_mensual": 500}, {"categoria": "suministros", "importe_mensual": 999}],
        "pct_producto": 0, "pct_comisiones": 10, "dias_abiertos": [0, 1, 2, 3, 4, 5]})
    _datos(n)
    r = c.get("/api/v1/control", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    assert r["desde"] == "2026-12-01" and r["hasta"] == "2026-12-31"
    assert r["ingresos"] == 1000.0 and r["cobrado"] == 1210.0 and r["tickets"] == 1  # la venta de OlivIA no cuenta
    g = {x["clave"]: x for x in r["gastos"]}
    # suministros: la factura sustituye a la cifra a mano; alquiler: cifra a mano; comisiones 10 %; efectivo = 30 + 20 (sin adelantos)
    assert g["suministros"]["importe"] == 100.0 and g["suministros"]["origen"] == "facturas"
    assert g["alquiler"]["importe"] == 500.0 and g["alquiler"]["origen"] == "estimado"
    assert g["comisiones"]["importe"] == 100.0 and g["efectivo"]["importe"] == 50.0
    assert r["gastos_total"] == 750.0 and r["resultado"] == 250.0 and r["margen"] == 25.0
    assert r["iva"] == {"repercutido": 210.0, "soportado": 21.0, "a_pagar": 189.0}
    claves = {t["clave"] for t in r["para_ordenar"]}
    assert {"borradores", "banco", "estimadas", "adelantos", "cif"} <= claves
    assert len(r["serie"]) == 12 and r["serie"][-1]["mes"] == "2026-12" and r["serie"][-1]["resultado"] == 250.0
    t = c.get("/api/v1/control", params={"fecha": DIA.isoformat(), "vista": "trimestre"}, headers=ADMIN).json()
    assert t["desde"] == "2026-10-01" and t["hasta"] == "2026-12-31"
    a = c.get("/api/v1/control", params={"fecha": DIA.isoformat(), "vista": "año"}, headers=ADMIN).json()
    assert a["desde"] == "2026-01-01" and a["ingresos"] == 1000.0
    assert c.get("/api/v1/control", params={"vista": "siglo"}, headers=ADMIN).status_code == 422


def test_control_solo_propietaria_y_gestoria(cliente_api):
    _, _, c = cliente_api
    for rol, esperado in (("encargada", 403), ("recepcion", 403), ("empleada", 403), ("marketing", 403), ("fiscal", 200)):
        crear(c, usuario=f"u-{rol}", rol=rol)
        assert c.get("/api/v1/control", headers=entrar(c, f"u-{rol}")).status_code == esperado, rol
    assert c.get("/api/v1/control").status_code in (401, 403)


def test_control_gastos_lista_facturas_con_su_pago(cliente_api):
    _, n, c = cliente_api
    _datos(n)
    with n.sesiones() as s:
        f = s.query(FacturaProveedor).filter_by(proveedor="Luz").one()
        s.add(MovimientoBanco(fecha=DIA, concepto="Recibo Luz", contraparte="Luz", importe=Decimal("-121"), huella="h9",
                              estado="emparejado", factura_id=f.id))
        s.commit()
    r = c.get("/api/v1/control/gastos", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    por = {x["proveedor"]: x for x in r["facturas"]}
    assert por["Luz"]["pago"] == "banco" and por["Luz"]["categoria_nombre"] == "Luz, agua, teléfono e internet" and por["Luz"]["iva"] == 21.0
    assert por["X"]["estado"] == "borrador" and por["X"]["pago"] == "sin_cargo" and por["Luz"]["origen"] == "escáner"
    assert r["totales"] == {"base": 100.0, "iva": 21.0, "total": 121.0, "por_revisar": 1}


def test_gastos_lista_las_nominas_por_empleada(cliente_api):
    from sqlalchemy import select
    from app.nucleo.modelos import NominaMes, Profesional
    _, n, c = cliente_api
    n.sync.profesionales()
    with n.sesiones() as s:
        p = s.scalars(select(Profesional)).first()
        s.add(NominaMes(profesional_id=p.id, mes="2026-12", bruto=Decimal("1200"), ss_empresa=Decimal("360")))
        s.commit()
    r = c.get("/api/v1/control/gastos?vista=mes&fecha=2026-12-15", headers=ADMIN).json()
    assert r["nominas"]["total"] == 1560.0 and r["nominas"]["filas"][0]["coste"] == 1560.0
