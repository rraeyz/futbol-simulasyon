from matchsim import preview
from matchsim.sim import analytic


def _res():
    m = analytic.score_matrix(1.85, 1.10, -0.05)
    return {
        "home": {"name": "Schalke 04"},
        "away": {"name": "Galatasaray"},
        "kickoff_utc": "2026-12-12T17:00:00+00:00",
        "match_type": "league",
        "lambda_home": 1.85,
        "lambda_away": 1.10,
        "markets": analytic.markets(m),
        "contributions": {"home": [("Ev avantajı", 0.24)], "away": [("Hücum gücü", -0.31)]},
        "notes": ["Galatasaray: veritabanında 30'dan az maç var (12 / 45 maç)."],
        "tiers": {"home": ["C", "x"], "away": ["C", "x"]},
    }


def test_template_numbers_all_come_from_json():
    r = _res()
    t = preview.template(r)
    assert preview.check(t, r) == [], preview.check(t, r)
    assert "12.12.2026 20:00" in t and preview.DISCLAIMER in t  # Istanbul saati
    assert not preview.BANNED.search(t)


def test_check_rejects_invented_numbers_and_banned_words():
    r = _res()
    p1 = round(r["markets"]["1x2"]["1"] * 100)
    assert preview.check(f"Ev sahibi %{p1} ile önde.", r) == []
    pcts = preview._allowed(r)[0]
    fake = next(k for k in range(1, 100) if all(abs(k - v) > 0.5 for v in pcts))
    assert preview.check(f"Ev sahibi %{fake} ile önde.", r)  # JSON'da olmayan yuzde
    assert preview.check("Son 7 maçında 19 gol attı.", r)  # JSON'da olmayan istatistik
    assert preview.check("Bu maç banko.", r)
    assert preview.check("Maç 13.12.2026 tarihinde.", r)  # yanlis tarih


def test_write_falls_back_to_template_and_tracks_spend(conn, monkeypatch):
    r = _res()
    assert preview.write(conn, r)["source"] == "Şablon"  # varsayilan: dil modeli yok
    cfg = {
        "provider": "anthropic",
        "monthly_limit_usd": 1.0,
        "model": {"anthropic": "m"},
        "price_per_mtok": {"anthropic": [4.0, 20.0]},
    }
    monkeypatch.setattr(preview.config, "settings", lambda: {"preview": cfg, "timezone": "Europe/Istanbul"})
    monkeypatch.setattr(preview.config, "env", lambda name: None)
    assert "anahtar" in preview.write(conn, r)["note"]
    monkeypatch.setattr(preview.config, "env", lambda name: "k")
    good = preview.template(r)
    calls = []
    caller = lambda model, key, res: calls.append(1) or (good, 1000, 500)  # noqa: E731
    monkeypatch.setitem(preview.CALLERS, "anthropic", (caller, "ANTHROPIC_API_KEY"))
    out = preview.write(conn, r)
    assert out["source"] == "Dil modeli (m)" and len(calls) == 1
    bad = lambda model, key, res: calls.append(1) or ("Ev sahibi %99 kazanır.", 1000, 500)  # noqa: E731
    monkeypatch.setitem(preview.CALLERS, "anthropic", (bad, "ANTHROPIC_API_KEY"))
    out = preview.write(conn, r)
    assert out["source"] == "Şablon" and "reddedildi" in out["note"] and len(calls) == 1 + preview.ATTEMPTS
    spent = conn.execute("SELECT sum(usd) FROM llm_usage").fetchone()[0]
    assert abs(spent - 3 * (1000 * 4 + 500 * 20) / 1e6) < 1e-12
    cfg["monthly_limit_usd"] = spent
    assert "sınırı" in preview.write(conn, r)["note"]


def test_gemini_free_tier_and_response_parsing(conn, monkeypatch):
    r = _res()
    good = preview.template(r)
    sent = {}

    class Resp:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    def post(url, headers, json, timeout):
        sent.update(url=url, headers=headers, json=json)
        return Resp(sent["reply"])

    import requests

    monkeypatch.setattr(requests, "post", post)
    usage = {"promptTokenCount": 800, "candidatesTokenCount": 300, "thoughtsTokenCount": 100}
    sent["reply"] = {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": good}]}}],
        "usageMetadata": usage,
    }
    cfg = {"provider": "gemini", "monthly_limit_usd": 0.0, "model": {"gemini": "g"}, "price_per_mtok": {}}
    monkeypatch.setattr(preview.config, "settings", lambda: {"preview": cfg, "timezone": "Europe/Istanbul"})
    monkeypatch.setattr(preview.config, "env", lambda name: "k")
    out = preview.write(conn, r)  # fiyat 0 ve sinir 0: ucretsiz katmanda yine calisir
    assert out["source"] == "Dil modeli (g)" and out["text"] == good
    assert sent["url"].endswith("/models/g:generateContent") and sent["headers"] == {"x-goog-api-key": "k"}
    assert sent["json"]["system_instruction"]["parts"][0]["text"] == preview.SYSTEM
    row = conn.execute("SELECT input_tokens, output_tokens, usd FROM llm_usage").fetchone()
    assert tuple(row) == (800, 400, 0.0)
    sent["reply"] = {"candidates": [{"finishReason": "SAFETY"}], "usageMetadata": usage}
    assert preview.write(conn, r)["source"] == "Şablon"
