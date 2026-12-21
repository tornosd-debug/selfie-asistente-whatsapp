"""Histórico de Flowww: importación, emparejado prudente, totales y cadena única de migraciones."""
from __future__ import annotations

import gzip
import io
import json
import re
import time
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.nucleo.flowww import _leer_paquete, cargar, historial_de, normalizar_equipo, repartir_enero_2022, resumen
from app.nucleo.modelos import (Categoria, Clienta, FlowwwClienta, FlowwwEquivalencia, FlowwwLinea, LineaVenta,
                                Profesional, Servicio, Venta)
from tests.test_equipo import ADMIN
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401


def L(ticket, fecha, cliente, producto="Axilas (M)", total=10.0, **extra):
    return dict(ticket=ticket, anio=int(fecha[:4]), hora="10:30:00", fecha=fecha, cliente=cliente, familia="02. Cera Mujer", producto=producto,
                tipo="Servicio sin parámetros", unidades=1, total=total, base=total / 1.21, iva=total - total / 1.21,
                vendedor="4 MAITE", profesional="3 ROCIO", sesion=1, rect=False, **extra)


def paquete():
    clientas = [
        dict(id=1, nombre="Elvira", apellido1="Sanchez", email="elvira@x.es", movil="600000001", en_listado=True),
        dict(id=2, nombre="Lucy", apellido1="Gil", email="", movil="600000002", nacimiento="1990-01-01", en_listado=True),
        dict(id=3, nombre="Marta", apellido1="Sanz", email="", movil="600000003", nacimiento="1975-05-05", en_listado=True),
        dict(id=4, nombre="Ana", apellido1="Mora", email="", movil="", en_listado=False),
        dict(id=5, nombre="Pepa", apellido1="Nueva", email="", movil="", en_listado=False),
        dict(id=6, nombre="Rosa", apellido1="Unica", email="", movil="600000006", en_listado=True),
    ]
    lineas = [L("1T/1", "2022-02-01", 1), L("1T/1", "2022-02-01", 1, "Cejas", 5.0), L("1T/2", "2023-03-01", 1, total=20.0),
              L("ESVA01SR/1", "2022-03-02", 1, "erroneo", -5.0), L("1T/3", "2022-02-02", 2), L("1T/4", "2022-02-03", 6)]
    serie = [dict(anio=2022, mes=m, importe=1000.0 + m) for m in range(1, 13)] + \
            [dict(anio=2023, mes=m, importe=999.0, fiscal=True) for m in range(1, 13)] + \
            [dict(anio=2020, mes=4, importe=None, nota="covip")]
    return dict(formato="flowww-1", clientas=clientas, lineas=lineas, pagos=[], serie=serie, familias=[])


def fichas(n):
    with n.sesiones() as s:
        filas = [
            Clienta(nombre="Elvira", apellido1="Sanchez", email="ELVIRA@x.es", movil_normalizado="34600000099"),
            Clienta(nombre="Lucía", apellido1="Gil", fecha_nacimiento=date(1990, 1, 1), movil_normalizado="34600000002"),
            Clienta(nombre="Marta", apellido1="Sanz", fecha_nacimiento=date(1975, 5, 5), movil_normalizado="34600000003"),
            Clienta(nombre="Lola", apellido1="Sanz", fecha_nacimiento=date(2003, 2, 2), movil_normalizado="34600000003"),
            Clienta(nombre="Ana", apellido1="Mora"), Clienta(nombre="Rosa", apellido1="Unica",
                                                              movil_normalizado="34600000006")]
        s.add_all(filas)
        s.commit()
        return [f.id for f in filas]


def test_alias_de_equipo():
    assert normalizar_equipo("3 ROCIO") == normalizar_equipo("RRRROCIO") == "ROCIO"
    assert normalizar_equipo("5 LUCIA") != normalizar_equipo("9 LUCY")
    assert normalizar_equipo("2 DAVID,4 MAITE") == "DAVID, MAITE"
    assert normalizar_equipo(None) == ""


def test_lee_paquete_gz_y_rechaza_otros():
    crudo = json.dumps(paquete()).encode()
    assert _leer_paquete(gzip.compress(crudo))["formato"] == "flowww-1"
    try:
        _leer_paquete(b"{}")
    except ValueError:
        pass
    else:
        raise AssertionError("debía rechazar un JSON que no es de Flowww")


def test_emparejado_prudente(cliente_api):
    _, n, _ = cliente_api
    elvira, lucia, marta, lola, ana, rosa = fichas(n)
    with n.sesiones() as s:
        cifras = cargar(s, paquete())
    assert cifras["clientas"] == 6 and cifras["lineas"] == 6
    with n.sesiones() as s:
        f = {x.id_flowww: x for x in s.scalars(select(FlowwwClienta))}
    # Email (sin mayúsculas) y mismo nombre: segura, aunque el móvil sea otro
    assert f[1].estado == "vinculada" and f[1].clienta_id == elvira
    # Lucy no es Lucía, aunque compartan apellido, nacimiento y teléfono: no se une
    assert f[2].estado != "vinculada" and f[2].clienta_id is None
    # Teléfono compartido por una madre y una hija: la fecha de nacimiento decide
    assert f[3].estado == "vinculada" and f[3].clienta_id == marta
    # Solo el nombre no une, aunque sea el único: no hay vinculación segura
    assert f[4].estado != "vinculada" and f[4].clienta_id is None
    assert f[5].estado == "sin_vincular" and f[5].motivo == "sin coincidencia"
    # Teléfono único a cada lado y mismo nombre y primer apellido: es ella
    assert f[6].estado == "vinculada" and f[6].clienta_id == rosa


def test_reimportar_respeta_la_decision_manual_y_no_duplica(cliente_api):
    _, n, _ = cliente_api
    *_, ana, _ = fichas(n)
    with n.sesiones() as s:
        cargar(s, paquete())
    with n.sesiones() as s:
        f = s.get(FlowwwClienta, 4)
        f.clienta_id, f.estado, f.manual, f.revisada_por = ana, "vinculada", True, "Carmen"
        s.commit()
    with n.sesiones() as s:
        cargar(s, paquete())
        assert s.scalar(select(FlowwwClienta).where(FlowwwClienta.id_flowww == 4)).clienta_id == ana
        assert len(list(s.scalars(select(FlowwwLinea)))) == 6
        assert historial_de(s, ana)["vinculada"] is True and historial_de(s, ana)["por_anio"] == []


def test_totales_tickets_unicos_y_serie_sin_fiscal(cliente_api):
    _, n, _ = cliente_api
    fichas(n)
    with n.sesiones() as s:
        cargar(s, paquete())
        r = {a["anio"]: a for a in resumen(s)["anios"]}
        # 2022: 5 líneas, 4 tickets (1T/1 tiene dos líneas; la rectificativa cuenta por su número) → importe = suma de líneas
        assert r[2022]["tickets"] == 4 and r[2022]["tickets_importe"] == 30.0
        assert r[2022]["serie"] == sum(1000 + m for m in range(1, 13))
        # 2023: la serie «fiscal» no se usa para la serie de ventas
        assert r[2023]["serie"] is None and r[2023]["solo_fiscal"] is True and r[2023]["tickets_importe"] == 20.0
        assert 2020 not in r  # abril de 2020 («covip») queda sin importe
        h = historial_de(s, [x.clienta_id for x in s.scalars(select(FlowwwClienta)) if x.id_flowww == 1][0])
        assert h["por_anio"][0]["tickets"] == 2 and h["por_anio"][0]["total"] == 10.0 + 5.0 - 5.0


def test_enero_2022_conserva_el_total_al_centimo(cliente_api):
    _, n, _ = cliente_api
    fichas(n)
    p = paquete()
    p["serie"][0]["importe"] = 15470.0
    with n.sesiones() as s:
        cargar(s, p)
        dias = repartir_enero_2022(s)
    assert dias and round(sum(d["importe"] for d in dias), 2) == 15470.0
    assert all(date.fromisoformat(d["fecha"]).month == 1 for d in dias)


def test_api_importar_revisar_y_historial(cliente_api):
    _, n, c = cliente_api
    elvira, *_ = fichas(n)
    assert c.get("/api/v1/flowww/resumen").status_code == 401
    datos = gzip.compress(json.dumps(paquete()).encode())
    r = c.post("/api/v1/importar/flowww", headers=ADMIN, files={"archivo": ("flowww.json.gz", io.BytesIO(datos))})
    assert r.status_code == 202, r.text
    for _ in range(100):
        estado = c.get("/api/v1/importar/flowww", headers=ADMIN).json()
        if estado and estado[0]["fin"]:
            break
        time.sleep(0.1)
    assert estado[0]["ok"] is True, estado
    assert c.get("/api/v1/flowww/resumen", headers=ADMIN).json()["clientas"]["vinculada"] >= 2
    h = c.get(f"/api/v1/flowww/clientas/{elvira}/historial", headers=ADMIN).json()
    assert h["vinculada"] is True and h["ultima_visita"] == "2023-03-01"
    cola = c.get("/api/v1/flowww/revision", headers=ADMIN).json()
    assert cola, "Lucy/Lucía y la ficha sin móvil deben quedar para revisión o como posible familiar"
    d = c.post(f"/api/v1/flowww/revision/{cola[0]['id_flowww']}", headers=ADMIN, json={"accion": "no_es_la_misma"})
    assert d.json()["estado"] == "sin_vincular"
    assert c.get("/api/v1/flowww/enero-2022", headers=ADMIN).status_code == 200


def test_migraciones_forman_una_sola_cadena():
    """Dos migraciones con el mismo número o con el mismo padre tumbaron producción: aquí se vigila."""
    carpeta = Path(__file__).resolve().parent.parent / "app/nucleo/migraciones/versions"
    revs: dict[str, str | None] = {}
    for f in carpeta.glob("*.py"):
        texto = f.read_text()
        rev = re.search(r"^revision = '(\w+)'", texto, re.M).group(1)
        down = re.search(r"^down_revision = (?:'(\w+)'|None)", texto, re.M).group(1)
        assert rev not in revs, f"revisión repetida: {rev}"
        revs[rev] = down
    hijos = [d for d in revs.values() if d]
    assert len(hijos) == len(set(hijos)), "dos migraciones cuelgan de la misma"
    cabezas = set(revs) - set(hijos)
    assert len(cabezas) == 1, f"hay varias cabezas: {cabezas}"
    assert sum(1 for d in revs.values() if d is None) == 1
    assert all(d in revs for d in revs.values() if d)


def test_ventas_de_flowww_son_ventas_normales(cliente_api):
    _, n, c = cliente_api
    elvira, *_ = fichas(n)
    with n.sesiones() as s:
        cera = Categoria(nombre="Cera Mujer")
        s.add(cera)
        s.flush()
        s.add_all([Servicio(nombre="Axilas (M)", categoria_id=cera.id), Servicio(nombre="Cejas con hilo", categoria_id=cera.id),
                   Profesional(nombre="Maite"), Profesional(nombre="David")])
        s.commit()
    p = paquete()
    p["lineas"][3]["rect"] = True  # la rectificativa (serie SR)
    p["lineas"] += [dict(L("1T/1", "2023-01-05", 3, producto="Cejas diseño hilo", total=6.0), vendedor="2 DAVID,4 MAITE",
                         profesional="9 LUCY")]
    with n.sesiones() as s:
        cifras = cargar(s, p)
        # El mismo nº de ticket (1T/1) en dos años no choca
        ventas = {v.ticket: v for v in s.scalars(select(Venta).where(Venta.origen == "flowww"))}
        assert {"FW-2022-1T/1", "FW-2023-1T/1", "FW-2023-1T/2", "R-FW-2022-ESVA01SR/1"} <= set(ventas)
        v = ventas["FW-2022-1T/1"]
        assert len(v.lineas) == 2 and float(v.total) == 15.0 and v.clienta_id == elvira
        assert v.fecha.hour == 10 and v.origen == "flowww"
        # Servicio exacto enlazado; «Cejas diseño hilo» solo se propone (similar) y queda sin enlazar hasta confirmar
        assert v.lineas[0].servicio_id is not None and v.lineas[0].tipo == "servicio"
        otra = ventas["FW-2023-1T/1"]
        assert otra.lineas[0].servicio_id is None
        # Maite existente se reutiliza; DAVID es el peluquero (no la ficha David); Lucy no es Lucía
        nombres = {pr.nombre: pr for pr in s.scalars(select(Profesional))}
        assert v.lineas[0].realizada_por_id == nombres["Rocío"].id and not nombres["Rocío"].activa
        assert otra.cobrada_por_id == nombres["David (peluquero Flowww)"].id != nombres["David"].id
        assert otra.lineas[0].realizada_por_id == nombres["Lucy"].id and "Lucía" not in nombres
        assert v.cobrada_por_id == nombres["Maite"].id
        assert cifras["ventas_creadas"] == len(ventas)
    # Reimportar no duplica
    with n.sesiones() as s:
        cargar(s, p)
        assert len(list(s.scalars(select(Venta).where(Venta.origen == "flowww")))) == len(ventas)
        assert len(list(s.scalars(select(LineaVenta)))) == len(p["lineas"])
    # Confirmar la equivalencia dudosa la enlaza en las líneas ya creadas
    pend = c.get("/api/v1/flowww/equivalencias", headers=ADMIN).json()
    dudosa = next(e for e in pend if e["producto"] == "Cejas diseño hilo")
    assert dudosa["propuesta"]["nombre"] == "Cejas con hilo"
    assert c.post(f"/api/v1/flowww/equivalencias/{dudosa['id']}", headers=ADMIN,
                  json={"servicio_id": dudosa["propuesta"]["id"]}).json()["ok"]
    with n.sesiones() as s:
        assert s.scalar(select(Venta).where(Venta.ticket == "FW-2023-1T/1")).lineas[0].servicio_id == dudosa["propuesta"]["id"]
    # La decisión manual sobrevive a una nueva importación
    with n.sesiones() as s:
        cargar(s, p)
        assert s.scalar(select(Venta).where(Venta.ticket == "FW-2023-1T/1")).lineas[0].servicio_id == dudosa["propuesta"]["id"]


def test_rechaza_paquete_sin_anio_de_ticket(cliente_api):
    _, n, _ = cliente_api
    p = paquete()
    for r in p["lineas"]:
        r.pop("anio")
    with n.sesiones() as s:
        try:
            cargar(s, p)
        except ValueError as e:
            assert "Paquete antiguo" in str(e)
        else:
            raise AssertionError("debía rechazar el paquete sin año")


def test_columnas_caben_los_datos_reales_de_flowww():
    """En producción (PostgreSQL) un texto largo falla: familia llegó a 159 letras y producto a 293."""
    from app.nucleo.flowww import familia_olivia
    assert FlowwwLinea.__table__.c.familia.type.length >= 159 and FlowwwLinea.__table__.c.producto.type.length >= 293
    assert FlowwwEquivalencia.__table__.c.familia.type.length >= 159
    assert FlowwwEquivalencia.__table__.c.producto.type.length >= 293
    assert familia_olivia("01. Laser Mujer,01. Laser Mujer,6 PROMOCIONES y OTROS") == "Laser Mujer"


def test_servicios_destino_agrupados_por_familia(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        a, b = Categoria(nombre="Manos"), Categoria(nombre="Cera Mujer")
        s.add_all([a, b])
        s.flush()
        s.add_all([Servicio(nombre="Manicura", categoria_id=a.id), Servicio(nombre="Axilas (M)", categoria_id=b.id),
                   Servicio(nombre="Antiguo", categoria_id=b.id, activo=False)])
        s.commit()
    r = c.get("/api/v1/flowww/servicios-destino", headers=ADMIN).json()
    assert [(x["familia"], x["nombre"]) for x in r] == [("Cera Mujer", "Axilas (M)"), ("Manos", "Manicura")]


def test_erratas_se_dan_por_iguales_pero_lucy_no_es_lucia(cliente_api):
    _, n, _ = cliente_api
    with n.sesiones() as s:
        cat = Categoria(nombre="Cera Mujer")
        s.add(cat)
        s.flush()
        s.add_all([Servicio(nombre="Cejas con hilo", categoria_id=cat.id),
                   Clienta(nombre="Esperanza", apellido1="Rodríguez", email="espe@x.es"),
                   Clienta(nombre="Lucía", apellido1="Gil", movil_normalizado="34600000077",
                           fecha_nacimiento=date(1990, 1, 1)),
                   Clienta(nombre="Carmen", apellido1="Ortiz", fecha_nacimiento=date(1980, 3, 3))])
        s.commit()
    p = paquete()
    p["clientas"] = [
        # Errata en el nombre y el apellido, mismo email: es ella
        dict(id=10, nombre="Esperansa", apellido1="Rodriguez", email="espe@x.es", movil="", en_listado=True),
        # Lucy con el teléfono y nacimiento de Lucía: nunca se igualan
        dict(id=11, nombre="Lucy", apellido1="Gil", email="", movil="600000077", nacimiento="1990-01-01"),
        # Mismo nacimiento y nombre casi igual, sin email ni teléfono: es ella
        dict(id=12, nombre="Carmem", apellido1="Ortis", email="", movil="", nacimiento="1980-03-03")]
    p["lineas"] = [L("1T/1", "2022-02-01", 10, producto="Cejas con hilos")]
    with n.sesiones() as s:
        cargar(s, p)
        f = {x.id_flowww: x for x in s.scalars(select(FlowwwClienta))}
        assert f[10].estado == "vinculada" and f[12].estado == "vinculada"
        assert f[11].estado != "vinculada" and f[11].clienta_id is None
        # El servicio con una letra de más se enlaza sin preguntar
        v = s.scalar(select(Venta).where(Venta.ticket == "FW-2022-1T/1"))
        assert v.lineas[0].servicio_id is not None
        e = s.scalar(select(FlowwwEquivalencia))
        assert e.metodo == "casi" and not e.confirmada


def test_nombre_y_dos_apellidos_es_la_misma_con_letras_y_acentos():
    from app.nucleo.flowww import _mismo_nombre_completo as m

    def c(n, a1, a2, nac=None):
        return Clienta(nombre=n, apellido1=a1, apellido2=a2, fecha_nacimiento=nac)
    base = c("Inmaculada", "Fernández", "Gómez")
    assert m(base, c("Inmaculada", "Fernandez", "Gomez"))          # acentos
    assert m(base, c("Inmaculda", "Fernandez", "Gomes"))           # 1-2 letras
    assert not m(base, c("Inmaculada", "Fernandez", "Gil"))        # otro apellido
    assert not m(base, c("Inmaculada", "Fernandez", ""))           # falta el 2.º apellido
    assert not m(c("Lucy", "Gil", "Perez"), c("Lucía", "Gil", "Perez"))   # Lucy ≠ Lucía
    assert not m(c("María", "Gil", "Perez"), c("Mario", "Gil", "Perez"))
    assert not m(base, c("Inmaculada", "Fernandes", "Gomas"))      # 3 letras en total
    a, b = c("Inmaculada", "Fernandez", "Gomez", date(1990, 1, 1)), c("Inmaculada", "Fernandez", "Gomez", date(1991, 1, 1))
    assert not m(a, b)                                             # nacimientos distintos


def test_no_asignar_saca_el_servicio_de_pendientes_y_se_deshace(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        cargar(s, paquete())
    pend = c.get("/api/v1/flowww/equivalencias", headers=ADMIN).json()
    assert pend
    antes = c.get("/api/v1/flowww/contadores", headers=ADMIN).json()
    assert antes["servicios_por_confirmar"] == len(pend)
    eid = pend[0]["id"]
    assert c.post(f"/api/v1/flowww/equivalencias/{eid}", json={"servicio_id": None}, headers=ADMIN).status_code == 200
    despues = c.get("/api/v1/flowww/contadores", headers=ADMIN).json()
    assert despues["servicios_por_confirmar"] == antes["servicios_por_confirmar"] - 1
    assert despues["servicios_sin_equivalencia"] == 1
    assert [x["id"] for x in c.get("/api/v1/flowww/equivalencias?solo=sin_asignar", headers=ADMIN).json()] == [eid]
    assert c.post(f"/api/v1/flowww/equivalencias/{eid}/reabrir", headers=ADMIN).status_code == 200
    assert c.get("/api/v1/flowww/contadores", headers=ADMIN).json()["servicios_por_confirmar"] == antes["servicios_por_confirmar"]


def test_revision_por_lotes(cliente_api):
    _, n, c = cliente_api
    fichas(n)
    with n.sesiones() as s:
        cargar(s, paquete())
    cola = c.get("/api/v1/flowww/revision", headers=ADMIN).json()
    assert cola
    r = c.post("/api/v1/flowww/revision-lote", headers=ADMIN, json={"decisiones": [
        {"id_flowww": x["id_flowww"], "accion": "no_es_la_misma"} for x in cola] + [{"id_flowww": 99999, "accion": "vincular"}]})
    assert r.json() == {"ok": True, "hechas": len(cola), "saltadas": 1}
    assert c.get("/api/v1/flowww/revision", headers=ADMIN).json() == []


def test_email_de_relleno_repetido_no_empareja_y_se_puede_reemparejar(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        rita = Clienta(nombre="Rita", apellido1="Delgado", apellido2="Fraile", email="a@gmail.com")
        s.add(rita)
        s.commit()
    pq = paquete()
    pq["clientas"] += [dict(id=100 + i, nombre=nom, apellido1="Otra", email="a@gmail.com") for i, nom in
                       enumerate(("Noelia", "Mari", "Pili", "Carmen"))]
    with n.sesiones() as s:
        cargar(s, pq)
        s.commit()
    with n.sesiones() as s:
        assert [f.id_flowww for f in s.scalars(select(FlowwwClienta).where(FlowwwClienta.candidata_id.is_not(None)))
                if f.id_flowww >= 100] == []
    assert c.get("/api/v1/flowww/revision", headers=ADMIN).json() == [] or all(
        "mismo email" not in x["motivo"] for x in c.get("/api/v1/flowww/revision", headers=ADMIN).json())
    assert c.post("/api/v1/flowww/reemparejar", headers=ADMIN).status_code == 200
