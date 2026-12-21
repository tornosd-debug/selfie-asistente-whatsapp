"""Hoja de la gestoría: facturas confirmadas (sin duplicadas) → Google Sheets, con cuenta de servicio simulada."""
import json
from types import SimpleNamespace

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.nucleo import hoja_facturas as hoja
from tests.test_equipo import ADMIN
from tests.test_facturas import FACTURA, subir
from tests.test_nucleo import cliente_api, entorno  # noqa: F401


def clave_pem():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


class FalsaGoogle:
    """Simula la API de Sheets: dos pestañas con valores, casillas en H y peticiones batchUpdate."""

    def __init__(self):
        self.llamadas, self.valores, self.contab, self.peticiones = [], None, None, []
        self.hoja = {"Facturas": [], "Contabilizadas": []}  # lo que "hay" en A2:H de cada pestaña
        self.tiene_contab = False
        self.formatos = False

    def post(self, url, **kw):
        self.llamadas.append(("POST", url))
        if url == hoja.TOKEN_URL:
            assert kw["data"]["assertion"].count(".") == 2
            return SimpleNamespace(status_code=200, text="", json=lambda: {"access_token": "AT", "expires_in": 3600})
        assert kw["headers"]["Authorization"] == "Bearer AT"
        if url.endswith(":batchUpdate"):
            for q in kw["json"]["requests"]:
                if "addSheet" in q:
                    self.tiene_contab = True
                    return SimpleNamespace(status_code=200, text="", json=lambda: {"replies": [{"addSheet": {"properties": {"sheetId": 2, "title": "Contabilizadas"}}}]})
                if "addConditionalFormatRule" in q:
                    self.formatos = True
            self.peticiones.append(kw["json"]["requests"])
            return SimpleNamespace(status_code=200, text="", json=lambda: {})
        assert url.endswith(":clear")
        self.hoja["Contabilizadas" if "Contabilizadas" in url else "Facturas"] = []
        if "Contabilizadas" in url:
            self.contab = []
        return SimpleNamespace(status_code=200, text="", json=lambda: {})

    def request(self, metodo, url, **kw):
        self.llamadas.append((metodo, url))
        if metodo == "GET" and url.endswith("values:batchGet"):
            return SimpleNamespace(status_code=200, text="", json=lambda: {"valueRanges": [{"values": self.hoja["Facturas"]}, {"values": self.hoja["Contabilizadas"]}]})
        if metodo == "GET":
            hojas = [{"properties": {"sheetId": 1, "title": "Facturas"}, "conditionalFormats": [{}] if self.formatos else []}]
            if self.tiene_contab:
                hojas.append({"properties": {"sheetId": 2, "title": "Contabilizadas"}})
            return SimpleNamespace(status_code=200, text="", json=lambda: {"sheets": hojas})
        assert kw["params"]["valueInputOption"] == "USER_ENTERED"
        if url.endswith("!H1") or url.endswith("!A1"):
            return SimpleNamespace(status_code=200, text="", json=lambda: {})
        if "Contabilizadas" in url:
            self.contab = kw["json"]["values"]
            self.hoja["Contabilizadas"] = [[*r] for r in self.contab]
        else:
            self.valores = kw["json"]["values"]
            self.hoja["Facturas"] = [[*r] for r in self.valores]
        return SimpleNamespace(status_code=200, text="", json=lambda: {})


def activar(monkeypatch):
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENCIALES", json.dumps({"client_email": "sa@p.iam.gserviceaccount.com", "private_key": clave_pem()}))
    f = FalsaGoogle()
    monkeypatch.setattr(hoja, "_post", f.post)
    monkeypatch.setattr(hoja, "_request", f.request)
    hoja._acceso = ("", 0.0)
    hoja._ultimo.update(huella="", error="", filas=0, cuando="")
    return f


def confirmar(c, datos):
    f = subir(c, datos).json()
    r = c.post(f"/api/v1/facturas-proveedor/{f['id']}/confirmar", headers=ADMIN, json={"forzar": True})
    assert r.status_code == 200, r.text
    return f["id"]


def test_sin_credenciales_no_hace_nada(cliente_api, monkeypatch):
    _, n, c = cliente_api
    monkeypatch.delenv("GOOGLE_SHEETS_CREDENCIALES", raising=False)
    with n.sesiones() as s:
        assert hoja.sincronizar(s)["activa"] is False
    assert c.get("/api/v1/hoja-facturas", headers=ADMIN).json()["activa"] is False


def test_vuelca_confirmadas_sin_duplicadas_y_solo_si_cambia(cliente_api, monkeypatch):
    _, n, c = cliente_api
    g = activar(monkeypatch)
    confirmar(c, {**FACTURA, "cif_proveedor": "b-41.123 456"})
    confirmar(c, {**FACTURA, "cif_proveedor": ""})  # misma factura otra vez (forzada): sale una sola vez
    confirmar(c, {**FACTURA, "cif_proveedor": "", "numero_factura": "F-2026/119", "fecha": "2026-11-02", "base_imponible": 10, "iva_importe": 2.1, "total": 12.1})
    subir(c, {**FACTURA, "numero_factura": "BORRADOR"})  # sin confirmar: no entra
    with n.sesiones() as s:
        r = hoja.sincronizar(s)
        assert r == {"activa": True, "filas": 2, "contabilizadas": 0, "cambios": True, "error": ""}
        assert g.valores[0][:3] == ["'F-2026/119", 46328, "Cosmética Sur S.L."]  # ordenadas por fecha
        assert g.valores[1] == ["'F-2026/118", 46371, "Cosmética Sur S.L.", "B41123456", 150.0, 31.5, 181.5, False, ""]
        assert g.valores[0][3] == "B41123456"  # el CIF se aprende del proveedor
        assert g.valores[0][7] is False and g.tiene_contab and g.formatos  # casilla desmarcada, pestaña y formato creados
        escrituras = len([x for x in g.llamadas if x[0] == "PUT"])
        assert hoja.sincronizar(s)["cambios"] is False and len([x for x in g.llamadas if x[0] == "PUT"]) == escrituras
        assert hoja.sincronizar(s, forzar=True)["cambios"] is True


def test_casilla_marcada_pasa_a_contabilizadas_y_vuelve_si_se_desmarca(cliente_api, monkeypatch):
    _, n, c = cliente_api
    g = activar(monkeypatch)
    confirmar(c, FACTURA)
    confirmar(c, {**FACTURA, "numero_factura": "F-2026/119", "fecha": "2026-11-02", "base_imponible": 10, "iva_importe": 2.1, "total": 12.1})
    with n.sesiones() as s:
        hoja.sincronizar(s)
        g.hoja["Facturas"][1][7] = True  # david marca la 118 (la segunda por fecha) en Google
        g.hoja["Facturas"][1][8] = "pagada por transferencia"  # y escribe una nota en la columna I
        g.hoja["Facturas"][0][8] = "falta albarán"  # nota en la otra, que no se marca
        r = hoja.sincronizar(s)
        assert r["filas"] == 1 and r["contabilizadas"] == 1
        assert [x[0] for x in g.valores] == ["'F-2026/119"] and g.valores[0][7] is False
        assert [x[0] for x in g.contab] == ["'F-2026/118"] and g.contab[0][7] is True
        assert g.contab[0][8] == "pagada por transferencia" and g.valores[0][8] == "falta albarán"  # las notas viajan con su fila
        assert hoja.sincronizar(s)["cambios"] is False  # no vuelve a la primera pestaña
        g.hoja["Contabilizadas"][0][7] = False  # se desmarca por error: regresa
        r = hoja.sincronizar(s)
        assert r["filas"] == 2 and g.contab == []


def test_error_de_google_se_cuenta_y_se_reintenta(cliente_api, monkeypatch):
    _, n, c = cliente_api
    g = activar(monkeypatch)
    confirmar(c, FACTURA)
    monkeypatch.setattr(hoja, "_post", lambda url, **kw: SimpleNamespace(status_code=403, text="sin acceso", json=lambda: {}))
    with n.sesiones() as s:
        assert "403" in hoja.sincronizar(s)["error"]
    monkeypatch.setattr(hoja, "_post", g.post)
    with n.sesiones() as s:
        assert hoja.sincronizar(s)["cambios"] is True


def test_credenciales_con_saltos_de_linea_reales_y_aviso_si_no_son_validas(monkeypatch):
    pem = clave_pem()
    crudo = '{"client_email": "sa@p.iam.gserviceaccount.com", "private_key": "' + pem + '"}'  # saltos reales dentro del texto
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENCIALES", crudo)
    assert hoja._credenciales()["private_key"] == pem
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENCIALES", "{no es json")
    assert hoja._credenciales() is None and "JSON" in hoja._ultimo["error"]


def test_credenciales_con_bom_o_comillas(monkeypatch):
    cred = '{"client_email": "sa@p.iam.gserviceaccount.com", "private_key": "x"}'
    for crudo in ("\ufeff" + cred, "'" + cred + "'", "\n " + cred + " \n"):
        monkeypatch.setenv("GOOGLE_SHEETS_CREDENCIALES", crudo)
        assert hoja._credenciales()["client_email"].startswith("sa@")
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENCIALES", "C:\\Users\\torno\\Downloads\\clave.json")
    assert hoja._credenciales() is None and "no hay llaves" in hoja._ultimo["error"]


def test_subir_clave_desde_la_app_la_guarda_cifrada_y_vuelca(cliente_api, monkeypatch):
    _, n, c = cliente_api
    from app.nucleo.cifrado import Cifrador
    n.cifrador = Cifrador("una-clave-de-pruebas-larga-y-aleatoria-123")
    monkeypatch.delenv("GOOGLE_SHEETS_CREDENCIALES", raising=False)
    g = activar(monkeypatch)
    monkeypatch.delenv("GOOGLE_SHEETS_CREDENCIALES", raising=False)
    confirmar(c, FACTURA)
    crudo = json.dumps({"client_email": "sa@p.iam.gserviceaccount.com", "private_key": clave_pem()})
    r = c.post("/api/v1/hoja-facturas/credenciales", headers=ADMIN, files={"archivo": ("k.json", crudo.encode(), "application/json")})
    assert r.status_code == 200, r.text
    assert r.json()["filas"] == 1 and r.json()["correo_cuenta"].startswith("sa@") and g.valores
    with n.sesiones() as s:
        from app.nucleo.modelos import AjustesHoja
        guardado = s.get(AjustesHoja, 1).credenciales
        assert "private_key" not in guardado and "sa@p.iam" not in guardado  # cifrado en la base de datos
    assert c.get("/api/v1/hoja-facturas", headers=ADMIN).json()["activa"] is True
    mal = c.post("/api/v1/hoja-facturas/credenciales", headers=ADMIN, files={"archivo": ("k.json", b"b0123456789", "application/json")})
    assert mal.status_code == 400
