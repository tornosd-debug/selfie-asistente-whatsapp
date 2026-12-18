from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.nucleo.modelos import BonoVendido, LineaVenta, Venta
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

ZONA = ZoneInfo("Europe/Madrid")


def test_bonos_y_packs_salen_de_lo_vendido(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        for i, (precio, cuando) in enumerate([(150, date(2026, 10, 1)), (170, date(2026, 12, 1))]):
            v = Venta(ticket=str(i), fecha=datetime.combine(cuando, time(10), ZONA), total=Decimal(precio))
            v.lineas = [LineaVenta(concepto="10 Servicios de Peluquería OIL", categoria="S. Técnicos Peluquería",
                                   tipo="bono", item_koibox_id=77, precio_catalogo=Decimal(precio), total=Decimal(precio)),
                        LineaVenta(concepto="Corte", tipo="servicio", total=Decimal(0))]
            s.add(v)
        v = Venta(ticket="viejo", fecha=datetime.combine(date(2025, 5, 1), time(10), ZONA), total=Decimal(55))
        v.lineas = [LineaVenta(concepto="Bono Renovación Corporal", categoria="Corporales", total=Decimal(55))]
        s.add(v)
        s.add(BonoVendido(nombre="10 Servicios de Peluquería OIL", fecha=date(2026, 12, 1),
                          caducidad=date(2027, 3, 31), limite_sesiones=10))
        s.commit()
    r = c.get("/api/v1/catalogo/bonos", headers=ADMIN).json()
    assert [b["nombre"] for b in r["bonos"]] == ["Bono Renovación Corporal", "10 Servicios de Peluquería OIL"]
    oil = r["bonos"][1]
    assert oil["precio"] == 170.0 and oil["vendidos"] == 2 and oil["sesiones"] == 10 and oil["caducidad_dias"] == 120
    assert oil["ultima_venta"] == "2026-12-01"
    assert c.get("/api/v1/catalogo/packs", headers=ADMIN).json()["packs"] == []
    assert c.get("/api/v1/catalogo/bonos").status_code in (401, 403)
