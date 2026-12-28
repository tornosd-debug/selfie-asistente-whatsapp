"""Escandallo: coste real (ficha o facturas) frente a estimado, rellenado de servicios y escandallo de producto."""

from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.nucleo.escandallos import casa, cargar_datos, regla_para, _palabras
from app.nucleo.modelos import (Categoria, EscandalloServicio, FacturaProveedor, FaseServicio, LineaFactura, Producto,
                                Servicio)
from tests.test_equipo import ADMIN
from tests.test_nucleo import HOY, FakeKoibox, cliente_api, entorno  # noqa: F401


def servicio(s, nombre, precio) -> Servicio:
    x = Servicio(nombre=nombre, precio=Decimal(str(precio)), duracion_min=30, activo=True, gestion_local=True)
    s.add(x)
    s.flush()
    return x


def test_reglas_casan_cada_servicio_con_lo_suyo():
    reglas = cargar_datos()["reglas"]
    grupo = lambda n: (regla_para(n, reglas) or {}).get("grupo")  # noqa: E731
    assert grupo("Piernas Enteras (M)") == "Depilación con cera: piernas enteras"
    assert grupo("PIERNAS ENTERAS zona XL") == "Depilación láser zona XL"
    assert grupo("Zona Extra (Pequeña) (M)") == "Depilación con cera: zona extra"
    assert grupo("Labio Superior al Hilo") == "Labio al hilo"
    assert grupo("Retirar SIN Torno") == "Retirar sin torno"
    assert grupo("Manicura + guantes SPA (sin esmaltar)") == "Manicura + guantes SPA"
    assert grupo("Manicura + Es. Tradicional + guantes SPA") == "Manicura + esmaltado tradicional"
    assert grupo("Abdomen Firme") == "Abdomen firme (paquete)"
    assert grupo("Abdomen (M)") == "Depilación con cera: abdomen"
    assert grupo("Tinte De Cejas") == "Tinte de cejas"
    assert grupo("Gentlemen's Cut - Corte Caballero") == "Corte"
    assert grupo("RadioFrecuencia + Dermapen") == "Radiofrecuencia + dermapen"
    # Segundas fases y servicios sin gasto propio no llevan consumo
    assert regla_para("Abdomen Firme 2/3  reti. BodySculpt (30 min)", reglas)["lineas"] == []
    assert regla_para("Botox Capilar + Peinado 2/2 a los 40min.", reglas)["lineas"] == []
    assert regla_para("Diagnostico", reglas) is None
    # Una regla de láser no pisa la de cera ni al revés, y «es» no casa con «esmaltar»
    assert not casa(_palabras("Manicura sin esmaltar"), ["es$"]) and casa(_palabras("Es.Tradicional"), ["es$"])


def test_todas_las_reglas_apuntan_a_consumibles_que_existen():
    d = cargar_datos()
    for r in d["reglas"]:
        for cid, cantidad in r["lineas"]:
            assert cid in d["consumibles"] and cantidad > 0, r["grupo"]


def test_rellenar_marca_todo_como_estimado_y_no_pisa_nada(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        cat = Categoria(nombre="Depilación")
        s.add(cat)
        gel = Producto(koibox_id=1, nombre="Gel conductor 500ml", precio=0, precio_coste=Decimal("10"), uso_interno=True)
        mousse = Producto(koibox_id=2, nombre="Mousse Post Depilación (Uso Profesional) 200ml", precio=0, uso_interno=True)
        crema = Producto(koibox_id=3, nombre="Crema regeneradora", precio=Decimal("24.20"), iva=Decimal("21"))
        real = Producto(koibox_id=4, nombre="Champú real", precio=Decimal("20"), precio_coste=Decimal("8"))
        s.add_all([gel, mousse, crema, real])
        piernas = servicio(s, "Piernas Enteras (M)", 12.5)
        hecho = servicio(s, "Axilas (M)", 5)
        hecho.escandallo.append(EscandalloServicio(producto_id=real.id if real.id else 1, cantidad=Decimal("2")))
        servicio(s, "Diagnostico", 0)
        s.commit()
        piernas_id, hecho_id, real_id, crema_id, mousse_id = piernas.id, hecho.id, real.id, crema.id, mousse.id
    # Sin aplicar solo enseña
    vista = c.post("/api/v1/catalogo/escandallos/rellenar", headers=ADMIN).json()
    assert not vista["aplicado"] and vista["servicios"] == 1 and vista["ya_tenian"] == 1
    assert [x["nombre"] for x in vista["sin_regla"]] == ["Diagnostico"]
    with n.sesiones() as s:
        assert s.scalars(select(EscandalloServicio).where(EscandalloServicio.servicio_id == piernas_id)).first() is None
        assert s.scalars(select(Producto).where(Producto.nombre.like("Consumible%"))).first() is None
    r = c.post("/api/v1/catalogo/escandallos/rellenar?aplicar=true", headers=ADMIN).json()
    assert r["aplicado"] and r["servicios"] == 1 and r["productos_nuevos"] >= 3
    ficha = c.get(f"/api/v1/catalogo/servicios/{piernas_id}", headers=ADMIN).json()
    assert ficha["escandallo"] and all(l["estimado"] for l in ficha["escandallo"])
    assert ficha["coste_estimado"] is True and ficha["coste"] > 0
    nombres = [l["producto"] for l in ficha["escandallo"]]
    # Cada consumible usa el producto real si existe (la mousse) y si no uno interno marcado como estimado
    assert any(x.startswith("Mousse Post Depilación") for x in nombres)
    assert any(x.startswith("Consumible · Cera depilatoria") for x in nombres)
    mousse_linea = next(l for l in ficha["escandallo"] if l["producto"].startswith("Mousse"))
    assert mousse_linea["cantidad"] == 0.025 and mousse_linea["origen_coste"] == "estimado"
    with n.sesiones() as s:
        m = s.get(Producto, mousse_id)
        assert m.precio_coste is None and m.coste_estimado == Decimal("4.8")  # 0,12 € por dosis / 0,025 de envase
        cera = s.scalar(select(Producto).where(Producto.nombre.like("Consumible · Cera%")))
        assert cera.uso_interno and cera.koibox_id is None and cera.coste_estimado == Decimal("0.1")
        # El escandallo que ya existía no se toca
        assert [(e.producto_id, e.estimado) for e in s.get(Servicio, hecho_id).escandallo] == [(real_id, False)]
        # La crema de venta sin coste recibe una estimación (50 % del precio sin IVA), nunca un precio_coste
        crema = s.get(Producto, crema_id)
        assert crema.precio_coste is None and crema.coste_estimado == Decimal("10.00")
    lista = {p["id"]: p for p in c.get("/api/v1/productos", headers=ADMIN).json()}
    assert lista[crema_id]["coste"] == 10.0 and lista[crema_id]["coste_origen"] == "estimado"
    assert lista[real_id]["coste_origen"] == "koibox" and lista[real_id]["margen_pct"] == 60.0
    # Repetir no duplica nada
    otra = c.post("/api/v1/catalogo/escandallos/rellenar?aplicar=true", headers=ADMIN).json()
    assert otra["servicios"] == 0 and otra["productos_nuevos"] == 0
    # Revisar una línea (el editor manda estimado=false) la deja de marcar como estimada
    lineas = [{"producto_id": l["producto_id"], "cantidad": l["cantidad"], "estimado": False} for l in ficha["escandallo"]]
    r = c.patch(f"/api/v1/catalogo/servicios/{piernas_id}", headers=ADMIN, json={"escandallo": lineas})
    assert r.status_code == 200 and not any(l["estimado"] for l in r.json()["escandallo"])


def test_coste_de_facturas_y_escandallo_de_producto(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        p = Producto(koibox_id=9, nombre="Sérum x", precio=Decimal("60.50"), iva=Decimal("21"), existencias=3)
        s.add(p)
        s.flush()
        f = FacturaProveedor(estado="confirmada", proveedor="Distribuidora", fecha=date(2026, 12, 1))
        f.lineas = [LineaFactura(descripcion="Sérum x", unidades=Decimal("2"), coste_unitario=Decimal("20"), producto_id=p.id)]
        g = FacturaProveedor(estado="confirmada", proveedor="Distribuidora", fecha=date(2026, 12, 20))
        g.lineas = [LineaFactura(descripcion="Sérum x", unidades=Decimal("2"), coste_unitario=Decimal("30"), producto_id=p.id)]
        s.add_all([f, g])
        x = servicio(s, "Facial", 50)
        x.escandallo.append(EscandalloServicio(producto_id=p.id, cantidad=Decimal("0.1")))
        s.commit()
        pid, xid = p.id, x.id
    e = c.get(f"/api/v1/productos/{pid}/escandallo", headers=ADMIN).json()
    # Sin coste en la ficha manda la media ponderada de las facturas (25 €), y se dice de dónde sale
    assert e["coste"] == 25.0 and e["origen"] == "factura" and not e["estimado"]
    assert e["precio_sin_iva"] == 50.0 and e["beneficio"] == 25.0 and e["margen_pct"] == 50.0
    assert e["ultima_factura"]["coste"] == 30.0 and e["valor_stock"] == 75.0
    assert [x["nombre"] for x in e["servicios"]] == ["Facial"] and e["servicios"][0]["coste"] == 2.5
    ficha = c.get(f"/api/v1/catalogo/servicios/{xid}", headers=ADMIN).json()
    assert ficha["coste"] == 2.5 and ficha["coste_estimado"] is False
    # Si Koibox trae otro coste y se separa más del 10 % de las facturas, avisa
    with n.sesiones() as s:
        s.get(Producto, pid).precio_coste = Decimal("18")
        s.commit()
    e = c.get(f"/api/v1/productos/{pid}/escandallo", headers=ADMIN).json()
    assert e["coste"] == 18.0 and e["origen"] == "koibox" and "10 %" in e["aviso"]
    # Corregir la estimación no congela el producto frente a la copia de Koibox
    assert c.patch(f"/api/v1/productos/{pid}", headers=ADMIN, json={"coste_estimado": 12}).status_code == 200
    with n.sesiones() as s:
        assert s.get(Producto, pid).gestion_local is False
