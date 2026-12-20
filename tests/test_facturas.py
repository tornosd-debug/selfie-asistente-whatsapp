"""Facturas de proveedores: lectura con IA (simulada), emparejado, propuesta de precio y confirmación."""

from decimal import Decimal
from types import SimpleNamespace

from app.main import app
from app.nucleo.buscador import cliente_claude
from app.nucleo.modelos import FacturaProveedor, MovimientoStock, Producto
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures

FACTURA = {
    "es_factura": True, "cif_proveedor": "B41234567", "proveedor": "Cosmética Sur S.L.", "numero_factura": "F-2026/118", "fecha": "2026-12-15",
    "base_imponible": 150.0, "iva_importe": 31.5, "total": 181.5,
    "lineas": [
        {"descripcion": "Gel conductor 1L", "referencia": "GEL-1", "unidades": 10, "precio_unitario": 10.0,
         "descuento_pct": 0, "importe_neto": 100.0, "iva_pct": 21, "tipo_linea": "producto"},
        {"descripcion": "Crema reafirmante 200 ml", "referencia": "", "unidades": 5, "precio_unitario": 10.0,
         "descuento_pct": 0, "importe_neto": 50.0, "iva_pct": 21, "tipo_linea": "producto"},
        {"descripcion": "Portes", "unidades": 1, "importe_neto": 0.0, "tipo_linea": "cargo"},
    ],
    "avisos": [],
}


class Bloque(SimpleNamespace):
    pass


class FakeClaude:
    def __init__(self, datos):
        self.datos, self.pedidos = datos, []
        self.messages = self

    def create(self, **kw):
        self.pedidos.append(kw)
        return SimpleNamespace(content=[Bloque(type="tool_use", input=self.datos)])


def subir(c, datos=None, headers=ADMIN, nombre="f.jpg", mime="image/jpeg"):
    app.dependency_overrides[cliente_claude] = lambda: FakeClaude(datos or FACTURA)
    return c.post("/api/v1/facturas-proveedor/leer", headers=headers, files=[("archivos", (nombre, b"\xff\xd8datos", mime))])


def productos(n):
    with n.sesiones() as s:
        s.add_all([Producto(nombre="Gel conductor 1L", referencia="GEL-1", precio=Decimal("20"), precio_coste=Decimal("8"),
                            existencias=10, proveedor="Cosmética Sur S.L."),
                   Producto(nombre="Crema reafirmante 200ml", precio=Decimal("30"), precio_coste=Decimal("10"), existencias=0)])
        s.commit()


def test_lee_empareja_y_propone_precio(cliente_api):
    _, n, c = cliente_api
    productos(n)
    r = subir(c)
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["proveedor"] == "Cosmética Sur S.L." and f["numero"] == "F-2026/118" and f["estado"] == "borrador"
    gel, crema, portes = f["lineas"]
    assert gel["accion"] == "stock" and gel["producto"]["nombre"] == "Gel conductor 1L" and not gel["dudosa"]
    assert crema["accion"] == "stock" and crema["producto"]["nombre"] == "Crema reafirmante 200ml"
    assert portes["accion"] == "ignorar"
    # coste 8 → 10 (+25 %): el precio sube igual para mantener el margen (20 → 25)
    assert gel["propuesta_precio"] == 22.5 and gel["subida_coste_pct"] == 12.5  # coste medio por defecto: (10×8+10×10)/20
    ultima = c.get(f"/api/v1/facturas-proveedor/{f['id']}", params={"metodo": "ultima"}, headers=ADMIN).json()["lineas"][0]
    assert ultima["propuesta_precio"] == 25.0 and ultima["subida_coste_pct"] == 25.0
    assert crema["propuesta_precio"] is None  # sin stock previo, el coste es el de la factura: 10 → 10
    assert f["avisos"] == []
    # Nada se tocó todavía
    with n.sesiones() as s:
        assert s.get(Producto, 1).existencias == 10 and s.get(Producto, 1).precio_coste == Decimal("8")


def test_precio_con_coste_medio_ponderado(cliente_api):
    _, n, c = cliente_api
    productos(n)
    fid = subir(c).json()["id"]
    gel = c.get(f"/api/v1/facturas-proveedor/{fid}", headers=ADMIN).json()["lineas"][0]
    assert gel["coste_resultante"] == 9.0  # (10×8 + 10×10) / 20
    assert gel["propuesta_precio"] == 22.5


def test_confirmar_mueve_stock_coste_y_precio(cliente_api):
    _, n, c = cliente_api
    productos(n)
    f = subir(c).json()
    cuerpo = {k: f[k] for k in ("proveedor", "numero", "cif", "fecha", "base", "iva_importe", "total", "nota")}
    cuerpo["lineas"] = [{k: l[k] for k in ("descripcion", "referencia", "unidades", "coste_unitario", "iva", "importe",
                                           "accion", "producto_id", "precio_venta", "aplicar_precio")} for l in f["lineas"]]
    cuerpo["lineas"][0].update(precio_venta=26.0, aplicar_precio=True)  # david cambia la propuesta
    assert c.put(f"/api/v1/facturas-proveedor/{f['id']}", headers=ADMIN, json=cuerpo).status_code == 200
    r = c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={"metodo": "ultima"})
    assert r.status_code == 200, r.text
    assert r.json()["resumen"]["entradas"] == 2 and r.json()["resumen"]["precios_cambiados"] == 1
    with n.sesiones() as s:
        gel, crema = s.get(Producto, 1), s.get(Producto, 2)
        assert (gel.existencias, gel.precio_coste, gel.precio) == (20, Decimal("10.0000"), Decimal("26.00"))
        assert (crema.existencias, crema.precio) == (5, Decimal("30"))
        assert [m.cantidad for m in s.query(MovimientoStock).all()] == [10, 5]
        assert s.get(FacturaProveedor, f["id"]).estado == "confirmada"
    # No se puede confirmar dos veces ni subir la misma factura sin aviso
    assert c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={}).status_code == 409
    otra = subir(c).json()
    assert otra["duplicada_de"] == f["id"] and any("Ya hay una factura" in a for a in otra["avisos"])
    assert c.post(f"/api/v1/facturas-proveedor/{otra['id']}/confirmar", headers=ADMIN, json={}).status_code == 409


def test_crear_producto_nuevo_y_avisos_de_cuadre(cliente_api):
    _, n, c = cliente_api
    datos = {**FACTURA, "base_imponible": 200.0, "lineas": [
        {"descripcion": "Mascarilla de oro", "unidades": 3, "importe_neto": 45.0, "iva_pct": 21, "tipo_linea": "producto"}]}
    f = subir(c, datos).json()
    assert f["lineas"][0]["accion"] == "crear" and f["lineas"][0]["dudosa"]
    assert f["lineas"][0]["coste_unitario"] == 15.0
    assert any("suman" in a for a in f["avisos"])
    r = c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={})
    assert r.status_code == 200 and r.json()["resumen"]["creados"] == 1
    with n.sesiones() as s:
        p = s.query(Producto).one()
        assert (p.nombre, p.proveedor, p.existencias, p.precio_coste) == ("Mascarilla de oro", "Cosmética Sur S.L.", 3, Decimal("15.0000"))


def test_permisos_y_archivos_no_validos(cliente_api):
    _, n, c = cliente_api
    assert subir(c, headers={}).status_code in (401, 403)
    crear(c)
    h = entrar(c)
    assert subir(c, headers=h).status_code == 403
    assert subir(c, nombre="x.docx", mime="application/msword").status_code == 400
    assert subir(c, {"es_factura": False, "lineas": []}).status_code == 422


def test_producto_de_koibox_recibe_stock_y_la_copia_no_lo_pisa(cliente_api):
    _, n, c = cliente_api
    productos(n)
    with n.sesiones() as s:
        p = s.get(Producto, 1)
        p.koibox_id = 501
        s.commit()
    f = subir(c).json()
    assert f["lineas"][0]["producto_id"] == 1
    r = c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={})
    assert r.status_code == 200, r.text
    with n.sesiones() as s:
        p = s.get(Producto, 1)
        assert (p.existencias, p.precio_coste, p.gestion_local) == (20, Decimal("9"), True)
    # La copia nocturna de Koibox trae el stock y el coste antiguos: no los pisa
    with n.sesiones() as s:
        n.sync.guardar_producto(s, {"id": 501, "nombre": "Gel", "precio_coste": 8.0, "stock": {"existencias": 3}})
        s.commit()
        p = s.get(Producto, 1)
        assert (p.existencias, p.precio_coste) == (20, Decimal("9"))


def test_facturas_confirmadas_sustituyen_el_producto_del_mes_en_caja(cliente_api):
    from datetime import date
    from app.nucleo.beneficio import _gastos_entre, Calendario
    from app.nucleo.modelos import AjustesBeneficio, GastoNegocio
    _, n, c = cliente_api
    f = subir(c).json()  # base 150 €, fecha 15-12-2026
    with n.sesiones() as s:
        s.add(GastoNegocio(concepto="Producto", categoria="producto", tipo="producto", importe_mensual=Decimal("999")))
        s.commit()
        cal = Calendario(s, AjustesBeneficio(id=1, dias_abiertos=[0, 1, 2, 3, 4]))
        antes = _gastos_entre(s, date(2026, 12, 1), date(2026, 12, 31), cal)["producto"]
        assert round(antes) == 999
    assert c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={"metodo": "ultima"}).status_code == 200
    with n.sesiones() as s:
        cal = Calendario(s, AjustesBeneficio(id=1, dias_abiertos=[0, 1, 2, 3, 4]))
        despues = _gastos_entre(s, date(2026, 12, 1), date(2026, 12, 31), cal)["producto"]
        assert round(despues) == 150
        # Otro mes sin facturas sigue con la cifra mensual a mano
        assert round(_gastos_entre(s, date(2026, 11, 1), date(2026, 11, 30), cal)["producto"]) == 999


def test_factura_de_gasto_no_toca_el_inventario_y_sustituye_la_categoria_en_caja(cliente_api):
    from datetime import date
    from app.nucleo.beneficio import _gastos_entre, Calendario
    from app.nucleo.modelos import AjustesBeneficio, GastoNegocio
    _, n, c = cliente_api
    productos(n)
    datos = {"es_factura": True, "cif_proveedor": "B41234567", "categoria_gasto": "suministros", "proveedor": "Vodafone Servicios, S.L.U.",
             "numero_factura": "ZI26-000431890", "fecha": "2026-11-01", "base_imponible": 104.94, "iva_importe": 22.04,
             "total": 126.98, "lineas": [{"descripcion": "Móvil Ilimitada + Fibra 600Mbps", "unidades": 1, "importe_neto": 40.49,
                                          "tipo_linea": "producto"}]}
    f = subir(c, datos).json()
    assert f["categoria"] == "suministros" and f["lineas"][0]["accion"] == "ignorar" and f["avisos"] == []
    assert "suministros" in f["categorias"]
    r = c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={})
    assert r.status_code == 200 and r.json()["resumen"]["entradas"] == 0 and r.json()["resumen"]["creados"] == 0
    with n.sesiones() as s:
        assert s.query(Producto).count() == 2 and s.query(MovimientoStock).count() == 0
        s.add_all([GastoNegocio(concepto="Teléfono", categoria="suministros", tipo="fijo", importe_mensual=Decimal("500")),
                   GastoNegocio(concepto="Alquiler", categoria="alquiler", tipo="fijo", importe_mensual=Decimal("1000"))])
        s.commit()
        cal = Calendario(s, AjustesBeneficio(id=1, dias_abiertos=[0, 1, 2, 3, 4]))
        # Noviembre: suministros real (104,94) + alquiler a mano (1000); diciembre sigue con las cifras a mano
        assert round(_gastos_entre(s, date(2026, 11, 1), date(2026, 11, 30), cal)["fijo"], 2) == Decimal("1104.94")
        assert round(_gastos_entre(s, date(2026, 12, 1), date(2026, 12, 31), cal)["fijo"]) == 1500


def test_error_de_la_ia_dice_el_motivo_y_prueba_el_modelo_de_respaldo(cliente_api):
    import anthropic
    import httpx
    _, n, c = cliente_api

    def error(clase, estado, msg):
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        return clase(msg, response=httpx.Response(estado, request=req), body={"error": {"message": msg}})

    class Roto:
        def __init__(self, fallos):
            self.fallos, self.modelos, self.messages = list(fallos), [], self

        def create(self, **kw):
            self.modelos.append(kw["model"])
            if self.fallos:
                raise self.fallos.pop(0)
            return SimpleNamespace(content=[Bloque(type="tool_use", input=FACTURA)])

    def subir_con(fake):
        app.dependency_overrides[cliente_claude] = lambda: fake
        return c.post("/api/v1/facturas-proveedor/leer", headers=ADMIN, files=[("archivos", ("f.pdf", b"%PDF-1.4", "application/pdf"))])

    # Modelo no disponible → prueba con el de respaldo y funciona
    fake = Roto([error(anthropic.NotFoundError, 404, "model: claude-sonnet-5-5")])
    assert subir_con(fake).status_code == 201 and len(set(fake.modelos)) == 2
    # Si fallan los dos modelos → no se esconde: el mensaje trae el código y el motivo
    r = subir_con(Roto([error(anthropic.BadRequestError, 400, "tools.0.custom.input_schema: no válido")] * 2))
    assert r.status_code == 502 and "400" in r.json()["detail"] and "input_schema" in r.json()["detail"]


def test_completar_cif_relee_las_facturas_sin_cif(cliente_api):
    _, n, c = cliente_api
    f = subir(c, dict(FACTURA, cif_proveedor="")).json()
    assert f["cif"] == ""
    assert c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={"metodo": "ultima"}).status_code == 400
    app.dependency_overrides[cliente_claude] = lambda: FakeClaude(dict(FACTURA, cif_proveedor="b-41 234567"))
    r = c.post("/api/v1/facturas-proveedor/completar-cif", headers=ADMIN)
    assert r.status_code == 200 and r.json() == {"rellenadas": 1, "sin_cif": []}
    assert c.get(f"/api/v1/facturas-proveedor/{f['id']}", headers=ADMIN).json()["cif"] == "B41234567"
