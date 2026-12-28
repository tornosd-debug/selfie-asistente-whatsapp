"""Importación de la copia completa de Koibox en JSON. Datos inventados, con la forma de la API."""
from __future__ import annotations

import gzip
import io
import json
import time
from datetime import date, time as hora

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.nucleo.api import nucleo_actual
from app.nucleo.cifrado import Cifrador
from app.nucleo.importar_json import ImportadorJSON, registros
from app.nucleo.modelos import Cita, Clienta, LineaVenta, Venta
from app.nucleo.nucleo import Nucleo

from tests.test_nucleo import url_de_pruebas

ADMIN = {"Authorization": "Bearer t0k3n"}


def clienta(i, nombre="Ana", movil="600111222", **extra):
    return {"id": i, "created": "2024-01-01T10:00:00+0100", "updated": "2026-11-01T10:00:00+0100",
            "nombre": nombre, "apellido1": "Prueba", "apellido2": None, "dni": "00000000T", "movil": movil,
            "fijo": None, "email": f"{nombre.lower()}@ejemplo.test", "prefijo_tel": "34",
            "informacion_clinica": "Nota de prueba", "is_active": True, "is_agree_notificaciones_sms": True,
            "total_citas_realizadas": 3, "importe_ventas": "120.00", "fecha_ultima_cita_realizada": "2026-10-01",
            "fecha_alta": "2024-01-01", "code": 1000 + i, **extra}


def cita(i, cliente, fecha, servicio=901, estado=(1, "Realizada"), updated="2026-11-02T10:00:00+0100"):
    return {"id": i, "created": updated, "updated": updated, "titulo": "Prueba", "observaciones": None,
            "cliente": {"value": cliente, "text": "Ana Prueba", "movil": "600111222"},
            "user": {"value": 16792, "text": "Marga", "color": "#ff0000"},
            "servicios": [{"id": servicio, "nombre": "Láser piernas", "duracion": "00:45:00", "precio": "60.00",
                           "categoria": {"id": 3, "nombre": "Láser"}, "is_active": True}],
            "fecha": fecha, "hora_inicio": "10:00", "hora_fin": "10:45", "estado": {"id": estado[0], "nombre": estado[1]},
            "origen": "c", "precio": "60.00", "parent": i, "notas": None, "recursos": [{"value": 7, "text": "Cabina 1"}]}


def venta(i, num, cliente, total, lineas, serie=None):
    return {"id": i, "created": "2026-10-01T12:00:00+0200", "fecha": "2026-10-01T12:00:00+0200",
            "assigned_to": {"value": 16792, "text": "Marga"}, "cliente": {"value": cliente, "text": "Ana Prueba"},
            "forma_pago": {"value": 1, "text": "Tarjeta"}, "base_imponible": round(total / 1.21, 2),
            "importe_impuestos": round(total - total / 1.21, 2), "total": total, "num_ticket": num,
            "serie_ticket": serie, "importe_descuento_porcentaje": 0.0, "importe_descuento_moneda": 0.0,
            "is_rectificada": False, "lineas_venta": lineas}


def linea(servicio=None, producto=None):
    return {"id": 1, "assigned_to": {"value": 16681, "text": "Laura"}, "servicio": servicio, "producto": producto,
            "bono": None, "pack": None, "impuesto": {"value": 1, "text": 21.0}}


def archivo(datos, comprimir=False) -> io.BytesIO:
    crudo = json.dumps({str(d["id"]): d for d in datos}).encode()
    return io.BytesIO(gzip.compress(crudo) if comprimir else crudo)


@pytest.fixture
def n(tmp_path):
    return Nucleo(url_de_pruebas(tmp_path), cifrador=Cifrador("x" * 40), api_token="t0k3n")


def test_lee_dict_lista_y_gzip():
    assert [r["id"] for r in registros(archivo([{"id": 1}, {"id": 2}]))] == [1, 2]
    assert [r["id"] for r in registros(io.BytesIO(b'[{"id": 3}]'))] == [3]
    assert [r["id"] for r in registros(archivo([{"id": 4}], comprimir=True))] == [4]


def test_clientas_citas_y_ventas(n):
    # Una ficha que entró por Excel (sin id de Koibox) y otra que comparte móvil pero es otra persona
    with n.sesiones() as s:
        s.add_all([Clienta(nombre="Ana", apellido1="Prueba", movil="600111222", movil_normalizado="34600111222"),
                   Clienta(nombre="Eva", movil="600111222", movil_normalizado="34600111222")])
        s.commit()
    imp = ImportadorJSON(n.sesiones, n.cifrador)
    r = imp.clientas(archivo([clienta(7), clienta(8, nombre="Lola", movil="611000000")]))
    assert r["cruzadas_por_movil_o_email"] == 1 and r["creadas"] == 1 and r["completadas"] == 1
    with n.sesiones() as s:
        ana = s.scalar(select(Clienta).where(Clienta.koibox_id == 7))
        assert ana.nombre == "Ana" and ana.dni_cifrado and ana.informacion_clinica_cifrada
        assert "00000000T" not in ana.dni_cifrado
        eva = s.scalar(select(Clienta).where(Clienta.nombre == "Eva"))
        assert eva.koibox_id is None  # mismo móvil, otro nombre: no se mezcla
        assert s.query(Clienta).count() == 3

    r = imp.citas(archivo([cita(100, 7, "2025-03-01"), cita(101, 7, "2025-06-01", estado=(5, "Anulada por el usuario")),
                           cita(102, 99, "2025-07-01")]))
    assert r["nuevas"] == 3 and r["clientas_nuevas"] == 1 and r["desde"] == "2025-03-01"
    # Repetir no duplica; una cita más reciente en OlivIA no se pisa
    with n.sesiones() as s:
        c = s.scalar(select(Cita).where(Cita.koibox_id == 100))
        assert c.profesional.nombre == "Marga" and [x.nombre for x in c.servicios] == ["Láser piernas"]
        assert c.hora_inicio == hora(10) and [x.nombre for x in c.recursos] == ["Cabina 1"]
        c.actualizada_koibox, c.titulo = "2026-12-01T00:00:00+0100", "Más reciente"
        s.commit()
    r = imp.citas(archivo([cita(100, 7, "2025-03-01"), cita(101, 7, "2025-06-01")]))
    assert r["ya_al_dia"] == 2 and r["nuevas"] == 0
    with n.sesiones() as s:
        assert s.scalar(select(Cita).where(Cita.koibox_id == 100)).titulo == "Más reciente"
    # La última visita ya sale del historial importado (la anulada no cuenta)
    ultima = n.ultimos_servicios(7)
    assert ultima["fecha"] == "2025-03-01" and ultima["servicios"] == [{"id": 901, "nombre": "Láser piernas"}]
    assert ultima["profesional"]["nombre"] == "Marga"

    # Ventas: el ticket que ya entró por Excel se respeta; el total se reparte por precio de catálogo
    with n.sesiones() as s:
        from datetime import datetime, timezone
        s.add(Venta(ticket="2610001", fecha=datetime(2026, 10, 1, tzinfo=timezone.utc), total=10))
        s.commit()
    servicio = {"id": 901, "nombre": "Láser piernas", "precio": "60.00", "categoria": {"id": 3, "nombre": "Láser"}}
    producto = {"id": 5, "nombre": "Crema", "precio": 20.0, "categoria": {"id": 1, "nombre": "Cosmética"}}
    r = imp.ventas(archivo([venta(1, 2610001, 7, 10.0, []),
                            venta(2, 2610002, 7, 72.0, [linea(servicio=servicio), linea(producto=producto)]),
                            venta(3, 2600001, 7, -20.0, [linea(producto=producto)], serie="R"),
                            venta(4, 2610002, 7, 8.0, [linea(producto=producto)])]))  # nº repetido por Koibox
    assert r["importados"] == 3 and r["ya_estaban"] == 1 and r["devoluciones"] == 1 and r["importe"] == 60.0
    # Volver a subir el mismo archivo no duplica nada
    again = imp.ventas(archivo([venta(2, 2610002, 7, 72.0, []), venta(4, 2610002, 7, 8.0, [])]))
    assert again["importados"] == 0 and again["ya_estaban"] == 2
    with n.sesiones() as s:
        v = s.scalar(select(Venta).where(Venta.ticket == "2610002"))
        assert v.clienta.koibox_id == 7 and v.forma_pago == "Tarjeta" and v.cobrada_por.nombre == "Marga"
        assert [(l.concepto, float(l.total)) for l in v.lineas] == [("Láser piernas", 54.0), ("Crema", 18.0)]
        assert v.lineas[0].servicio.koibox_id == 901 and v.lineas[0].realizada_por.koibox_id == 16681
        assert s.scalar(select(Venta).where(Venta.ticket == "R-2600001")).total == -20


def test_endpoint_sube_e_importa_en_segundo_plano(n):
    app.dependency_overrides[nucleo_actual] = lambda: n
    try:
        c = TestClient(app)
        assert c.post("/api/v1/importar/koibox-json/clientas",
                      files={"archivo": ("c.json", b"{}")}).status_code == 401
        assert c.post("/api/v1/importar/koibox-json/otra", headers=ADMIN,
                      files={"archivo": ("c.json", b"{}")}).status_code == 404
        r = c.post("/api/v1/importar/koibox-json/clientas", headers=ADMIN,
                   files={"archivo": ("c.json", archivo([clienta(7)]).getvalue())})
        assert r.status_code == 200, r.text
        for _ in range(100):
            estado = c.get("/api/v1/importar/koibox-json", headers=ADMIN).json()
            if estado and estado[0]["fin"]:
                break
            time.sleep(0.05)
        assert estado[0]["ok"] and estado[0]["resumen"]["creadas"] == 1
        # Solo cifras: ni nombres ni teléfonos en el estado
        assert "Ana" not in json.dumps(estado) and "600111222" not in json.dumps(estado)
    finally:
        app.dependency_overrides.clear()
