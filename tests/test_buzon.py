"""Buzón de documentos: clasificación (IA simulada), encaminado a facturas o personal, archivado por trimestre."""
from datetime import date
from types import SimpleNamespace

from sqlalchemy import select

from app.main import app
from app.nucleo.buscador import cliente_claude
from app.nucleo.cifrado import Cifrador
from app.nucleo.modelos import Ausencia, DocumentoBuzon, DocumentoPersonal, FacturaProveedor, Profesional
from tests.test_equipo import ADMIN
from tests.test_facturas import FACTURA
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

PDF = b"%PDF-1.4 documento de prueba"
GASTO = {"es_factura": True, "cif_proveedor": "B41234567", "categoria_gasto": "suministros", "proveedor": "Vodafone", "numero_factura": "V-77", "fecha": "2026-11-20",
         "base_imponible": 100.0, "iva_importe": 21.0, "total": 121.0, "lineas": [], "avisos": []}


class FakeIA:
    """Responde según la herramienta que se le pida: clasificar_documento o registrar_factura."""
    def __init__(self, clasificacion, factura=None, segmentos=None):
        self.clasificacion, self.factura, self.segmentos, self.messages, self.llamadas = clasificacion, factura, segmentos, self, []

    def create(self, **kw):
        nombre = kw["tools"][0]["name"]
        self.llamadas.append(nombre)
        if nombre == "separar_documentos":
            datos = {"documentos": self.segmentos}
        elif nombre == "clasificar_documento":
            datos = self.clasificacion.pop(0) if isinstance(self.clasificacion, list) else self.clasificacion
        else:
            datos = self.factura
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=datos)])


def subir(c, clasificacion, factura=None, contenido=PDF, nombre="scan.pdf", mime="application/pdf"):
    ia = FakeIA(clasificacion, factura)
    app.dependency_overrides[cliente_claude] = lambda: ia
    r = c.post("/api/v1/buzon/subir", headers=ADMIN, files={"archivo": (nombre, contenido, mime)})
    return r


def con_clave(n):
    n.sync.profesionales()
    n.cifrador = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    with n.sesiones() as s:
        return [x for x in s.scalars(select(Profesional.id).order_by(Profesional.id))]


def test_factura_de_producto_queda_en_borrador_y_archivada_por_trimestre(cliente_api):
    _, n, c = cliente_api
    con_clave(n)
    r = subir(c, {"tipo": "factura_proveedor"}, FACTURA)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["tipo"] == "factura_proveedor" and d["estado"] == "revisar" and d["factura_id"]
    assert d["ruta"] == "2026/T4/Productos"
    assert d["nombre"] == "F-2026 118 Cosmética Sur S.L.pdf"
    with n.sesiones() as s:
        assert s.get(FacturaProveedor, d["factura_id"]).estado == "borrador"
        assert s.scalar(select(DocumentoBuzon.datos)) != PDF  # guardado cifrado
    # al confirmarla en el escáner, el buzón la da por hecha
    r = c.post(f"/api/v1/facturas-proveedor/{d['factura_id']}/confirmar", headers=ADMIN, json={"metodo": "medio"})
    assert r.status_code == 200, r.text
    assert c.get("/api/v1/buzon", headers=ADMIN).json()[0]["estado"] == "hecho"
    assert c.get(f"/api/v1/buzon/{d['id']}/archivo", headers=ADMIN).content == PDF


def test_gasto_limpio_se_suma_solo_y_se_puede_deshacer(cliente_api):
    _, n, c = cliente_api
    r = subir(c, {"tipo": "factura_gasto"}, GASTO).json()
    assert r["estado"] == "hecho" and r["tipo"] == "factura_gasto" and r["ruta"] == "2026/T4/Gastos" and r["puede_deshacer"]
    from app.nucleo.facturas import gastos_reales_del_mes
    with n.sesiones() as s:
        assert gastos_reales_del_mes(s, date(2026, 11, 1), date(2026, 11, 30)) == {"suministros": 100}
    assert c.post(f"/api/v1/buzon/{r['id']}/deshacer", headers=ADMIN).json()["estado"] == "revisar"
    with n.sesiones() as s:
        assert gastos_reales_del_mes(s, date(2026, 11, 1), date(2026, 11, 30)) == {}


def test_gasto_que_no_cuadra_queda_por_revisar(cliente_api):
    _, n, c = cliente_api
    r = subir(c, {"tipo": "factura_gasto"}, {**GASTO, "total": 200.0}).json()
    assert r["estado"] == "revisar" and "no coincide" in r["nota"]
    with n.sesiones() as s:
        assert s.scalar(select(FacturaProveedor.estado)) == "borrador"


def test_nomina_va_al_perfil_cifrado_de_su_trabajadora(cliente_api):
    _, n, c = cliente_api
    a, b = con_clave(n)
    with n.sesiones() as s:
        s.get(Profesional, a).nombre = "Marga"
        s.commit()
    r = subir(c, {"tipo": "nomina", "trabajadora": "Margarita Prueba", "mes_nomina": "2026-11", "fecha_documento": "2026-11-30"}).json()
    assert r["estado"] == "hecho" and r["profesional_id"] == a and r["ruta"] == "2026/Laboral"
    assert r["nombre"] == "2026-11 Nómina Marga.pdf"
    with n.sesiones() as s:
        doc = s.scalar(select(DocumentoPersonal))
        assert doc.tipo == "nomina" and doc.mes == "2026-11" and doc.profesional_id == a
    # misma nómina otra vez (otro archivo): no se duplica en el perfil
    r2 = subir(c, {"tipo": "nomina", "trabajadora": "Marga", "mes_nomina": "2026-11"}, contenido=PDF + b"2").json()
    assert r2["estado"] == "duplicada" and "ya tiene" in r2["nota"]


def test_nomina_sin_trabajadora_se_asigna_a_mano(cliente_api):
    _, n, c = cliente_api
    a, _ = con_clave(n)
    r = subir(c, {"tipo": "nomina", "mes_nomina": "2026-10"}).json()
    assert r["estado"] == "revisar" and r["profesional_id"] is None
    r = c.post(f"/api/v1/buzon/{r['id']}/asignar", headers=ADMIN, json={"profesional_id": a}).json()
    assert r["estado"] == "hecho" and r["trabajadora"]
    assert r["ruta"] == "2026/Laboral"


def test_parte_de_baja_crea_la_ausencia_y_sin_clave_no_guarda(cliente_api):
    _, n, c = cliente_api
    a, _ = con_clave(n)
    cl = {"tipo": "parte_baja", "trabajadora": "Marga", "baja_desde": "2026-12-10", "baja_hasta": "2026-12-24"}
    r = subir(c, cl).json()
    assert r["estado"] == "hecho" and r["ruta"] == "2026/Laboral"
    with n.sesiones() as s:
        aus = s.scalar(select(Ausencia))
        assert aus.tipo == "baja" and aus.desde == date(2026, 12, 10) and aus.hasta == date(2026, 12, 24)
    # confirmación de la misma baja (otro archivo): no crea una segunda ausencia
    subir(c, cl, contenido=PDF + b"2")
    with n.sesiones() as s:
        assert len(list(s.scalars(select(Ausencia)))) == 1
    # sin clave de cifrado los documentos de personal no se guardan
    n.cifrador = None
    r = subir(c, cl, contenido=PDF + b"3").json()
    assert r["estado"] == "error" and "NUCLEO_CLAVE_CIFRADO" in r["nota"]
    with n.sesiones() as s:
        assert s.get(DocumentoBuzon, r["id"]).datos == b""


def test_duplicado_y_desconocido(cliente_api):
    _, n, c = cliente_api
    con_clave(n)
    r = subir(c, {"tipo": "otro"}, nombre="foto.pdf").json()
    assert r["estado"] == "revisar" and r["ruta"] == "2026/Otros"
    assert subir(c, {"tipo": "otro"}).json()["duplicado"] is True  # mismo archivo
    assert c.post(f"/api/v1/buzon/{r['id']}/asignar", headers=ADMIN, json={"tipo": "otro"}).json()["estado"] == "hecho"
    subir(c, {"tipo": "factura_gasto"}, GASTO, contenido=PDF + b"g")
    subir(c, {"tipo": "nomina", "trabajadora": "Marga", "mes_nomina": "2026-11"}, contenido=PDF + b"n")
    assert c.get("/api/v1/buzon/trimestre/2026/4.zip", headers=ADMIN).status_code == 404  # sin ZIP: david no los usa


def test_solo_administracion_y_archivos_no_validos(cliente_api):
    _, n, c = cliente_api
    assert c.get("/api/v1/buzon").status_code == 401
    r = subir(c, {"tipo": "otro"}, contenido=b"x", nombre="a.txt", mime="text/plain")
    assert r.status_code == 400


def _pdf(paginas):
    from fpdf import FPDF
    f = FPDF()
    for i in range(paginas):
        f.add_page()
        f.set_font("helvetica", size=12)
        f.cell(0, 10, f"pagina {i + 1}")
    return bytes(f.output())


def test_pdf_con_varios_documentos_se_separa_y_cada_uno_va_a_su_sitio(cliente_api):
    _, n, c = cliente_api
    a, _ = con_clave(n)
    with n.sesiones() as s:
        s.get(Profesional, a).nombre = "Marga"
        s.commit()
    ia = FakeIA([{"tipo": "factura_gasto"}, {"tipo": "nomina", "trabajadora": "Marga", "mes_nomina": "2026-11"}], GASTO,
                segmentos=[{"pagina_desde": 1, "pagina_hasta": 2}, {"pagina_desde": 3, "pagina_hasta": 3}])
    app.dependency_overrides[cliente_claude] = lambda: ia
    r = c.post("/api/v1/buzon/subir", headers=ADMIN, files={"archivo": ("lote.pdf", _pdf(3), "application/pdf")})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["paginas"] == 3 and [d["tipo"] for d in j["documentos"]] == ["factura_gasto", "nomina"]
    assert j["documentos"][1]["estado"] == "hecho" and j["documentos"][0]["estado"] == "hecho"
    from pypdf import PdfReader
    import io
    primero = c.get(f"/api/v1/buzon/{j['documentos'][0]['id']}/archivo", headers=ADMIN).content
    assert len(PdfReader(io.BytesIO(primero)).pages) == 2  # la factura de dos hojas sigue junta
    # repetir el mismo lote no duplica nada
    ia2 = FakeIA([{"tipo": "factura_gasto"}, {"tipo": "nomina"}], GASTO,
                 segmentos=[{"pagina_desde": 1, "pagina_hasta": 2}, {"pagina_desde": 3, "pagina_hasta": 3}])
    app.dependency_overrides[cliente_claude] = lambda: ia2
    r2 = c.post("/api/v1/buzon/subir", headers=ADMIN, files={"archivo": ("lote.pdf", _pdf(3), "application/pdf")}).json()
    assert all(d["duplicado"] for d in r2["documentos"])


def test_pdf_con_separacion_incoherente_se_trata_como_uno(cliente_api):
    _, n, c = cliente_api
    con_clave(n)
    ia = FakeIA({"tipo": "otro"}, segmentos=[{"pagina_desde": 1, "pagina_hasta": 1}, {"pagina_desde": 3, "pagina_hasta": 3}])  # falta la 2
    app.dependency_overrides[cliente_claude] = lambda: ia
    r = c.post("/api/v1/buzon/subir", headers=ADMIN, files={"archivo": ("raro.pdf", _pdf(3), "application/pdf")}).json()
    assert "documentos" not in r and r["tipo"] == "otro"


def test_gastos_del_trimestre_incluyen_producto(cliente_api):
    _, n, c = cliente_api
    con_clave(n)
    f = subir(c, {"tipo": "factura_proveedor"}, FACTURA).json()
    c.post(f"/api/v1/facturas-proveedor/{f['factura_id']}/confirmar", headers=ADMIN, json={})
    subir(c, {"tipo": "factura_gasto"}, GASTO, contenido=PDF + b"g")
    g = c.get("/api/v1/buzon/gastos/2026/4", headers=ADMIN).json()
    assert g["productos"] == 150.0 and g["total"] == 250.0
    assert {x["categoria"] for x in g["categorias"]} == {"Productos y consumibles", "Luz, agua, teléfono e internet"}
    assert c.get("/api/v1/buzon/gastos/2026/5", headers=ADMIN).status_code == 400


def test_misma_fecha_numero_y_proveedor_es_duplicada_y_no_se_contabiliza(cliente_api):
    _, n, c = cliente_api
    con_clave(n)
    from app.nucleo.facturas import gastos_reales_del_mes
    primera = subir(c, {"tipo": "factura_gasto"}, GASTO).json()
    assert primera["estado"] == "hecho"
    otra = subir(c, {"tipo": "factura_gasto"}, GASTO, contenido=PDF + b"otra copia").json()
    assert otra["estado"] == "duplicada" and "No se ha contabilizado" in otra["nota"] and otra["factura_id"] is None
    with n.sesiones() as s:
        assert gastos_reales_del_mes(s, date(2026, 11, 1), date(2026, 11, 30)) == {"suministros": 100}
        assert len(s.scalars(select(FacturaProveedor)).all()) == 1
    # producto duplicado de una ya registrada (aunque siga en borrador): tampoco hay segundo borrador
    subir(c, {"tipo": "factura_proveedor"}, FACTURA, contenido=PDF + b"p1")
    dup = subir(c, {"tipo": "factura_proveedor"}, FACTURA, contenido=PDF + b"p2").json()
    assert dup["estado"] == "duplicada"
    with n.sesiones() as s:
        assert len(s.scalars(select(FacturaProveedor)).all()) == 2


def test_nomina_apellidos_primero_y_mes_en_texto_se_resuelve_sola(cliente_api):
    _, n, c = cliente_api
    a, _ = con_clave(n)
    with n.sesiones() as s:
        s.get(Profesional, a).nombre = "Marga"
        s.commit()
    r = subir(c, {"tipo": "nomina", "trabajadora": "PÉREZ GARCÍA, MARGA", "mes_nomina": "Noviembre 2026"}).json()
    assert r["estado"] == "hecho" and r["profesional_id"] == a and r["nombre"] == "2026-11 Nómina Marga.pdf"
    # sin mes legible: se toma el de la fecha del documento
    r = subir(c, {"tipo": "nomina", "trabajadora": "Marga", "fecha_documento": "2026-10-31"}, contenido=PDF + b"x").json()
    assert r["estado"] == "hecho" and r["nombre"] == "2026-10 Nómina Marga.pdf"


def test_reintentar_resuelve_nominas_atascadas(cliente_api):
    _, n, c = cliente_api
    a, _ = con_clave(n)
    r = subir(c, {"tipo": "nomina", "trabajadora": "Nadie Conocido", "mes_nomina": "2026-09"}).json()
    assert r["estado"] == "revisar" and "Nadie Conocido" in r["nota"]
    with n.sesiones() as s:
        s.get(Profesional, a).nombre = "Nadie"
        s.commit()
    assert c.post("/api/v1/buzon/reintentar", headers=ADMIN).json() == {"revisados": 1, "resueltos": 1}
