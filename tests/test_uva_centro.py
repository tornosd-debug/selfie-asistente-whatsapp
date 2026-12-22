from decimal import Decimal

from sqlalchemy import select

from app.nucleo.modelos import LineaVenta, Profesional, Venta, ahora
from app.nucleo.uva import UVA, aplicar_uva, nombre_interno, profesional_uva, reasignar_uva
from app.nucleo.nucleo import Nucleo


def _nucleo():
    return Nucleo("sqlite:///:memory:")


def test_mostrador_se_llama_uva_y_no_es_columna_de_agenda():
    n = _nucleo()
    with n.sesiones() as s:
        s.add(Profesional(nombre="Mostrador", activa=True))
        s.commit()
        p = profesional_uva(s)
        s.commit()
        assert (p.nombre, p.activa) == (UVA, False)
        assert len(list(s.scalars(select(Profesional)))) == 1
    assert nombre_interno("MOSTRADOR") == "UVA" and nombre_interno("Maite") == "Maite"


def test_venta_uva_va_a_uva_sin_importar_quien_cobra():
    n = _nucleo()
    with n.sesiones() as s:
        maite = Profesional(nombre="Maite")
        s.add(maite)
        s.flush()
        solo = Venta(ticket="A1", fecha=ahora(), cobrada_por_id=maite.id,
                     lineas=[LineaVenta(concepto="Bono 80 minutos UVA", realizada_por_id=maite.id, total=Decimal(30))])
        mixta = Venta(ticket="A2", fecha=ahora(), cobrada_por_id=maite.id,
                      lineas=[LineaVenta(concepto="Sesión UVA", realizada_por_id=maite.id, total=Decimal(5)),
                              LineaVenta(concepto="Manicura", realizada_por_id=maite.id, total=Decimal(12))])
        s.add_all([solo, mixta])
        s.commit()
        assert reasignar_uva(s) == 2
        s.commit()
        uva = profesional_uva(s)
        assert solo.cobrada_por_id == uva.id and solo.lineas[0].realizada_por_id == uva.id
        assert mixta.cobrada_por_id == maite.id
        assert [l.realizada_por_id for l in mixta.lineas] == [uva.id, maite.id]
        assert not aplicar_uva(s, solo) and reasignar_uva(s) == 0
