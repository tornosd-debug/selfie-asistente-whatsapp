from types import SimpleNamespace as L

from app.nucleo.estadisticas import es_uva


def test_uva_se_reconoce_por_nombre_o_categoria():
    assert es_uva(L(concepto="Sesión 1 min UVA", categoria="Bronceado"))
    assert es_uva(L(concepto="Bono 80 minutos UVA", categoria=""))
    assert es_uva(L(concepto="x", categoria="uva"))
    assert not es_uva(L(concepto="Manicura", categoria="Uñas"))
    assert not es_uva(L(concepto="Tratamiento de uvas", categoria="Facial"))
