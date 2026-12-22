"""Clientas → Google Contactos: OAuth simulado, código delante del nombre, solo activas, sin datos privados."""
import json
from datetime import date
from types import SimpleNamespace

from sqlalchemy import select

from app.nucleo import google_contactos as gc
from app.nucleo.modelos import Clienta, ContactoGoogle
from tests.test_buzon import con_clave
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401


class FalsaGoogle:
    def __init__(self):
        self.creados, self.borrados, self.parches, self.n, self.contactos = [], [], [], 0, True

    def r(self, codigo, datos=None):
        return SimpleNamespace(status_code=codigo, text=json.dumps(datos or {}), json=lambda: datos or {})

    def post(self, url, **kw):
        if url == gc.TOKEN_URL:
            if kw["data"]["grant_type"] == "authorization_code":
                return self.r(200, {"access_token": "AT", "refresh_token": "RT-secreto", "expires_in": 3600,
                                    "scope": "openid email https://www.googleapis.com/auth/contacts" if self.contactos else "openid email"})
            return self.r(200, {"access_token": "AT2", "expires_in": 3600})
        assert kw["headers"]["Authorization"] == "Bearer AT2"
        if url.endswith("/contactGroups"):
            return self.r(200, {"resourceName": "contactGroups/g1"})
        if url.endswith("people:batchCreateContacts"):
            out = []
            for c in kw["json"]["contacts"]:
                self.n += 1
                self.creados.append(c["contactPerson"])
                out.append({"httpStatusCode": 200, "person": {"resourceName": f"people/c{self.n}", "etag": f"e{self.n}"}})
            return self.r(200, {"createdPeople": out})
        if url.endswith("people:batchDeleteContacts"):
            self.borrados += kw["json"]["resourceNames"]
            return self.r(200)
        raise AssertionError(url)

    def request(self, metodo, url, **kw):
        if url == gc.USERINFO:
            return self.r(200, {"email": "centro@gmail.com"})
        assert metodo == "PATCH" and url.endswith(":updateContact"), url
        self.parches.append((url, kw["json"]))
        return self.r(200, {"etag": "nuevo"})


def conectar(c, monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    f = FalsaGoogle()
    monkeypatch.setattr(gc, "_post", f.post)
    monkeypatch.setattr(gc, "_request", f.request)
    gc._acceso = ("", 0.0)
    assert c.post("/api/v1/google-contactos/conectar", headers=ADMIN).status_code == 409
    sub = c.post("/api/v1/google-contactos/credenciales", headers=ADMIN,
                 files={"archivo": ("c.json", json.dumps({"web": {"client_id": "id", "client_secret": "sec"}}))})
    assert sub.status_code == 200
    url = c.post("/api/v1/google-contactos/conectar", headers=ADMIN).json()["url"]
    assert "access_type=offline" in url and "contacts" in url
    estado = url.split("state=")[1].split("&")[0]
    assert c.get("/api/v1/google-contactos/callback", params={"code": "c", "state": "falso"}).status_code == 400
    assert c.get("/api/v1/google-contactos/callback", params={"code": "c", "state": estado}).status_code == 200
    assert c.get("/api/v1/google-contactos/callback", params={"code": "c", "state": estado}).status_code == 400
    return f


def test_sincroniza_con_codigo_delante_y_solo_activas(cliente_api, monkeypatch):
    _, n, c = cliente_api
    con_clave(n)
    with n.sesiones() as s:
        for x in s.scalars(select(Clienta)):
            x.activa = False
        s.add_all([
            Clienta(nombre="Ana", apellido1="Pérez", apellido2="Ruiz", codigo="1234", movil="600 111 222", movil_normalizado="34600111222",
                    email="ana@x.es", fecha_nacimiento=date(1990, 5, 3), notas="SECRETO", activa=True),
            Clienta(nombre="Sin", apellido1="Datos", codigo="1", activa=True),
            Clienta(nombre="Baja", codigo="2", movil_normalizado="34600000000", activa=False),
        ])
        s.commit()
    f = conectar(c, monkeypatch)
    est = c.get("/api/v1/google-contactos", headers=ADMIN).json()
    assert est["conectada"] and est["cuenta"] == "centro@gmail.com" and est["deberian"] == 1
    with n.sesiones() as s:
        assert "RT-secreto" not in s.scalar(select(gc.AjustesContactos)).refresh_token
    r = c.post("/api/v1/google-contactos/sincronizar", headers=ADMIN).json()
    assert r["creados"] == 1 and not r["error"], r
    p = f.creados[0]
    assert p["names"][0] == {"givenName": "Ana", "familyName": "Pérez Ruiz", "honorificPrefix": "1234"}
    assert p["phoneNumbers"] == [{"value": "+34600111222", "type": "mobile"}]
    assert p["birthdays"][0]["date"] == {"year": 1990, "month": 5, "day": 3}
    assert "SECRETO" not in json.dumps(p) and p["memberships"][0]["contactGroupMembership"]["contactGroupResourceName"] == "contactGroups/g1"
    # sin cambios: no se llama a Google otra vez
    assert c.post("/api/v1/google-contactos/sincronizar", headers=ADMIN).json()["creados"] == 0 and not f.parches
    # cambia el correo → se actualiza; pasa a no activa → se quita
    with n.sesiones() as s:
        a = s.scalar(select(Clienta).where(Clienta.codigo == "1234"))
        a.email = "nuevo@x.es"
        s.commit()
    assert c.post("/api/v1/google-contactos/sincronizar", headers=ADMIN).json()["actualizados"] == 1
    assert f.parches[0][0].endswith("people/c1:updateContact") and f.parches[0][1]["etag"] == "e1"
    with n.sesiones() as s:
        s.scalar(select(Clienta).where(Clienta.codigo == "1234")).activa = False
        s.commit()
    assert c.post("/api/v1/google-contactos/sincronizar", headers=ADMIN).json()["quitados"] == 1
    assert f.borrados == ["people/c1"]
    with n.sesiones() as s:
        assert s.scalar(select(ContactoGoogle)) is None


def test_sin_conectar_no_hace_nada(cliente_api):
    _, n, c = cliente_api
    with n.sesiones() as s:
        assert gc.sincronizar(s, n) == {"activa": False}
    assert c.get("/api/v1/google-contactos", headers=ADMIN).json()["conectada"] is False


def test_sin_permiso_de_contactos_no_se_guarda(cliente_api, monkeypatch):
    _, n, c = cliente_api
    con_clave(n)
    f = FalsaGoogle()
    f.contactos = False
    monkeypatch.setattr(gc, "_post", f.post)
    monkeypatch.setattr(gc, "_request", f.request)
    c.post("/api/v1/google-contactos/credenciales", headers=ADMIN,
           files={"archivo": ("c.json", json.dumps({"web": {"client_id": "id", "client_secret": "sec"}}))})
    url = c.post("/api/v1/google-contactos/conectar", headers=ADMIN).json()["url"]
    estado = url.split("state=")[1].split("&")[0]
    r = c.get("/api/v1/google-contactos/callback", params={"code": "c", "state": estado})
    assert r.status_code == 400 and "contactos" in r.text
    assert c.get("/api/v1/google-contactos", headers=ADMIN).json()["conectada"] is False
