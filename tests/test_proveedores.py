"""Tipos de proveedor (inventario / gastos) y pago de facturas en efectivo de la caja."""
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import select

from app.nucleo.modelos import FacturaProveedor, MovimientoCaja, Proveedor
from tests.test_equipo import ADMIN
from tests.test_facturas import FACTURA, productos, subir
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

GASTO = {"es_factura": True, "cif_proveedor": "B41234567", "categoria_gasto": "suministros", "proveedor": "Vodafone", "numero_factura": "V-1",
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
        assert m.tipo == "extraccion" and m.importe == Decimal("121") and m.origen == "proveedor"  # sin sobres: sale de la caja del día
        assert s.get(FacturaProveedor, f["id"]).pago_caja_id == m.id
        assert f["id"] not in [x.id for x in _libres(s)]
    assert c.post(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN).status_code == 409
    # Caja no la enseña como línea, pero el arqueo la descuenta; Beneficio no la suma otra vez como «otros gastos»
    hoy = date.today()
    dia = c.get(f"/api/v1/caja/dia/{hoy.isoformat()}", headers=ADMIN).json()
    assert dia["movimientos"] == [] and dia["arqueo"]["pagos_proveedor"] == 121.0 and dia["arqueo"]["efectivo_teorico"] == -121.0
    assert c.get("/api/v1/caja/movimientos", params={"desde": hoy.isoformat()}, headers=ADMIN).json()["total"] == 0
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


def test_alias_bancarios_se_aprenden_y_emparejan_solos(cliente_api):
    from app.nucleo.modelos import MovimientoBanco
    _, n, c = cliente_api
    hoy = date(2026, 12, 10)

    def factura(numero, total):
        return FacturaProveedor(estado="confirmada", proveedor="AliExpress", numero=numero, fecha=hoy, categoria="otros",
                                base=Decimal(total) / Decimal("1.21"), total=Decimal(total))

    def cargo(h, total):
        return MovimientoBanco(fecha=hoy, concepto=f"Compra Internet En PAYPAL ALIPAY EUR, Con La Tarjeta 1234 {h}",
                               contraparte="PAYPAL ALIPAY EUR", importe=-Decimal(total), huella=h, estado="pendiente")
    with n.sesiones() as s:
        s.add_all([Proveedor(nombre="AliExpress", clave="aliexpress", tipo="gastos", categoria="otros"),
                   factura("A-1", "27.50"), cargo("h1", "27.50")])
        s.commit()
    # Sin alias, el nombre del banco no se parece al del proveedor: no se une solo
    assert c.post("/api/v1/banco/conciliar", headers=ADMIN).json()["emparejados"] == 0
    cargos = c.get("/api/v1/banco/movimientos", headers=ADMIN).json()
    assert len(cargos) == 1 and cargos[0]["sugerencias"][0]["numero"] == "A-1"
    # Unirlo a mano enseña el alias
    r = c.post(f"/api/v1/banco/movimientos/{cargos[0]['id']}/emparejar", headers=ADMIN, json={"factura_id": cargos[0]["sugerencias"][0]["id"]}).json()
    assert r["alias_aprendido"] == "paypal alipay eur"
    prov = c.get("/api/v1/proveedores", headers=ADMIN).json()["proveedores"][0]
    assert prov["alias"] == ["paypal alipay eur"] and prov["cargos"] == 1
    # La siguiente factura y su cargo se casan solos
    with n.sesiones() as s:
        s.add_all([factura("A-2", "13.00"), cargo("h2", "13.00")])
        s.commit()
    assert c.post("/api/v1/banco/conciliar", headers=ADMIN).json()["emparejados"] == 1
    # Asignar desde la lista de cargos sin proveedor, y no repetir alias entre proveedores
    with n.sesiones() as s:
        s.add(MovimientoBanco(fecha=hoy, concepto="Recibo Endesa Luz", contraparte="Endesa Luz", importe=Decimal("-50"), huella="h3", estado="pendiente"))
        s.add(FacturaProveedor(estado="confirmada", proveedor="Endesa Energía", numero="E-1", fecha=hoy, categoria="suministros", total=Decimal("50")))
        s.add(Proveedor(nombre="Endesa Energía", clave="endesa energía", tipo="gastos", categoria="suministros"))
        s.commit()
    sin = c.get("/api/v1/proveedores/banco-sin-asignar", headers=ADMIN).json()
    assert [g["clave"] for g in sin] == ["endesa luz"] and sin[0]["sugerido"]["nombre"] == "Endesa Energía"
    pid = sin[0]["sugerido"]["id"]
    assert c.post(f"/api/v1/proveedores/{pid}/alias", headers=ADMIN, json={"contraparte": "Endesa Luz"}).status_code == 200
    ali = next(p["id"] for p in c.get("/api/v1/proveedores", headers=ADMIN).json()["proveedores"] if p["nombre"] == "AliExpress")
    assert c.post(f"/api/v1/proveedores/{ali}/alias", headers=ADMIN, json={"contraparte": "Endesa Luz"}).status_code == 409
    assert c.delete(f"/api/v1/proveedores/{pid}/alias", params={"valor": "endesa luz"}, headers=ADMIN).json()["alias"] == []


def test_pago_en_efectivo_sale_por_defecto_de_un_sobre_de_la_caja_2(cliente_api):
    from app.nucleo.modelos import MovimientoReserva
    _, n, c = cliente_api
    productos(n)
    hoy = date.today()
    with n.sesiones() as s:
        s.add(MovimientoReserva(fecha=hoy, tipo="sobre", importe=Decimal("500"), cierre_fecha=hoy))
        s.commit()
    f = subir(c, dict(GASTO, fecha=hoy.isoformat())).json()
    assert c.post(f"{F}/{f['id']}/confirmar", headers=ADMIN, json={"efectivo": True}).status_code == 200
    r = c.get(f"{F}/{f['id']}", headers=ADMIN).json()
    assert r["pago_efectivo"] == "sobre" and r["pago_caja_id"] is None
    with n.sesiones() as s:
        e = s.scalar(select(MovimientoReserva).where(MovimientoReserva.tipo == "extraccion"))
        assert e.motivo == "pago" and e.importe == Decimal("121") and s.query(MovimientoCaja).count() == 0
    caja2 = c.get("/api/v1/caja2", headers=ADMIN).json()
    assert caja2["sobres_pendientes"][0]["pendiente"] == 379.0
    # no toca la caja del día ni su arqueo
    dia = c.get(f"/api/v1/caja/dia/{hoy.isoformat()}", headers=ADMIN).json()
    assert dia["arqueo"]["pagos_proveedor"] == 0 and dia["arqueo"]["efectivo_teorico"] == 0
    # Control lo cuenta una sola vez (por la factura) y lo marca como efectivo
    ctl = c.get("/api/v1/control/gastos", params={"fecha": hoy.isoformat()}, headers=ADMIN).json()
    assert ctl["facturas"][0]["pago"] == "efectivo"
    assert c.get("/api/v1/control", params={"fecha": hoy.isoformat()}, headers=ADMIN).json()["gastos"][0]["clave"] != "efectivo"
    # forzar un sobre sin saldo suficiente avisa; deshacer devuelve el dinero al sobre
    assert c.delete(f"{F}/{f['id']}/pago-efectivo", headers=ADMIN).status_code == 200
    assert c.get("/api/v1/caja2", headers=ADMIN).json()["sobres_pendientes"][0]["pendiente"] == 500.0
    assert c.post(f"{F}/{f['id']}/pago-efectivo", params={"de": "caja1"}, headers=ADMIN).json()["salio_de"] == "caja1"


def test_proveedor_estable_o_de_paso_y_cif(cliente_api):
    _, n, c = cliente_api
    p = c.post("/api/v1/proveedores", headers=ADMIN, json={"nombre": "Ferretería Paco", "tipo": "gastos", "categoria": "otros"}).json()
    assert p["frecuencia"] == "estable"
    r = c.put(f"/api/v1/proveedores/{p['id']}", headers=ADMIN, json={"nombre": "Ferretería Paco", "tipo": "gastos", "categoria": "equipos",
                                                                      "frecuencia": "paso", "cif": "b-41.234 567"})
    assert r.status_code == 200 and r.json()["frecuencia"] == "paso" and r.json()["cif"] == "B41234567" and r.json()["categoria"] == "equipos"
    assert c.put(f"/api/v1/proveedores/{p['id']}", headers=ADMIN, json={"nombre": "Ferretería Paco", "tipo": "gastos", "categoria": "equipos", "frecuencia": "raro"}).status_code == 400
