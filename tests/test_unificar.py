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


def test_repara_una_sola_vez_lo_ocultado_de_mas(cliente_api):
    from app.nucleo.modelos import FaseServicio
    from app.nucleo.modelos import Sincronizacion
    from app.nucleo.unificar import reparar_ocultados_de_mas
    _, n, _ = cliente_api
    with n.sesiones() as s:
        cat = Categoria(nombre="Mirada & Hilo")
        comb = Servicio(nombre="Lifting + Tinte", precio=Decimal(41), duracion_min=70, categoria=cat, activo=True,
                        online=True, combinado_koibox_id=9, fases=[
            FaseServicio(orden=0, tipo="trabajo", nombre="Lifting de Pestaña", duracion_min=10),
            FaseServicio(orden=1, tipo="espera", nombre="Espera", duracion_min=50),
            FaseServicio(orden=2, tipo="trabajo", nombre="Tinte", duracion_min=10)])
        oculto = Servicio(nombre="Lifting de Pestaña", precio=Decimal(27), duracion_min=10, categoria=cat, activo=True,
                          online=False, gestion_local=True)
        s.add_all([comb, oculto])
        s.query(Sincronizacion).filter_by(tipo="reparar_unificar_101").delete()  # el arranque ya la anotó
        s.commit()
        assert reparar_ocultados_de_mas(s) == 1
        s.commit()
        assert oculto.online and not oculto.gestion_local
        oculto.online, oculto.gestion_local = False, True  # alguien lo oculta a mano después: no se vuelve a tocar
        assert reparar_ocultados_de_mas(s) == 0


def test_se_retiran_una_vez_las_pestanas_de_10_minutos(cliente_api):
    from app.nucleo.modelos import Sincronizacion
    from app.nucleo.unificar import retirar_pestanas_de_10_min
    _, n, _ = cliente_api
    with n.sesiones() as s:
        cat = Categoria(nombre="Mirada & Hilo")
        diez = Servicio(nombre="Lifting de Pestaña", precio=Decimal(27), duracion_min=10, categoria=cat, activo=True, online=True)
        larga = Servicio(nombre="Lifting De Pestañas", precio=Decimal(27), duracion_min=40, categoria=cat, activo=True, online=True)
        perm = Servicio(nombre="Permanente Pestaña + Tinte", precio=Decimal(30), duracion_min=10, categoria=cat, activo=True, online=True)
        s.add_all([diez, larga, perm])
        s.query(Sincronizacion).filter_by(tipo="retirar_pestanas_10").delete()
        s.commit()
        assert retirar_pestanas_de_10_min(s) == 2
        s.commit()
        assert not diez.activo and not perm.activo and larga.activo and larga.online
        assert retirar_pestanas_de_10_min(s) == 0


def test_firmes_duran_la_suma_de_sus_tres_partes(cliente_api):
    from app.nucleo.modelos import Sincronizacion
    from app.nucleo.unificar import unir_firmes
    _, n, _ = cliente_api
    with n.sesiones() as s:
        cat = Categoria(nombre="Corporales")
        brazos = Servicio(nombre="Brazos firmes", precio=Decimal(40), duracion_min=45, categoria=cat, activo=True, online=True)
        sculpt = Servicio(nombre="Brazos Firmes 2/3  reti. BodySculpt (30 min)", precio=Decimal(0), duracion_min=5, categoria=cat, activo=True)
        preso = Servicio(nombre="Brazos Firmes 3/3 reti. preso (30 min)", precio=Decimal(0), duracion_min=5, categoria=cat, activo=True)
        s.add_all([brazos, sculpt, preso])
        s.query(Sincronizacion).filter_by(tipo="unir_firmes").delete()
        s.commit()
        assert unir_firmes(s) == 1
        s.commit()
        assert brazos.duracion_min == 55 and len(brazos.fases) == 3 and brazos.gestion_local
        assert unir_firmes(s) == 0
