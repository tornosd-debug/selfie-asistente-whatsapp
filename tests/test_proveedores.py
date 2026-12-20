"""Tipos de proveedor (inventario / gastos) y pago de facturas en efectivo de la caja."""
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import select

from app.nucleo.modelos import FacturaProveedor, MovimientoCaja, Proveedor
from tests.test_equipo import ADMIN
from tests.test_facturas import FACTURA, productos, subir
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

GASTO = {"es_factura": True, "categoria_gasto": "suministros", "proveedor": "Vodafone", "numero_factura": "V-1",
         "fecha": "2026-12-10", "base_imponible": 100.0, "iva_importe": 21.0, "total": 121.0, "lineas": [], "avisos": []}
F = "/api/v1/facturas-proveedor"


def test_confirmar_aprende_el_tipo_y_lo_aplica_a_la_siguiente(cliente_api):
    _, n, c = cliente_api
    productos(n)
    f = subir(c, GASTO).json()
    assert f["proveedor_tipo"] is None
    assert c.post(f"{F}/{f['id']}/confirmar", headers=ADMIN, json={}).status_code == 200
    with n.sesiones() as s:
        p = s.scalar(select(Proveedor))
        assert (p.nombre, p.tipo, p.categoria) == ("Vodafone", "gastos", "suministros")
    # el proveedor conocido manda sobre lo que sugiera la IA
    otra = dict(GASTO, categoria_gasto="otros", numero_factura="V-2")
    f2 = subir(c, otra).json()
    assert f2["categoria"] == "suministros" and f2["proveedor_tipo"] == "gastos"
    # de inventario: siempre producto
    c.put(f"/api/v1/proveedores/{p.id}", headers=ADMIN, json={"nombre": "Vodafone", "tipo": "inventario"})
    f3 = subir(c, dict(GASTO, numero_factura="V-3")).json()
    assert f3["categoria"] == "producto"


def test_crud_de_proveedores_valida(cliente_api):
    _, n, c = cliente_api
    r = c.post("/api/v1/proveedores", headers=ADMIN, json={"nombre": "Cosmética Sur", "tipo": "inventario"})
    assert r.status_code in (200, 201), r.text
    assert c.post("/api/v1/proveedores", headers=ADMIN, json={"nombre": "cosmética  sur", "tipo": "gastos"}).status_code == 409
    assert c.post("/api/v1/proveedores", headers=ADMIN, json={"nombre": "X", "tipo": "raro"}).status_code in (400, 422)
    lista = c.get("/api/v1/proveedores", headers=ADMIN).json()
    assert [p["nombre"] for p in lista["proveedores"]] == ["Cosmética Sur"]


def test_pago_en_efectivo_no_cuenta_dos_veces_ni_espera_cargo_en_el_banco(cliente_api):
    from app.nucleo.banco import _libres
    _, n, c = cliente_api
    productos(n)
    f = subir(c, dict(GASTO, fecha=date.today().isoformat())).json()
    # solo las confirmadas
    assert c.post(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN).status_code == 409
    assert c.post(f"{F}/{f['id']}/confirmar", headers=ADMIN, json={"efectivo": True}).status_code == 200
    with n.sesiones() as s:
        m = s.scalar(select(MovimientoCaja))
        assert m.tipo == "extraccion" and m.importe == Decimal("121") and m.origen == "olivia"
        assert s.get(FacturaProveedor, f["id"]).pago_caja_id == m.id
        assert f["id"] not in [x.id for x in _libres(s)]
    assert c.post(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN).status_code == 409
    # la caja ve la extracción, pero Beneficio no la suma otra vez como «otros gastos»
    hoy = date.today()
    r = c.get("/api/v1/caja/beneficio", params={"fecha": hoy.isoformat()}, headers=ADMIN).json()
    assert {x["clave"]: x["importe"] for x in r["camino"]}["otros_efectivo"] == 0
    # deshacer borra la extracción y vuelve a esperar el cargo
    r = c.delete(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN)
    assert r.status_code == 200 and r.json()["factura"]["pago_caja_id"] is None
    with n.sesiones() as s:
        assert s.query(MovimientoCaja).count() == 0
        assert f["id"] in [x.id for x in _libres(s)]
    assert c.delete(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN).status_code == 409
    assert c.post(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN).status_code == 200
