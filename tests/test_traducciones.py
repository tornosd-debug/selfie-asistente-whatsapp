"""Idiomas de la web y las reservas: claves, extracción de textos, diccionario público y edición a mano."""
import filecmp
from pathlib import Path

import pytest

from app.nucleo import traducciones as t
from tests.test_equipo import ADMIN
from tests.test_nucleo import cliente_api, entorno  # noqa: F401

RAIZ = Path(__file__).resolve().parents[1]


def test_clave_normaliza_espacios_y_numeros():
    assert t.clave_de("  Llámanos al  954 42 48 13. ") == "Llámanos al # # # #."
    assert t.clave_de("Nueva clienta: 10 %") == "Nueva clienta: #"
    assert t.clave_de("Ahora: 10:30, 35,50 €") == "Ahora: #, #"
    assert t.vale("Reservar") and not t.vale("# # #") and not t.vale("{a}{/a} 12")


def test_html_unidades_y_atributos():
    html = ('<html><head><title>Hola mundo</title></head><body><p>Texto con <a href="/x" title="Ver más">un enlace</a>.<br>Otra línea</p>'
            '<button aria-label="Cerrar el chat">×</button><script>var a="Ignorar esto";</script><div translate="no">No tocar</div>'
            '<div>Solo <img alt="Foto del centro"> texto</div></body></html>')
    assert t.textos_html(html) == ["Hola mundo", "Texto con {a}un enlace{/a}.{br}Otra línea", "Ver más", "Cerrar el chat",
                                   "Solo ", " texto", "Foto del centro"]


def test_js_frases_y_llamadas_T():
    js = '''el("p", {}, "Elige al menos un servicio"); const c = "boton sec"; fetch("/api/x");
    pie(`Te faltan ${p.faltan} para un descuento de ${p.premio} €.`); T("Cita cambiada al #, #.", a, b); x = "POST";'''
    got = t.textos_js(js)
    assert "Elige al menos un servicio" in got and "Cita cambiada al #, #." in got
    assert "Te faltan # para un descuento de #." in got
    assert not {"boton sec", "/api/x", "POST"} & set(got)


def test_registro_web_y_reservas_sin_legales():
    web = {r["clave"] for r in t.registro("web")}
    assert "Reservar cita" in web and any("depilación" in k.lower() for k in web)
    assert not any("Responsable del tratamiento" in k for k in web)   # privacidad se queda en español
    res = {r["clave"] for r in t.registro("reservas")}
    assert "Confirmar reserva" in res and "El código no es correcto" in res and "# servicios" in res


def test_i18n_js_identico_en_web_y_reservas():
    assert filecmp.cmp(RAIZ / "web/assets/i18n.js", RAIZ / "app/reservar/i18n.js", shallow=False)
    assert filecmp.cmp(RAIZ / "web/assets/i18n.js", RAIZ / "web/site/i18n.js", shallow=False)


def test_marcas_validas():
    assert t._marcas_ok("Hola {a}x{/a} #", "Hello {a}y{/a} #")
    assert not t._marcas_ok("Hola {a}x{/a} #", "Hello y #")
    assert not t._marcas_ok("Hola #", "Hello")


def test_diccionario_edicion_y_auto(cliente_api, monkeypatch):
    _, n, c = cliente_api
    k = "Confirmar reserva"
    # sin traducciones: diccionario vacío y público (sin token)
    r = c.get("/api/v1/publico/traducciones/reservas/en")
    assert r.status_code == 200 and r.json()["textos"] == {}
    assert c.get("/api/v1/publico/traducciones/reservas/de").status_code == 404
    assert c.get("/api/v1/marketing/traducciones?ambito=reservas").status_code == 401
    # traducción automática (simulada) y luego edición a mano
    monkeypatch.setattr(t, "traducir_lote", lambda claves: {x: {"en": "EN " + x, "fr": "FR " + x} for x in claves})
    t.generar("reservas", n.sesiones)
    d = c.get("/api/v1/publico/traducciones/reservas/fr").json()["textos"]
    assert d[k] == "FR Confirmar reserva"
    lista = c.get("/api/v1/marketing/traducciones?ambito=reservas&q=Confirmar reserva", headers=ADMIN).json()
    assert lista["resumen"]["total"] == len(t.registro("reservas")) and lista["items"][0]["en"]["editado"] is False
    r = c.put("/api/v1/marketing/traducciones", headers=ADMIN, json={"ambito": "reservas", "clave": k, "idioma": "en", "texto": "Confirm booking"})
    assert r.status_code == 200
    assert c.get("/api/v1/publico/traducciones/reservas/en").json()["textos"][k] == "Confirm booking"
    # lo editado NO se pisa al volver a generar
    t.generar("reservas", n.sesiones)
    assert c.get("/api/v1/publico/traducciones/reservas/en").json()["textos"][k] == "Confirm booking"
    assert c.get("/api/v1/marketing/traducciones?ambito=reservas&estado=editadas", headers=ADMIN).json()["coincidencias"] == 1
    # números y marcas obligatorios; texto que no existe; vacío = volver a la automática
    k2 = "Puedes reservar hasta # servicios a la vez."
    assert c.put("/api/v1/marketing/traducciones", headers=ADMIN, json={"ambito": "reservas", "clave": k2, "idioma": "en", "texto": "Up to four"}).status_code == 400
    assert c.put("/api/v1/marketing/traducciones", headers=ADMIN, json={"ambito": "reservas", "clave": "inventado", "idioma": "en", "texto": "x"}).status_code == 404
    c.put("/api/v1/marketing/traducciones", headers=ADMIN, json={"ambito": "reservas", "clave": k, "idioma": "en", "texto": ""})
    assert k not in c.get("/api/v1/publico/traducciones/reservas/en").json()["textos"]
