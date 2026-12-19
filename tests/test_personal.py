"""Perfil de la trabajadora: días de vacaciones, datos y documentos cifrados, permisos y registro de accesos."""
from datetime import date

from sqlalchemy import select

from app.nucleo.cifrado import Cifrador
from app.nucleo.modelos import DocumentoPersonal, Profesional
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

PDF = b"%PDF-1.4 parte de baja de prueba"


def _dos(n):
    n.sync.profesionales()
    n.cifrador = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    with n.sesiones() as s:
        ids = [x for x in s.scalars(select(Profesional.id).order_by(Profesional.id).limit(2))]
    return ids


def test_perfil_cuenta_dias_y_datos_cifrados(cliente_api):
    _, n, c = cliente_api
    a, b = _dos(n)
    anio = date.today().year
    c.post("/api/v1/ausencias", headers=ADMIN, json={"profesional_id": a, "desde": f"{anio}-08-01", "hasta": f"{anio}-08-10", "tipo": "vacaciones"})
    c.post("/api/v1/ausencias", headers=ADMIN, json={"profesional_id": a, "desde": f"{anio}-03-02", "hasta": f"{anio}-03-02", "tipo": "asuntos"})
    r = c.put(f"/api/v1/personal/{a}", headers=ADMIN, json={"dias_vacaciones": 30, "dias_asuntos": 2,
              "datos": {"nif": "12345678Z", "telefono": "600111222", "contrato": "Indefinido"}})
    assert r.status_code == 200
    p = c.get(f"/api/v1/personal/{a}", headers=ADMIN).json()
    assert p["usados"]["vacaciones"] == 10 and p["quedan_vacaciones"] == 20 and p["quedan_asuntos"] == 1
    assert p["datos"]["nif"] == "12345678Z"
    # En la base de datos el NIF no está en claro
    from app.nucleo.modelos import PerfilPersonal
    with n.sesiones() as s:
        assert "12345678Z" not in s.scalar(select(PerfilPersonal.datos_cifrados))
    lista = c.get("/api/v1/personal", headers=ADMIN).json()
    assert next(x for x in lista if x["profesional_id"] == a)["vacaciones_usadas"] == 10


def test_documento_cifrado_permisos_y_registro(cliente_api):
    _, n, c = cliente_api
    a, b = _dos(n)
    r = c.post(f"/api/v1/personal/{a}/documentos", headers=ADMIN, data={"tipo": "baja", "titulo": "Parte de baja"},
               files={"archivo": ("parte.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text
    doc = r.json()["id"]
    with n.sesiones() as s:
        guardado = s.get(DocumentoPersonal, doc).datos_cifrados
    assert PDF not in bytes(guardado)
    assert c.get(f"/api/v1/personal/{a}/documentos/{doc}", headers=ADMIN).content == PDF
    # Tipos raros y vacíos fuera
    assert c.post(f"/api/v1/personal/{a}/documentos", headers=ADMIN, files={"archivo": ("x.exe", b"MZ", "application/x-msdownload")}).status_code == 400
    # Empleada: ve lo suyo, no lo de otra, no sube ni borra
    crear(c, "ana")
    with n.sesiones() as s:
        from app.nucleo.modelos import Usuaria
        u = s.scalar(select(Usuaria).where(Usuaria.usuario == "ana"))
        u.profesional_id = a
        s.commit()
    h = entrar(c, "ana")
    assert c.get(f"/api/v1/personal/{a}/documentos/{doc}", headers=h).content == PDF
    assert c.get(f"/api/v1/personal/{b}", headers=h).status_code == 403
    assert [x["profesional_id"] for x in c.get("/api/v1/personal", headers=h).json()] == [a]
    assert c.post(f"/api/v1/personal/{a}/documentos", headers=h, files={"archivo": ("p.pdf", PDF, "application/pdf")}).status_code == 403
    assert c.delete(f"/api/v1/personal/{a}/documentos/{doc}", headers=h).status_code == 403
    assert c.get(f"/api/v1/personal/{a}/accesos", headers=h).status_code == 403
    # Registro
    log = c.get(f"/api/v1/personal/{a}/accesos", headers=ADMIN).json()
    assert {x["usuaria"] for x in log} >= {"Administración"} and any("abrir documento" in x["que"] for x in log)
    assert any(x["usuaria"] != "Administración" for x in log)
    assert c.delete(f"/api/v1/personal/{a}/documentos/{doc}", headers=ADMIN).status_code == 200


def test_sin_clave_de_cifrado_no_guarda(cliente_api):
    _, n, c = cliente_api
    n.sync.profesionales()
    n.cifrador = None
    with n.sesiones() as s:
        a = s.scalar(select(Profesional.id))
    assert c.post(f"/api/v1/personal/{a}/documentos", headers=ADMIN, files={"archivo": ("p.pdf", PDF, "application/pdf")}).status_code == 503
    assert c.put(f"/api/v1/personal/{a}", headers=ADMIN, json={"datos": {"nif": "1"}}).status_code == 503
    assert c.put(f"/api/v1/personal/{a}", headers=ADMIN, json={"dias_vacaciones": 22}).status_code == 200


def test_importar_excel_empareja_y_cifra(cliente_api):
    import io
    from openpyxl import Workbook
    _, n, c = cliente_api
    a, b = _dos(n)
    with n.sesiones() as s:
        s.get(Profesional, a).nombre = "Marga"
        s.commit()
    wb = Workbook()
    ws = wb.active
    ws.append(["Puesto", "Nombre", "Apellido", "d.n.i.", "telefono", "F. Alta", "correo electronico", "Numero de Cuenta", "c.postal", "nacimiento"])
    # Datos inventados
    ws.append(["Peluquera", "Margarita", "Prueba Ficticia", "00.000.000-T", 600000000, None, "ficticia@example.com", "ES00 0000 0000 0000 0000 0000", 1006, date(1990, 1, 2)])
    ws.append(["Otra", "Zzz", "Nadie", "1", 1, None, None, None, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    r = c.post("/api/v1/personal/importar/leer", headers=ADMIN, files={"archivo": ("d.xlsx", buf.getvalue(), "application/octet-stream")}).json()
    assert r["filas"][0]["profesional_id"] == a and r["filas"][1]["profesional_id"] is None
    d = r["filas"][0]["datos"]
    assert d["nif"] == "00000000T" and d["telefono"] == "600000000" and d["fecha_nacimiento"] == "1990-01-02" and d["codigo_postal"] == "01006"
    assert c.put("/api/v1/personal/importar", headers=ADMIN, json=[{"profesional_id": a, "datos": d}]).status_code == 200
    p = c.get(f"/api/v1/personal/{a}", headers=ADMIN).json()["datos"]
    assert p["nif"] == "00000000T" and p["iban"].startswith("ES00")
    from app.nucleo.modelos import PerfilPersonal
    with n.sesiones() as s:
        assert "00000000T" not in s.scalar(select(PerfilPersonal.datos_cifrados))


def test_nomina_informe_y_publicacion(cliente_api):
    _, n, c = cliente_api
    a, b = _dos(n)
    crear(c, "ana")
    with n.sesiones() as s:
        from app.nucleo.modelos import Usuaria
        s.scalar(select(Usuaria).where(Usuaria.usuario == "ana")).profesional_id = a
        s.commit()
    h = entrar(c, "ana")
    assert c.put(f"/api/v1/personal/{a}/nominas/2026-09", headers=ADMIN, json={
        "bruto": 1886.5, "ss_empresa": 620.66, "gastos_centro": 1940.34, "publicado": False}).status_code == 200
    assert c.put(f"/api/v1/personal/{a}/nominas/2026-13", headers=ADMIN, json={}).status_code == 400
    r = c.post(f"/api/v1/personal/{a}/documentos", headers=ADMIN, data={"tipo": "nomina", "mes": "2026-09"},
               files={"archivo": ("n.pdf", PDF, "application/pdf")})
    assert r.status_code == 200 and r.json()["mes"] == "2026-09"
    doc = r.json()["id"]
    inf = c.get(f"/api/v1/personal/{a}/informe?mes=2026-09", headers=ADMIN).json()
    assert inf["rentabilidad"]["coste"] == 4447.5 and inf["produccion"] == 0
    # Sin publicar, ella no ve ni el informe ni la nómina
    assert c.get(f"/api/v1/personal/{a}/informe?mes=2026-09", headers=h).status_code == 403
    assert c.get(f"/api/v1/personal/{a}/documentos/{doc}", headers=h).status_code == 403
    assert c.get(f"/api/v1/personal/{a}", headers=h).json()["nominas"] == []
    c.put(f"/api/v1/personal/{a}/nominas/2026-09", headers=ADMIN, json={"bruto": 1886.5, "publicado": True})
    assert c.get(f"/api/v1/personal/{a}/informe?mes=2026-09", headers=h).status_code == 200
    assert c.get(f"/api/v1/personal/{a}/documentos/{doc}", headers=h).content == PDF
    ver = c.get(f"/api/v1/personal/{a}", headers=h).json()
    assert [x["mes"] for x in ver["nominas"]] == ["2026-09"] and "bruto" not in ver["nominas"][0]


def test_informe_cuenta_produccion_por_familia(cliente_api):
    from datetime import datetime, timezone
    from decimal import Decimal
    from app.nucleo.modelos import LineaVenta, Venta
    _, n, c = cliente_api
    a, b = _dos(n)
    f = datetime(2026, 9, 10, 10, 0, tzinfo=timezone.utc)
    with n.sesiones() as s:
        v = Venta(ticket="T1", fecha=f, total=Decimal("121"), cobrada_por_id=a)
        v.lineas = [LineaVenta(concepto="Cera piernas", categoria="Cera Mujer", realizada_por_id=a, total=Decimal("100"), tipo="servicio"),
                    LineaVenta(concepto="Champú", realizada_por_id=a, total=Decimal("21"), tipo="producto")]
        w = Venta(ticket="T2", fecha=f, total=Decimal("100"), cobrada_por_id=b)
        w.lineas = [LineaVenta(concepto="Manicura", categoria="Manos", realizada_por_id=b, total=Decimal("100"), tipo="servicio"),
                    LineaVenta(concepto="Bono presoterapia", realizada_por_id=b, total=Decimal("120"), tipo="bono")]
        s.add_all([v, w])
        s.commit()
    r = c.get(f"/api/v1/personal/{a}/informe?mes=2026-09", headers=ADMIN).json()
    assert r["produccion"] == 121 and r["sin_iva"] == 100 and r["familias"][0]["concepto"] == "Cera Mujer"
    assert r["centro"] == 221 and r["peso_centro"] == 54.8 and r["producto_pct"] == 17.4
    rb = c.get(f"/api/v1/personal/{b}/informe?mes=2026-09", headers=ADMIN).json()
    assert rb["produccion"] == 100 and rb["ventas"] == 220 and rb["bonos"][0]["importe"] == 120


def test_comision_por_tramos_y_gatillo(cliente_api):
    from datetime import datetime, timezone
    from decimal import Decimal
    from app.nucleo.modelos import LineaVenta, Venta
    _, n, c = cliente_api
    a, b = _dos(n)
    f = datetime(2026, 9, 10, 10, 0, tzinfo=timezone.utc)
    with n.sesiones() as s:
        v = Venta(ticket="T1", fecha=f, total=Decimal("1100"), cobrada_por_id=a)
        v.lineas = [LineaVenta(concepto="Cera", categoria="Cera", realizada_por_id=a, total=Decimal("1100"), tipo="servicio")]
        s.add(v)
        s.commit()
    put = lambda centro: c.put(f"/api/v1/personal/{a}/nominas/2026-09", headers=ADMIN,
                               json={"objetivo_centro": centro, "objetivo_individual": 1000})
    put(1000)
    cm = c.get(f"/api/v1/personal/{a}/informe?mes=2026-09", headers=ADMIN).json()["comision"]
    assert cm["centro_llega"] and cm["pct"] == 1.5 and cm["importe"] == 16.5  # +10 %: 1,5 % de 1.100
    put(5000)
    cm = c.get(f"/api/v1/personal/{a}/informe?mes=2026-09", headers=ADMIN).json()["comision"]
    assert not cm["centro_llega"] and cm["importe"] == 0 and cm["falta_centro"] == 3900
