from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.nucleo.modelos import CierreCaja, MovimientoCaja, Venta
from tests.test_equipo import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

ZONA = ZoneInfo("Europe/Madrid")
DIA = date(2026, 12, 16)  # miércoles


def _v(s, n, d, total, origen="koibox_api", ticket=None):
    s.add(Venta(ticket=ticket or f"T{n}", fecha=datetime.combine(d, time(11), ZONA), total=Decimal(total), origen=origen))


def _m(s, d, tipo, importe, forma="", origen="koibox"):
    s.add(MovimientoCaja(fecha=datetime.combine(d, time(12), ZONA), tipo=tipo, importe=Decimal(importe), forma_pago=forma, origen=origen))


def test_panel_de_caja_sin_gastos(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        _v(s, 1, DIA, "100"); _v(s, 2, DIA, "50"); _v(s, 3, DIA, "999", origen="olivia"); _v(s, 4, DIA, "-20", ticket="R-4")
        _m(s, DIA, "venta", "100", "Efectivo"); _m(s, DIA, "venta", "50", "Tarjeta"); _m(s, DIA, "ingreso", "20"); _m(s, DIA, "extraccion", "-10")
        _v(s, 5, DIA - timedelta(days=7), "100")
        for i in (14, 21, 28):
            _v(s, 10 + i, DIA - timedelta(days=i), "200")
        _v(s, 6, date(2026, 11, 3), "400")
        s.add(CierreCaja(fecha=DIA, efectivo_teorico=Decimal("110"), efectivo_real=Decimal("108"),
                         tarjeta_teorica=Decimal("50"), tarjeta_real=Decimal("50"), siguiente_jornada=Decimal("50")))
        s.commit()
    r = c.get("/api/v1/caja/panel", params={"fecha": DIA.isoformat()}, headers=ADMIN).json()
    assert r["caja"] == 130.0 and r["tickets"] == 2 and r["devoluciones"] == 1 and r["ticket_medio"] == 65.0
    assert {f["forma"]: f["importe"] for f in r["formas"]} == {"Efectivo": 100.0, "Tarjeta": 50.0}
    assert r["ingresos"] == 20.0 and r["extracciones"] == 10.0
    assert r["arqueo"] == {"cerrado": True, "descuadre": -2.0, "efectivo_real": 108.0, "retirada": 0.0}
    cmp = r["comparacion"]
    assert cmp["semana_pasada"]["caja"] == 100.0 and cmp["semana_pasada"]["dif_pct"] == 30.0
    assert cmp["media_mismos_dias"]["semanas"] == 4 and cmp["media_mismos_dias"]["caja"] == 175.0
    assert cmp["mes"]["caja"] == 130.0 + 100.0 + 200.0 and cmp["mes"]["anterior"] == 400.0
    assert len(r["serie"]) == 14 and r["serie"][-1]["caja"] == 130.0
    assert r["descuadres_30d"] == {"cierres": 1, "con_descuadre": 1, "suma": -2.0}
    assert "gastos" not in str(r).lower() and "queda" not in r
    # sin datos no falla
    vacio = c.get("/api/v1/caja/panel", params={"fecha": "2026-01-05"}, headers=ADMIN).json()
    assert vacio["caja"] == 0 and vacio["ticket_medio"] is None and vacio["comparacion"]["media_mismos_dias"]["caja"] is None


def test_panel_caja_permisos(cliente_api):
    _, _, c = cliente_api
    for rol, esperado in (("recepcion", 200), ("empleada", 403), ("marketing", 403), ("fiscal", 200)):
        crear(c, usuario=f"u-{rol}", rol=rol)
        assert c.get("/api/v1/caja/panel", headers=entrar(c, f"u-{rol}")).status_code == esperado, rol
