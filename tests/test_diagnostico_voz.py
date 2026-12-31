from app.nucleo.diagnostico_voz import firma_zadarma


def test_firma_zadarma_ejemplo_estable():
    # base64 de un hex de 40 caracteres = 56 caracteres; depende de método, parámetros y secreto
    f = firma_zadarma("/v1/info/balance/", {}, "secreto")
    assert len(f) == 56
    assert f != firma_zadarma("/v1/info/balance/", {}, "otro")
    assert f != firma_zadarma("/v1/sip/", {}, "secreto")


def test_main_importa():
    import app.main  # noqa: F401  (arrancar no debe fallar por una dependencia que falte)


def test_retell_v3_con_items(monkeypatch):
    from app.nucleo import diagnostico_voz as d

    class R:
        status_code = 200
        text = ""

        def json(self):
            return {"has_more": False, "items": [{"call_status": "ended", "disconnection_reason": "agent_hangup",
                                                  "start_timestamp": 1798700000000, "call_cost": {"combined_cost": 12}}]}

    visto = {}

    def post(url, **kw):
        visto["url"], visto["json"] = url, kw["json"]
        return R()

    monkeypatch.setenv("RETELL_API_KEY", "k")
    monkeypatch.setattr(d.httpx, "post", post)
    out = d.retell()
    assert visto["url"].endswith("/v3/list-calls") and visto["json"]["limit"] == 25
    assert out["llamadas"][0]["motivo_desconexion"] == "agent_hangup" and out["llamadas"][0]["coste"] == 12


def test_retell_error_muestra_el_cuerpo(monkeypatch):
    from app.nucleo import diagnostico_voz as d

    class R:
        status_code = 400
        text = "campo raro"

    monkeypatch.setenv("RETELL_API_KEY", "k")
    monkeypatch.setattr(d.httpx, "post", lambda *a, **k: R())
    assert "campo raro" in d.retell()["error"]
