from datetime import date, datetime
from decimal import Decimal

from app.nucleo.agenda import dias_de_trabajo
from app.nucleo.modelos import LineaVenta, NominaMes, Profesional, Usuaria, Venta
from tests.test_agenda import ADMIN, crear, entrar
from tests.test_nucleo import cliente_api, entorno  # noqa: F401


def test_objetivos_dia_y_mes(cliente_api):
    _, n, c = cliente_api
    crear(c, "ana")
    with n.sesiones() as s:
        p = Profesional(nombre="Ana")
        s.add(p)
        s.flush()
        s.get(Usuaria, s.query(Usuaria).filter_by(usuario="ana").one().id).profesional_id = p.id
        dias = dias_de_trabajo(s, "2026-12")
        assert dias and all(d.weekday() != 6 for d in dias)
        s.add(NominaMes(profesional_id=p.id, mes="2026-12", objetivo_centro=Decimal("1000"), objetivo_individual=Decimal("500")))
        for dia, imp in ((17, "40"), (18, "60")):
            v = Venta(fecha=datetime(2026, 12, dia, 10), total=Decimal(imp), ticket=f"T{dia}", cobrada_por_id=p.id)
            v.lineas.append(LineaVenta(concepto="Facial", categoria="Facial", realizada_por_id=p.id, total=Decimal(imp), tipo="servicio"))
            s.add(v)
        s.commit()
        n_dias = len(dias)
    ana = entrar(c, "ana")
    r = c.get("/api/v1/agenda/objetivos?fecha=2026-12-18", headers=ana).json()
    assert r["centro"] is None  # sin permiso de cifras no ve el del centro
    assert r["personal"]["vendido_dia"] == 60 and r["personal"]["vendido_mes"] == 100
    assert r["personal"]["objetivo_mes"] == 500 and r["personal"]["objetivo_dia"] == round(500 / n_dias, 2)
    a = c.get("/api/v1/agenda/objetivos?fecha=2026-12-18", headers=ADMIN).json()
    assert a["personal"] is None and a["centro"]["objetivo_mes"] == 1000 and a["centro"]["vendido_mes"] == 100


def test_mis_avisos_rendimiento_y_estrella_con_stock(cliente_api, monkeypatch):
    from app.nucleo import avisos_empleada as av
    from app.nucleo.modelos import AvisoEmpleada, Producto
    _, n, c = cliente_api
    crear(c, "ana")
    monkeypatch.setattr(av, "hoy", lambda: date(2026, 12, 18))
    with n.sesiones() as s:
        p = Profesional(nombre="Ana")
        s.add(p)
        s.flush()
        s.query(Usuaria).filter_by(usuario="ana").one().profesional_id = p.id
        s.add(NominaMes(profesional_id=p.id, mes="2026-12", objetivo_individual=Decimal("3000")))
        s.add(Producto(nombre="Sérum Infusion Gold", existencias=0, argumentos="Hidrata\nBrilla"))
        s.add(AvisoEmpleada(tipo="estrella", titulo="Infusion Gold"))
        v = Venta(fecha=datetime(2026, 12, 18, 10), total=Decimal("60"), ticket="T1", cobrada_por_id=p.id)
        v.lineas.append(LineaVenta(concepto="Facial", categoria="Facial", realizada_por_id=p.id, total=Decimal("60"), tipo="servicio"))
        s.add(v)
        s.commit()
    r = c.get("/api/v1/mis-avisos", headers=entrar(c, "ana")).json()
    rd = r["rendimiento"]
    assert rd["vendido_dia"] == 60 and rd["vendido_mes"] == 60 and rd["objetivo_mes"] == 3000
    assert rd["porcentaje"] == 2 and rd["falta"] == 2940 and rd["consejos"]
    assert r["estrella"][0]["producto"]["estado"] == "agotado"
    assert any("agotado" in x for x in rd["consejos"])
