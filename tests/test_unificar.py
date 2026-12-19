from decimal import Decimal

from sqlalchemy import select

from app.nucleo.modelos import Categoria, Servicio
from app.nucleo.unificar import unificar_combinados
from tests.test_nucleo import FakeKoibox, cliente_api, entorno  # noqa: F401


def test_los_servicios_combinados_pasan_a_su_familia_con_fases(cliente_api):
    _, n, _ = cliente_api
    with n.sesiones() as s:
        color, comb, mirada = Categoria(nombre="Color Peluquería"), Categoria(nombre="Servicios combinados"), Categoria(nombre="Mirada & Hilo")
        suelto = Servicio(nombre="Color HD Organic, Completo", precio=Decimal(40), duracion_min=15, categoria=color, activo=True)
        junto = Servicio(nombre="Color HD Completo", precio=Decimal(40), duracion_min=65, categoria=comb, activo=True)
        lifting = Servicio(nombre="Lifting De Pestañas", precio=Decimal(27.5), duracion_min=40, categoria=comb, activo=True)
        otro = Servicio(nombre="Algo raro", precio=Decimal(10), duracion_min=20, categoria=comb, activo=True)
        s.add_all([mirada, suelto, junto, lifting, otro])
        s.commit()
        r = unificar_combinados(s)
        s.commit()
        assert r["dados_de_baja"] == ["Color HD Organic, Completo"] and r["sin_familia"] == ["Algo raro"]
        for x in (junto, suelto, lifting, otro):
            s.refresh(x)
        assert junto.categoria.nombre == "Color Peluquería" and junto.gestion_local
        assert [(f.tipo, f.duracion_min) for f in junto.fases] == [("trabajo", 15), ("espera", 35), ("trabajo", 15)]
        assert not suelto.activo and lifting.categoria.nombre == "Mirada & Hilo"
        assert otro.categoria.nombre == "Servicios combinados"
        # Idempotente: una segunda pasada no cambia nada de lo ya convertido
        assert unificar_combinados(s)["convertidos"] == []
