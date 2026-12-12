"""Mac onu yazisi (Faz 5): sablon metin, istege bagli dil modeli.

Kural: dil modeli olasilik hesabina karismaz. Butun sayilar motorun JSON ciktisindan gelir; uretilen
metindeki her sayi JSON'la karsilastirilir, uyusmayan sayi varsa metin reddedilir ve sablon kullanilir.
Anahtar yoksa, aylik harcama siniri dolduysa ya da model hata verirse yine sablon metin uretilir.
"""

import json
import logging
import re
import sqlite3
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from matchsim import config

log = logging.getLogger(__name__)
DISCLAIMER = "Bu bir bahis tavsiyesi değildir."
BANNED = re.compile(r"\b(garanti\w*|kesin\w*|banko\w*)\b", re.IGNORECASE)
NUMBER = re.compile(r"(%\s?)?(\d+(?:[.,]\d+)?)(\s?%)?")
DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b")
TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
ATTEMPTS = 2


def _local(res: dict) -> datetime:
    return datetime.fromisoformat(res["kickoff_utc"]).astimezone(ZoneInfo(config.settings()["timezone"]))


def _pct(p: float) -> str:
    return f"%{p * 100:.0f}"


def _num(x: float, d: int = 2) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def template(res: dict) -> str:
    """Dil modeli olmadan, yalnizca JSON'daki sayilarla yazilan Turkce yorum."""
    h, a = res["home"]["name"], res["away"]["name"]
    k = res["markets"]
    x = k["1x2"]
    when = _local(res)
    fav = max(("1", h), ("2", a), key=lambda t: x[t[0]])
    gap = abs(x["1"] - x["2"])
    lead = (
        "Model iki takımı birbirine çok yakın görüyor"
        if gap < 0.08
        else f"Model {fav[1]} tarafını önde görüyor"
        if gap < 0.25
        else f"Model {fav[1]} tarafını açık ara favori görüyor"
    )
    eh, ea = k["exp_goals"]
    top = ", ".join(f"{i}-{j} ({_pct(p)})" for i, j, p in k["top_scores"][:3])
    parts = [
        f"{h} – {a}, {when:%d.%m.%Y %H:%M}.",
        f"{lead}: {h} kazanır {_pct(x['1'])}, beraberlik {_pct(x['X'])}, {a} kazanır {_pct(x['2'])}.",
        f"Beklenen gol {_num(eh)} – {_num(ea)}; en olası skorlar {top}.",
        f"2,5 üst olasılığı {_pct(k['over_under']['2.5']['ust'])}, karşılıklı gol olasılığı "
        f"{_pct(k['btts']['var'])}.",
    ]
    contrib = [
        (side, n, v)
        for side in ("home", "away")
        for n, v in res.get("contributions", {}).get(side, [])
        if n != "Lig gol ortalaması" and not n.startswith("Toplam gol")
    ]
    if contrib:
        side, n, v = max(contrib, key=lambda t: abs(t[2]))
        team = h if side == "home" else a
        parts.append(
            f"Tahmine en çok etki eden kalem: {n} ({team} için {'+' if v >= 0 else '−'}{_num(abs(v))} gol)."
        )
    if res.get("notes"):
        parts.append("Veri notu: " + " ".join(res["notes"]))
    parts.append(
        "Futbolda en olası sonuç bile sık sık gerçekleşmez; olasılıklar buna göre okunmalı. " + DISCLAIMER
    )
    return " ".join(parts)


def _allowed(res: dict) -> tuple[list[float], list[float], set[float]]:
    """(yuzdeler, ondalikli sayilar, tam sayilar): metinde gecebilecek her sayi JSON'dan turetilir."""
    pcts, nums = [], [float(i) for i in range(11)] + [i + 0.5 for i in range(5)]

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list | tuple):
            for x in v:
                walk(x)
        elif isinstance(v, int | float) and not isinstance(v, bool):
            nums.extend((float(v), abs(float(v))))
            if 0 < v < 1:
                pcts.append(v * 100)
                nums.append(1 / v)  # adil oran

    walk(
        {
            k: res.get(k)
            for k in ("markets", "ht_ft", "knockout", "lambda_home", "lambda_away", "contributions")
        }
    )
    notes = " ".join(res.get("notes") or []) + " ".join(str(t) for t in (res.get("tiers") or {}).values())
    noted = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:,\d+)?", notes)]  # veri notlari
    return pcts, nums + noted, set(range(11)) | {v for v in noted if v.is_integer()}


def check(text: str, res: dict) -> list[str]:
    """JSON'la uyusmayan sayilar ve yasakli ifadeler; bos liste = metin gecerli."""
    clean = text
    for side in ("home", "away"):  # takim adindaki sayilar (orn. "Schalke 04") denetlenmez
        clean = clean.replace(res[side]["name"], " ")
    pcts, nums, ints = _allowed(res)
    bad = [m.group(0) for m in BANNED.finditer(text)]
    if DISCLAIMER not in text:  # sorumluluk notu her metinde aynen bulunur (CLAUDE.md 0.2)
        bad.append("sorumluluk notu eksik")
    ko = _local(res)
    for pat, ok in ((DATE, f"{ko:%d.%m.%Y}"), (TIME, f"{ko:%H:%M}")):  # tarih/saat yalnizca macin kendisi
        bad += [m.group(0) for m in pat.finditer(clean) if m.group(0) != ok]
        clean = pat.sub(" ", clean)
    for m in NUMBER.finditer(clean):
        raw = m.group(2)
        val = float(raw.replace(",", "."))
        dec = len(raw.split(",")[-1].split(".")[-1]) if re.search(r"[.,]", raw) else 0
        tol = 0.5 * 10**-dec + 1e-9
        if m.group(1) or m.group(3):
            ok = any(abs(val - v) <= tol for v in pcts)
        elif dec == 0:  # yuzde olmayan tam sayi: skor/gol (0-10) ya da veri notundaki sayi
            ok = val in ints
        else:
            ok = any(abs(val - v) <= tol for v in nums)
        if not ok:
            bad.append(m.group(0).strip())
    return bad


SYSTEM = (
    "Sen bir futbol veri analistisin. Sana bir maç simülasyon motorunun JSON çıktısı verilecek. "
    "Bu çıktıyı Türkçe, 120-180 kelimelik akıcı bir maç önü yazısına çevir.\n"
    "Kurallar:\n"
    "- Yalnızca JSON'daki sayıları kullan; yeni sayı, istatistik, oyuncu bilgisi ya da tarih uydurma.\n"
    "- Olasılıkları yüzde olarak ve tam sayıya yuvarlayarak yaz (örnek: %47). Gol beklentisini iki "
    "ondalıkla yaz (örnek: 1,85).\n"
    "- 'garanti', 'kesin', 'banko' gibi ifadeler kullanma; her sonucu olasılığıyla anlat.\n"
    "- Maçın tarihini GG.AA.YYYY, saatini SS:DD biçiminde ve yerel saatle (kickoff_local) yaz.\n"
    "- Pazar anahtarlarının anlamı: 1x2 → '1' ev sahibi kazanır, 'X' beraberlik, '2' deplasman kazanır; "
    "double_chance → '1X' ev sahibi kazanır ya da berabere, '12' iki takımdan biri kazanır (beraberlik "
    "olmaz), 'X2' berabere ya da deplasman kazanır; over_under → anahtar gol sınırıdır, 'ust' bu sınırın "
    "üstünde, 'alt' altında toplam gol; btts → 'var' iki takım da gol atar, 'yok' en az biri atamaz; "
    "exp_goals → [ev sahibi, deplasman] beklenen gol.\n"
    "- Eksik veri notu varsa kısaca belirt.\n"
    f"- Son cümle aynen şu olsun: {DISCLAIMER}"
)


def _month_spend(conn: sqlite3.Connection) -> float:
    month = datetime.now(UTC).strftime("%Y-%m")
    row = conn.execute("SELECT coalesce(sum(usd), 0) FROM llm_usage WHERE created_utc LIKE ?", (f"{month}%",))
    return float(row.fetchone()[0])


def _payload(res: dict) -> str:
    keep = (
        "home",
        "away",
        "match_type",
        "kickoff_utc",
        "method",
        "lambda_home",
        "lambda_away",
        "tiers",
        "notes",
    )
    body = {k: res.get(k) for k in keep} | {
        "kickoff_local": f"{_local(res):%d.%m.%Y %H:%M}",
        "markets": {k: res["markets"][k] for k in ("1x2", "double_chance", "over_under", "btts", "exp_goals")}
        | {"top_scores": res["markets"]["top_scores"][:5]},
        "contributions": res.get("contributions"),
        "knockout": res.get("knockout"),
    }
    return json.dumps(body, ensure_ascii=False)


def _anthropic(model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    import anthropic

    client = anthropic.Anthropic(api_key=key)
    msg = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "low"},  # kisa yorum metni: dusuk efor yeterli
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # guvenlik filtresi reddederse sunucu uygun modelle yeniden dener
        messages=[{"role": "user", "content": _payload(res)}],
    )
    u = msg.usage
    if msg.stop_reason == "refusal":
        return None, u.input_tokens, u.output_tokens
    return "".join(b.text for b in msg.content if b.type == "text").strip(), u.input_tokens, u.output_tokens


def _chat(url: str, model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    """OpenAI uyumlu sohbet ucu (OpenAI ve OpenRouter)."""
    import requests

    r = requests.post(
        url,
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _payload(res)}],
        },
        timeout=120,
    )
    r.raise_for_status()
    d = r.json()
    u = d.get("usage") or {}
    tin, tout = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    choice = (d.get("choices") or [{}])[0]
    if choice.get("finish_reason") != "stop":  # icerik filtresi, token siniri, hata: metin kullanilmaz
        return None, tin, tout
    return (choice.get("message", {}).get("content") or "").strip(), tin, tout


def _openai(model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    # shortcut: OpenAI anahtariyla canli denenmedi (anahtar yok); ilk kullanimda dogrulanmali.
    return _chat("https://api.openai.com/v1/chat/completions", model, key, res)


def _openrouter(model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    return _chat("https://openrouter.ai/api/v1/chat/completions", model, key, res)


def _gemini(model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    import requests

    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "system_instruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"parts": [{"text": _payload(res)}]}],
        },
        timeout=120,
    )
    r.raise_for_status()
    d = r.json()
    u = d.get("usageMetadata", {})
    tout = u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)  # dusunme tokenlari da cikti
    cand = (d.get("candidates") or [{}])[0]
    if cand.get("finishReason") != "STOP":  # guvenlik filtresi, token siniri vb.: metin kullanilmaz
        return None, u.get("promptTokenCount", 0), tout
    text = "".join(
        p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought")
    )
    return text.strip(), u.get("promptTokenCount", 0), tout


CALLERS = {
    "anthropic": (_anthropic, "ANTHROPIC_API_KEY"),
    "openai": (_openai, "OPENAI_API_KEY"),
    "gemini": (_gemini, "GEMINI_API_KEY"),
    "openrouter": (_openrouter, "OPENROUTER_API_KEY"),
}


def free(provider: str, model: str) -> bool:
    """Fiyat 0 kabul edilen durumlar: Gemini ucretsiz katmani, OpenRouter ':free' modelleri."""
    if provider == "gemini":  # faturalandirma acik degilse ucret yok
        return True
    return provider == "openrouter" and (model.endswith(":free") or model == "openrouter/free")


def models(provider: str, key: str | None) -> list[tuple[str, list[float] | None]]:
    """Saglayicinin metin modelleri: [(model, [girdi, cikti] $/1M token ya da None)]."""
    import requests

    if provider == "openrouter":  # liste herkese acik, fiyatlar token basina dolar
        data = requests.get("https://openrouter.ai/api/v1/models", timeout=30).json()["data"]
        out = []
        for m in data:
            if "text" not in (m.get("architecture") or {}).get("output_modalities", ["text"]):
                continue
            price = [float(m["pricing"]["prompt"]) * 1e6, float(m["pricing"]["completion"]) * 1e6]
            out.append((m["id"], price if min(price) >= 0 else None))  # -1: degisken fiyat, elle girilir
        return sorted(out)
    if not key:
        return []
    if provider == "anthropic":
        import anthropic

        return sorted((m.id, None) for m in anthropic.Anthropic(api_key=key).models.list(limit=1000))
    if provider == "openai":
        r = requests.get(
            "https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=30
        )
        r.raise_for_status()
        return sorted((m["id"], None) for m in r.json()["data"])
    if provider == "gemini":
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": key},
            params={"pageSize": 1000},
            timeout=30,
        )
        r.raise_for_status()
        return sorted(
            (m["name"].removeprefix("models/"), None)
            for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        )
    return []


def write(conn: sqlite3.Connection, res: dict) -> dict:
    """{'text', 'source', 'note'}: dil modeli kosullar uygunsa, yoksa sablon."""
    cfg = config.settings().get("preview", {})
    provider = cfg.get("provider", "none")
    if provider not in CALLERS:
        return {"text": template(res), "source": "Şablon", "note": None}
    fn, env = CALLERS[provider]
    key, model = config.env(env), cfg.get("model", {}).get(provider)
    price = cfg.get("price_per_mtok", {}).get(provider, [0, 0])
    limit = float(cfg.get("monthly_limit_usd", 0))
    reason = (
        "anahtar girilmedi"
        if not key
        else "model adı girilmedi"
        if not model
        else "fiyat girilmedi, harcama sınırlanamıyor"
        if not all(price) and not free(provider, model)
        else f"aylık harcama sınırı ({limit:.2f} $) doldu"
        if all(price) and _month_spend(conn) >= limit
        else None
    )
    if reason:
        return {"text": template(res), "source": "Şablon", "note": f"Dil modeli kullanılmadı: {reason}."}
    for _ in range(ATTEMPTS):
        try:
            text, tin, tout = fn(model, key, res)
        except Exception as e:  # ag/anahtar/kota hatasi: sablona dus, anahtari loglama
            log.warning("mac onu yazisi: %s hatasi (%s)", provider, type(e).__name__)
            return {
                "text": template(res),
                "source": "Şablon",
                "note": f"Dil modeli hata verdi ({type(e).__name__}).",
            }
        usd = (tin * price[0] + tout * price[1]) / 1e6
        conn.execute(
            "INSERT INTO llm_usage (created_utc, provider, model, input_tokens, output_tokens, usd)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), provider, model, tin, tout, usd),
        )
        conn.commit()
        if text and not check(text, res):
            return {"text": text, "source": f"Dil modeli ({model})", "note": None}
        if all(price) and _month_spend(conn) >= limit:
            break
    return {
        "text": template(res),
        "source": "Şablon",
        "note": "Dil modelinin metni JSON'la uyuşmayan sayı içerdiği için reddedildi.",
    }
