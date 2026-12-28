"""Copia de seguridad cifrada: volcar → restaurar en una base vacía, poda y clave equivocada."""
from datetime import date, datetime

import pytest
from sqlalchemy import func, select

from app.nucleo import copias
from app.nucleo.cifrado import Cifrador
from app.nucleo.db import crear_engine, fabrica_sesiones
from app.nucleo.modelos import Base, Cita, Clienta, Profesional
from tests.test_nucleo import HOY, cliente_api, entorno  # noqa: F401

CLAVE = "x" * 40


def test_volcar_y_restaurar_en_base_vacia(entorno, tmp_path):
    _, n = entorno
    from datetime import timedelta
    n.sync.citas(HOY, HOY + timedelta(days=1))
    cif = Cifrador(CLAVE)
    datos = copias.volcar(n.engine, cif)
    assert datos.startswith(copias.MAGIA)
    assert b"Luc" not in datos and b"600111222" not in datos  # va cifrada

    destino = crear_engine(f"sqlite:///{tmp_path}/restaurada.sqlite3")
    cuentas = copias.restaurar(datos, destino, cif)
    assert cuentas

    with n.sesiones() as a, fabrica_sesiones(destino)() as b:
        for modelo in (Cita, Clienta, Profesional):
            assert a.scalar(select(func.count()).select_from(modelo)) == b.scalar(select(func.count()).select_from(modelo))
        original = {c.id: (c.fecha_hora if hasattr(c, "fecha_hora") else None) for c in a.scalars(select(Cita))}
        copia = {c.id: (c.fecha_hora if hasattr(c, "fecha_hora") else None) for c in b.scalars(select(Cita))}
        assert original == copia
    # Todas las tablas con filas vuelven con las mismas filas
    with n.engine.connect() as x, destino.connect() as y:
        for t in Base.metadata.sorted_tables:
            assert x.scalar(select(func.count()).select_from(t)) == y.scalar(select(func.count()).select_from(t)), t.name


def test_clave_equivocada_no_abre_la_copia(entorno):
    _, n = entorno
    datos = copias.volcar(n.engine, Cifrador(CLAVE))
    with pytest.raises(ValueError):
        list(copias._flujo_descifrado(datos, Cifrador("y" * 40)))
    with pytest.raises(ValueError):
        list(copias._flujo_descifrado(b"otra cosa", Cifrador(CLAVE)))


def test_poda_conserva_7_dias_domingos_y_dias_1():
    hoy = date(2026, 12, 28)  # lunes
    nombres = [f"olivia_{date.fromordinal(hoy.toordinal() - i).isoformat()}.copia" for i in range(0, 220)] + ["otro.txt"]
    quedan = copias.a_conservar(nombres, hoy)
    assert "otro.txt" not in quedan
    assert all(f"olivia_{date.fromordinal(hoy.toordinal() - i).isoformat()}.copia" in quedan for i in range(7))
    assert "olivia_2026-12-27.copia" in quedan and "olivia_2026-12-20.copia" in quedan  # domingos
    assert "olivia_2026-12-24.copia" in quedan  # dentro de 7 días
    assert "olivia_2026-12-10.copia" not in quedan  # no es domingo ni día 1
    assert "olivia_2026-07-01.copia" in quedan and "olivia_2026-06-01.copia" not in quedan  # 6 meses de días 1
    assert len(quedan) < 40


def test_copia_apagada_por_defecto(entorno, monkeypatch):
    _, n = entorno
    monkeypatch.delenv("COPIAS_DROPBOX", raising=False)
    assert not copias.toca_copia(n)
    monkeypatch.setenv("COPIAS_DROPBOX", "si")
    assert copias.toca_copia(n)


def test_copia_ahora_sube_cifrada_poda_y_se_puede_restaurar(cliente_api, monkeypatch, tmp_path):
    """De punta a punta con un Dropbox simulado: conectar carpeta «copias», copia ya, poda de las antiguas y restaurar."""
    import json as _json
    from types import SimpleNamespace

    from app.nucleo import dropbox as dbx
    from tests.test_buzon import con_clave
    from tests.test_dropbox import FakeDropbox, conectar
    from tests.test_equipo import ADMIN

    _, n, c = cliente_api
    con_clave(n)

    class Falso(FakeDropbox):
        def __init__(self):
            super().__init__()
            self.cuerpo, self.borrados = None, []
            self.en_carpeta = ["olivia_2026-10-14.copia", "olivia_2026-10-15.copia", "notas.txt"]

        def __call__(self, url, **kw):
            if url.endswith("/files/upload"):
                self.cuerpo = kw["content"]
                return super().__call__(url, **kw)
            if url.endswith("/files/delete_v2"):
                self.borrados.append(kw["json"]["path"])
                return SimpleNamespace(status_code=200, text="{}", json=lambda: {})
            if url.endswith("/files/list_folder") and kw["json"]["path"] == "/Copias OlivIA":
                d = {"entries": [{".tag": "file", "name": x} for x in self.en_carpeta], "has_more": False}
                return SimpleNamespace(status_code=200, text="{}", json=lambda: d)
            return super().__call__(url, **kw)

    falso = Falso()
    _, i = conectar(c, monkeypatch, "salida", falso=falso, contenido="copias")
    assert c.put(f"/api/v1/dropbox/{i}/carpeta", headers=ADMIN, json={"carpeta": "/Copias OlivIA"}).status_code == 200
    assert c.get("/api/v1/dropbox", headers=ADMIN).json()["copia"] == {"activa": False, "ultima": None}

    r = c.post("/api/v1/dropbox/copia-ahora", headers=ADMIN).json()
    assert r["ok"], r
    ruta, modo, _ = falso.subidas[-1]
    assert ruta.startswith("/Copias OlivIA/olivia_") and ruta.endswith(".copia") and modo == "add"
    assert "/Copias OlivIA/olivia_2026-10-14.copia" in falso.borrados  # poda de una antigua que no es domingo ni día 1
    assert not any("notas.txt" in b for b in falso.borrados)  # nunca toca lo que no es una copia
    ultima = c.get("/api/v1/dropbox", headers=ADMIN).json()["copia"]["ultima"]
    assert ultima["ok"] and ultima["bytes"] == len(falso.cuerpo)

    destino = crear_engine(f"sqlite:///{tmp_path}/prueba.sqlite3")
    assert copias.restaurar(falso.cuerpo, destino, n.cifrador)


def test_copia_ahora_sin_carpeta_explica_el_fallo(cliente_api):
    from tests.test_buzon import con_clave
    from tests.test_equipo import ADMIN
    _, n, c = cliente_api
    con_clave(n)
    r = c.post("/api/v1/dropbox/copia-ahora", headers=ADMIN).json()
    assert not r["ok"] and "copias" in r["error"]
