"""Extracto del banco: lectura, clasificación, emparejado con facturas y reglas."""

import io
from datetime import date
from decimal import Decimal

from openpyxl import Workbook

from app.nucleo.modelos import FacturaProveedor, MovimientoBanco, Profesional
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures

CAB = ["Fecha Operación", "Fecha Valor", "Concepto", "Importe", "Divisa", "Saldo", "Divisa", "Código", "Número de documento",
       "Referencia 1", "Referencia 2", "Información adicional"]
FILAS = [
    ("18/12/2026", "17/12/2026", "Liquidacion Efectuada El 17/12/2026 A Selfie Beauty 5 5.135 5.477 1", 1133.5, 11035.32),
    ("17/12/2026", "15/12/2026", "Compra Anthropic Ireland, Dublin 4, Tarjeta 4176570174183618 , Comision 0,28", -9.7, 10021.61),
    ("11/12/2026", "11/12/2026", "Recibo Vodafone Servicios, S.l.u., Concepto: Factura: Zi26-000471869/", -135.98, 6752.5),
    ("10/12/2026", "10/12/2026", "Recibo Tgss. Cotizacion 11/2026 Regimen General, Concepto", -2817.92, 6000.0),
    ("09/12/2026", "09/12/2026", "Transferencia Inmediata A Favor De Laura Ponce Gomez, Concepto Nomina", -1260.84, 5000.0),
    ("08/12/2026", "08/12/2026", "Pago Movil En Petroprix Sede, Martos Es, Tarj. :*3618", -22.44, 4000.0),
    ("07/12/2026", "07/12/2026", "Compra Paypal *skyshowtime Ef984, 35314369001, Tarjeta 4176 , Comision 0,00", -4.49, 3900.0),
]


def extracto(filas=FILAS, nombre="x.xlsx"):
    wb = Workbook()
    ws = wb.active
    ws.append([None, None, "Titular", "Saldo disponible"])
    ws.append([None, None, "ESPACIOS NERVION SOCIEDAD LIMITADA", "11.953,62 EUR"])
    ws.append(["Movimientos Fecha desde 21/09/2026 Fecha Hasta 19/12/2026"])
    ws.append(CAB)
    for f, v, c, i, sd in filas:
        ws.append([f, v, c, i, "EUR", sd, "EUR", "136", None, "", "", None])
    b = io.BytesIO()
    wb.save(b)
    return [("archivo", (nombre, b.getvalue(), "application/octet-stream"))]


def factura(n, proveedor, total, fecha, estado="confirmada", numero="1"):
    with n.sesiones() as s:
        f = FacturaProveedor(estado=estado, proveedor=proveedor, numero=numero, fecha=fecha, total=Decimal(str(total)),
                             base=Decimal(str(total)), categoria="software")
        s.add(f)
        s.commit()
        return f.id


def subir(c, **kw):
    return c.post("/api/v1/banco/importar", headers=ADMIN, files=extracto(**kw))


def test_importa_clasifica_y_no_duplica(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        s.add(Profesional(nombre="Laura Ponce"))
        s.commit()
    r = subir(c)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["leidos"] == 7 and j["nuevos"] == 7 and j["repetidos"] == 0
    assert j["ingresos"] == 1 and j["sin_factura"] == 2 and j["resumen"]["estados"]["pendiente"]["n"] == 4
    estados = {m["contraparte"]: m["estado"] for m in c.get("/api/v1/banco/movimientos", params={"estado": "todos"}, headers=ADMIN).json()}
    assert estados["Laura Ponce Gomez"] == "sin_factura"  # nómina: una persona del equipo
    assert estados["Vodafone Servicios, S.l.u."] == "pendiente" and estados["Anthropic Ireland"] == "pendiente"
    assert c.post("/api/v1/banco/importar", headers=ADMIN, files=extracto()).json()["nuevos"] == 0  # mismo fichero otra vez
    nuevo = FILAS + [("19/12/2026", "19/12/2026", "Recibo Getnet Europe, Entidad De Pago, S.l.u., Concepto: x", -9.68, 3800.0)]
    assert subir(c, filas=nuevo).json()["nuevos"] == 1  # extracto solapado: solo entra lo nuevo


def test_empareja_solo_cargos_claros(cliente_api):
    _, n, c = cliente_api
    claro = factura(n, "Anthropic Ireland Ltd", 9.70, date(2026, 12, 14), numero="A")
    dudoso = factura(n, "Taller Pérez", 135.98, date(2026, 12, 1), numero="B")  # mismo importe que Vodafone, otro nombre
    factura(n, "Borrador SL", 22.44, date(2026, 12, 8), estado="borrador", numero="C")  # sin confirmar no cuenta
    j = subir(c).json()
    assert j["emparejados"] == 1
    movs = {m["contraparte"]: m for m in c.get("/api/v1/banco/movimientos", params={"estado": "todos"}, headers=ADMIN).json()}
    assert movs["Anthropic Ireland"]["estado"] == "emparejado" and movs["Anthropic Ireland"]["factura"]["id"] == claro
    voda = movs["Vodafone Servicios, S.l.u."]
    assert voda["estado"] == "pendiente" and [x["id"] for x in voda["sugerencias"]] == [dudoso]  # se sugiere, no se une solo
    assert c.post(f"/api/v1/banco/movimientos/{voda['id']}/emparejar", json={"factura_id": dudoso}, headers=ADMIN).status_code == 200
    r = c.get("/api/v1/banco/movimientos", params={"estado": "emparejado"}, headers=ADMIN).json()
    assert len(r) == 2
    m = next(x for x in r if x["id"] == voda["id"])
    assert c.post(f"/api/v1/banco/movimientos/{m['id']}/deshacer", headers=ADMIN).status_code == 200
    assert c.get("/api/v1/banco/resumen", headers=ADMIN).json()["estados"]["pendiente"]["n"] >= 4


def test_regla_sin_factura_se_recuerda_y_facturas_sin_cargo(cliente_api):
    _, n, c = cliente_api
    sin_pagar = factura(n, "Proveedor Fantasma", 300, date(2026, 12, 10), numero="Z")
    subir(c)
    sky = next(m for m in c.get("/api/v1/banco/movimientos", headers=ADMIN).json() if "skyshowtime" in m["contraparte"].lower())
    r = c.post(f"/api/v1/banco/movimientos/{sky['id']}/sin-factura", json={"categoria": "otros", "recordar": True}, headers=ADMIN)
    assert r.status_code == 200
    # El banco cambia el código de la suscripción: sigue reconociéndola
    otra = FILAS + [("20/12/2026", "20/12/2026", "Compra Paypal *skyshowtime Zz123, 99, Tarjeta 4176 , Comision 0,00", -4.49, 3700.0)]
    subir(c, filas=otra)
    sf = c.get("/api/v1/banco/movimientos", params={"estado": "sin_factura"}, headers=ADMIN).json()
    assert sum("skyshowtime" in m["contraparte"].lower() for m in sf) == 2
    assert [f["id"] for f in c.get("/api/v1/banco/facturas-sin-cargo", headers=ADMIN).json()] == [sin_pagar]


def test_factura_confirmada_despues_se_une_al_cargo_que_esperaba(cliente_api):
    _, n, c = cliente_api
    subir(c)
    from app.nucleo.banco import conciliar_factura
    fid = factura(n, "Vodafone Servicios SLU", 135.98, date(2026, 12, 11), numero="V")
    with n.sesiones() as s:
        conciliar_factura(s, s.get(FacturaProveedor, fid))
        assert s.query(MovimientoBanco).filter_by(factura_id=fid).count() == 1


def test_extracto_invalido_y_permisos(cliente_api):
    _, n, c = cliente_api
    assert c.post("/api/v1/banco/importar", files=extracto()).status_code == 401
    r = c.post("/api/v1/banco/importar", headers=ADMIN, files=[("archivo", ("x.csv", b"hola;mundo\n1;2", "text/csv"))])
    assert r.status_code == 400
    csv = "Fecha Operación;Concepto;Importe;Saldo\n18/12/2026;Compra Canva, Sydney, Tarjeta 1;-1.234,50;100,00\n"
    r = c.post("/api/v1/banco/importar", headers=ADMIN, files=[("archivo", ("x.csv", csv.encode(), "text/csv"))])
    assert r.status_code == 201 and r.json()["nuevos"] == 1
    assert c.get("/api/v1/banco/movimientos", headers=ADMIN).json()[0]["importe"] == -1234.5
