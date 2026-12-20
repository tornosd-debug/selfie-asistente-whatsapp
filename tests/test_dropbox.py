"""Buzón ↔ Dropbox: varias cuentas (entrada y salida), OAuth simulado, sin Laboral, sin sobrescribir ni borrar."""
import json
from types import SimpleNamespace

from sqlalchemy import select

from app.nucleo import buscador, dropbox as dbx
from app.nucleo.modelos import DocumentoBuzon, DropboxConexion
from tests.test_buzon import FakeIA, GASTO, con_clave, subir
from tests.test_equipo import ADMIN
from tests.test_facturas import FACTURA
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

PDF_ENTRADA = b"%PDF-1.4 llegado por dropbox"


class FakeDropbox:
    def __init__(self):
        self.subidas, self.movidos, self.entrada, self.cuenta = [], [], [], "david@ejemplo.es"

    def __call__(self, url, **kw):
        def r(codigo, datos=None, contenido=b""):
            return SimpleNamespace(status_code=codigo, text=json.dumps(datos or {}), json=lambda: datos or {}, content=contenido)
        if url.endswith("/oauth2/token"):
            if kw["data"]["grant_type"] == "authorization_code":
                return r(200, {"access_token": "AT", "refresh_token": "RT-secreto", "expires_in": 14400})
            return r(200, {"access_token": "AT2", "expires_in": 14400})
        if url.endswith("/users/get_current_account"):
            return r(200, {"email": self.cuenta})
        if url.endswith("/files/upload"):
            arg = json.loads(kw["headers"]["Dropbox-API-Arg"])
            self.subidas.append((arg["path"], arg["mode"], arg["autorename"]))
            return r(200)
        if url.endswith("/files/list_folder"):
            if kw["json"]["path"] == "/Entrada":
                return r(200, {"entries": [{".tag": "file", "id": "id:1", "name": "scan 001.pdf", "size": 30},
                                           {".tag": "file", "id": "id:2", "name": "notas.txt", "size": 5},
                                           {".tag": "folder", "id": "id:3", "name": "Procesados"}] if not self.movidos else []})
            return r(200, {"entries": [{".tag": "folder", "name": "Cuentas"}, {".tag": "file", "name": "x.xlsx"}, {".tag": "folder", "name": "Banco"}]})
        if url.endswith("/files/download"):
            return r(200, contenido=PDF_ENTRADA)
        if url.endswith("/files/move_v2"):
            self.movidos.append(kw["json"])
            return r(200)
        raise AssertionError(url)


def conectar(c, monkeypatch, rol, falso=None):
    monkeypatch.setenv("DROPBOX_APP_KEY", "k")
    monkeypatch.setenv("DROPBOX_APP_SECRET", "s")
    falso = falso or FakeDropbox()
    monkeypatch.setattr(dbx, "_post", falso)
    dbx._acceso.clear()
    url = c.post("/api/v1/dropbox/conectar", headers=ADMIN, json={"rol": rol}).json()["url"]
    assert "token_access_type=offline" in url
    estado = url.split("state=")[1].split("&")[0]
    assert c.get("/api/v1/dropbox/callback", params={"code": "c", "state": "falso"}).status_code == 400
    assert c.get("/api/v1/dropbox/callback", params={"code": "c", "state": estado}).status_code == 200
    assert c.get("/api/v1/dropbox/callback", params={"code": "c", "state": estado}).status_code == 400  # un solo uso
    return falso, c.get("/api/v1/dropbox", headers=ADMIN).json()["cuentas"][-1]["id"]


def test_conexion_cifrada_y_carpeta_existente(cliente_api, monkeypatch):
    _, n, c = cliente_api
    con_clave(n)
    _, i = conectar(c, monkeypatch, "salida")
    with n.sesiones() as s:
        con = s.scalar(select(DropboxConexion))
        assert "RT-secreto" not in con.refresh_token and con.cuenta == "david@ejemplo.es" and con.rol == "salida"
    assert c.get(f"/api/v1/dropbox/{i}/carpetas", params={"ruta": "/Selfie"}, headers=ADMIN).json()["carpetas"] == ["Banco", "Cuentas"]
    assert c.put(f"/api/v1/dropbox/{i}/carpeta", headers=ADMIN, json={"carpeta": "/"}).status_code == 400
    assert c.put(f"/api/v1/dropbox/{i}/carpeta", headers=ADMIN, json={"carpeta": "Selfie Beauty/../Cuentas/"}).json()["carpeta"] == "/Selfie Beauty/Cuentas"


def test_salida_sin_laboral_ni_sobrescribir_ni_repetir(cliente_api, monkeypatch):
    _, n, c = cliente_api
    con_clave(n)
    falso, i = conectar(c, monkeypatch, "salida")
    c.put(f"/api/v1/dropbox/{i}/carpeta", headers=ADMIN, json={"carpeta": "/Cuentas"})
    subir(c, {"tipo": "factura_proveedor"}, FACTURA)
    subir(c, {"tipo": "nomina", "trabajadora": "Ana", "mes_nomina": "2026-11"}, contenido=b"%PDF-1.4 nomina")
    subir(c, {"tipo": "factura_gasto"}, GASTO, contenido=b"%PDF-1.4 gasto")
    rutas = [p for p, *_ in falso.subidas]
    assert "/Cuentas/2026/T4/Productos/2026-12-15 Cosmética Sur S.L. F-2026 118.pdf" in rutas
    assert "/Cuentas/2026/T4/Gastos/2026-12-15 Cosmética Sur S.L. F-2026 118.pdf" in rutas
    assert any("Vodafone" in p for p in rutas)
    assert not any("Laboral" in p for p in rutas)
    assert all(modo == "add" and auto for _, modo, auto in falso.subidas)
    antes = len(falso.subidas)
    assert c.post("/api/v1/dropbox/sincronizar", headers=ADMIN).json() == {"entrada": 0, "salida": 0}
    assert len(falso.subidas) == antes
    # una segunda cuenta de salida recibe todo lo ya archivado
    _, j = conectar(c, monkeypatch, "salida", falso)
    c.put(f"/api/v1/dropbox/{j}/carpeta", headers=ADMIN, json={"carpeta": "/Copia"})
    assert c.post("/api/v1/dropbox/sincronizar", headers=ADMIN).json()["salida"] == 2
    assert sum(p.startswith("/Copia/") for p, *_ in falso.subidas) == 3
    assert c.delete(f"/api/v1/dropbox/{j}", headers=ADMIN).status_code == 204
    assert len(c.get("/api/v1/dropbox", headers=ADMIN).json()["cuentas"]) == 1


def test_entrada_mete_en_el_buzon_y_aparta_sin_borrar(cliente_api, monkeypatch):
    _, n, c = cliente_api
    con_clave(n)
    falso, i = conectar(c, monkeypatch, "entrada")
    ia = FakeIA({"tipo": "factura_gasto"}, GASTO)
    monkeypatch.setattr(buscador, "cliente_claude", lambda: ia)
    assert c.put(f"/api/v1/dropbox/{i}/carpeta", headers=ADMIN, json={"carpeta": "/Entrada"}).status_code == 200
    # salida en la misma cuenta pero dentro de la entrada: se rechaza (se leería a sí misma)
    _, j = conectar(c, monkeypatch, "salida", falso)
    assert c.put(f"/api/v1/dropbox/{j}/carpeta", headers=ADMIN, json={"carpeta": "/Entrada/Archivo"}).status_code == 400
    assert c.put(f"/api/v1/dropbox/{j}/carpeta", headers=ADMIN, json={"carpeta": "/Archivo"}).status_code == 200
    r = c.post("/api/v1/dropbox/sincronizar", headers=ADMIN).json()
    assert r["entrada"] == 1 and r["salida"] == 1
    with n.sesiones() as s:
        d = s.scalar(select(DocumentoBuzon))
        assert d.nombre_original == "scan 001.pdf" and d.tipo == "factura_gasto" and d.estado == "hecho"
    assert len(falso.movidos) == 1 and falso.movidos[0]["from_path"] == "id:1"
    assert falso.movidos[0]["to_path"].startswith("/Entrada/Procesados/") and falso.movidos[0]["autorename"] is True
    assert any(p.startswith("/Archivo/2026/T4/Gastos/") for p, *_ in falso.subidas)
    assert c.post("/api/v1/dropbox/sincronizar", headers=ADMIN).json() == {"entrada": 0, "salida": 0}


def test_un_fallo_deja_pendiente_y_se_explica(cliente_api, monkeypatch):
    _, n, c = cliente_api
    con_clave(n)
    falso, i = conectar(c, monkeypatch, "salida")
    c.put(f"/api/v1/dropbox/{i}/carpeta", headers=ADMIN, json={"carpeta": "/Cuentas"})
    monkeypatch.setattr(dbx, "_post", lambda url, **kw: SimpleNamespace(status_code=409, text="path/insufficient_space", json=lambda: {})
                        if url.endswith("/files/upload") else falso(url, **kw))
    subir(c, {"tipo": "factura_gasto"}, GASTO, contenido=b"%PDF-1.4 gasto")
    e = c.get("/api/v1/dropbox", headers=ADMIN).json()["cuentas"][0]
    assert e["pendientes"] == 1 and "insufficient_space" in e["ultimo_error"]
    monkeypatch.setattr(dbx, "_post", falso)
    assert c.post("/api/v1/dropbox/sincronizar", headers=ADMIN).json()["salida"] == 1
    assert c.get("/api/v1/dropbox", headers=ADMIN).json()["cuentas"][0]["ultimo_error"] == ""


def test_sin_claves_o_sin_cifrado_no_conecta(cliente_api, monkeypatch):
    _, n, c = cliente_api
    monkeypatch.delenv("DROPBOX_APP_KEY", raising=False)
    assert c.post("/api/v1/dropbox/conectar", headers=ADMIN, json={"rol": "entrada"}).status_code == 409
    monkeypatch.setenv("DROPBOX_APP_KEY", "k")
    monkeypatch.setenv("DROPBOX_APP_SECRET", "s")
    n.cifrador = None
    assert c.post("/api/v1/dropbox/conectar", headers=ADMIN, json={"rol": "entrada"}).status_code == 503
    assert c.post("/api/v1/dropbox/conectar", headers=ADMIN, json={"rol": "raro"}).status_code == 400
