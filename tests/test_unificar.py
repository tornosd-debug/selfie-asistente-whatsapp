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


def test_repasa_un_suelto_duplicado_que_quedo_sin_dar_de_baja(cliente_api):
    from app.nucleo.modelos import FaseServicio
    _, n, _ = cliente_api
    with n.sesiones() as s:
        color = Categoria(nombre="Color Peluquería")
        unificado = Servicio(nombre="Color Barros Completo", precio=Decimal(59.5), duracion_min=80, categoria=color,
                             gestion_local=True, activo=True, fases=[
            FaseServicio(orden=0, tipo="trabajo", nombre="Color Barros Completo", duracion_min=30),
            FaseServicio(orden=1, tipo="espera", nombre="Espera", duracion_min=35),
            FaseServicio(orden=2, tipo="trabajo", nombre="Lavado", duracion_min=15)])
        suelto = Servicio(nombre="Color Barros Completo", precio=Decimal(59.5), duracion_min=30, categoria=color, activo=True)
        otro = Servicio(nombre="Matiz", precio=Decimal(16.5), duracion_min=15, categoria=color, activo=True)
        s.add_all([unificado, suelto, otro])
        s.commit()
        assert unificar_combinados(s)["dados_de_baja"] == ["Color Barros Completo"]
        s.commit()
        assert not suelto.activo and unificado.activo and otro.activo
        assert unificar_combinados(s)["dados_de_baja"] == []


def test_combinado_de_koibox_oculta_sus_duplicados_sueltos(cliente_api):
    from app.nucleo.modelos import FaseServicio
    _, n, _ = cliente_api
    with n.sesiones() as s:
        color = Categoria(nombre="Color Peluquería")
        comb = Servicio(nombre="Color HD Completo", precio=Decimal(40), duracion_min=65, categoria=color, activo=True,
                        online=True, combinado_koibox_id=7, fases=[
            FaseServicio(orden=0, tipo="trabajo", nombre="Color HD Organic, Completo", duracion_min=15),
            FaseServicio(orden=1, tipo="espera", nombre="Espera", duracion_min=35),
            FaseServicio(orden=2, tipo="trabajo", nombre="Lavado", duracion_min=15)])
        igual = Servicio(nombre="Color HD Completo", precio=Decimal(40), duracion_min=15, categoria=color, activo=True, online=True)
        suelto = Servicio(nombre="Color HD Organic, Completo", precio=Decimal(40), duracion_min=15, categoria=color,
                          activo=True, online=True)
        matiz = Servicio(nombre="Matiz", precio=Decimal(16), duracion_min=15, categoria=color, activo=True, online=True)
        s.add_all([comb, igual, suelto, matiz])
        s.commit()
        assert sorted(unificar_combinados(s)["dados_de_baja"]) == ["Color HD Completo", "Color HD Organic, Completo"]
        s.commit()
        assert comb.online and not igual.activo and suelto.activo and not suelto.online and matiz.online
        assert unificar_combinados(s)["dados_de_baja"] == []
