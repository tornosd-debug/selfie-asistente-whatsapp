"""Consultas con IA en Estadísticas: permisos, reglas de datos (UVA, importes estimados), privacidad y Excel."""

import io
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from openpyxl import load_workbook
from sqlalchemy import select

from app.main import app
from app.nucleo import buscador, consultas
from app.nucleo.buscador import cliente_claude
from app.nucleo.modelos import Clienta, FlowwwLinea, LineaVenta, Profesional, Venta
from tests.test_buscador import FakeClaude, texto, usa
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401 - fixtures

HOY = date.today()
DESDE, HASTA = HOY.replace(day=1).isoformat(), HOY.isoformat()


def con_claude(fake):
    app.dependency_overrides[cliente_claude] = lambda: fake
    buscador._veces.clear()


def datos(n, origen="koibox_json"):
    n.sync.catalogo()
    with n.sesiones() as s:
        marga = s.scalar(select(Profesional).where(Profesional.nombre == "Marga"))
        ana = Clienta(nombre="Ana", apellido1="Ruiz", movil="600000001", acepta_sms=True)
        s.add(ana)
        s.flush()
        momento = datetime.now(timezone.utc) - timedelta(hours=1)
        for ticket, lineas in (("T1", [("Láser piernas", "Láser", "60")]),
                               ("T2", [("Sesión UVA 10", "UVA", "40"), ("Cejas", "Cejas", "20")])):
            v = Venta(ticket=ticket, fecha=momento, clienta_id=ana.id, nombre_clienta="Ana Ruiz", forma_pago="Tarjeta",
                      total=Decimal(sum(Decimal(x[2]) for x in lineas)), origen=origen)
            for concepto, familia, total in lineas:
                v.lineas.append(LineaVenta(concepto=concepto, categoria=familia, realizada_por_id=marga.id,
                                           total=Decimal(total)))
            s.add(v)
        s.add(FlowwwLinea(ticket="F1", fecha=date(2022, 5, 3), familia="Láser", producto="Piernas", tipo="servicio",
                          unidades=Decimal(1), total=Decimal("30"), vendedor="MAITE", profesional="MAITE"))
        s.commit()


def test_solo_administracion(cliente_api):
    _, n, c = cliente_api
    crear(c)
    assert c.post("/api/v1/consultas", json={"texto": "hola"}).status_code == 401
    h = entrar(c)
    assert c.post("/api/v1/consultas", headers=h, json={"texto": "ventas"}).status_code == 403
    assert c.post("/api/v1/consultas/excel", headers=h, json={"columnas": ["a"], "filas": []}).status_code == 403


def test_ventas_por_empleada_excluye_uva_y_avisa_de_importes_estimados(cliente_api):
    _, n, c = cliente_api
    datos(n)
    fake = FakeClaude(usa(("ventas", {"desde": DESDE, "hasta": HASTA, "agrupar_por": ["empleada"]})),
                      usa(("preparar_excel", {"tabla_id": "t1", "titulo": "Ventas por empleada"})),
                      texto("Marga: 80 €."))
    con_claude(fake)
    r = c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "ventas por empleada de este mes en excel",
                                                          "desde": DESDE, "hasta": HASTA}).json()
    assert r["texto"] == "Marga: 80 €."
    t = r["tablas"][0]
    assert t["titulo"] == "Ventas por empleada" and t["columnas"][0] == "Empleada"
    assert t["filas"] == [["Marga", 80.0, 2.0, 2]]  # sin los 40 € de UVA
    assert any("UVA excluido" in x for x in t["notas"]) and any("reparto estimado" in x for x in t["notas"])
    visto = json.loads(fake.pedidos[1]["messages"][-1]["content"][0]["content"])
    assert visto["aviso_estimado"] and visto["total_importe"] == 80.0


def test_totales_por_mes_son_exactos_sin_aviso_y_uva_cuenta(cliente_api):
    _, n, c = cliente_api
    datos(n)
    fake = FakeClaude(usa(("ventas", {"desde": DESDE, "hasta": HASTA, "agrupar_por": ["mes"], "con_iva": True})),
                      texto("Total 120 €."))
    con_claude(fake)
    r = c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "total por mes"}).json()
    assert r["tablas"] == []  # no pidió Excel
    visto = json.loads(fake.pedidos[1]["messages"][-1]["content"][0]["content"])
    assert visto["total_importe"] == 120.0 and visto["aviso_estimado"] is None and visto["filas"][0][1] == 120.0


def test_si_pide_excel_y_la_ia_no_lo_marca_se_ofrece_la_ultima_tabla(cliente_api):
    _, n, c = cliente_api
    datos(n)
    con_claude(FakeClaude(usa(("ventas", {"desde": DESDE, "hasta": HASTA})), texto("Listo.")))
    r = c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "pásamelo a Excel"}).json()
    assert len(r["tablas"]) == 1 and len(r["tablas"][0]["filas"]) == 3  # detalle de líneas


def test_flowww_y_privacidad_del_movil(cliente_api):
    _, n, c = cliente_api
    datos(n)
    fake = FakeClaude(usa(("ventas_flowww", {"desde": "2022-01-01", "hasta": "2023-12-31", "agrupar_por": ["anio"]}),
                          ("clientes_lista", {"lista": "perdidos", "meses": 2, "minimo_visitas": 1})),
                      texto("ok"))
    con_claude(fake)
    c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "flowww por año"})
    salidas = [json.loads(x["content"]) for x in fake.pedidos[1]["messages"][-1]["content"]]
    assert salidas[0]["filas"] == [["2022", 30.0, 1.0, 1]] and salidas[0]["cobertura"][0] == "2022-05-03"
    assert "Móvil" not in salidas[1]["columnas"] and "600000001" not in json.dumps(fake.pedidos[1], ensure_ascii=False)


def test_dimension_invalida_y_limite(cliente_api):
    _, n, c = cliente_api
    fake = FakeClaude(usa(("ventas", {"desde": DESDE, "hasta": HASTA, "agrupar_por": ["dni"]})), texto("No."))
    con_claude(fake)
    c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "por dni"})
    assert "error" in json.loads(fake.pedidos[1]["messages"][-1]["content"][0]["content"])
    con_claude(FakeClaude(*[texto("ok") for _ in range(buscador.POR_MINUTO)]))
    for _ in range(buscador.POR_MINUTO):
        assert c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "hola"}).status_code == 200
    assert c.post("/api/v1/consultas", headers=ADMIN, json={"texto": "hola"}).status_code == 429


def test_excel_valido_sin_formulas(cliente_api):
    _, n, c = cliente_api
    r = c.post("/api/v1/consultas/excel", headers=ADMIN, json={
        "titulo": "Ventas: marzo/2026", "columnas": ["Día", "Cliente", "Importe (con IVA)"],
        "filas": [["2026-03-02", "=HYPERLINK(\"x\")", 12.5]], "notas": ["Aviso"]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb.worksheets[0]
    assert ws["A2"].value == datetime(2026, 3, 2) and ws["B2"].data_type == "s" and ws["C2"].number_format.endswith('"€"')
    assert wb["Notas"]["A2"].value == "Aviso"
    malo = c.post("/api/v1/consultas/excel", headers=ADMIN, json={"columnas": ["a"], "filas": [[{"x": 1}]]})
    assert malo.status_code == 422
