"""Paylasilabilir analiz kartlari (SVG) ve acik raporlar (Markdown): mac, sezon ve performans."""

import html


def _pct(p: float, d: int = 1) -> str:
    return f"%{p * 100:.{d}f}".replace(".", ",")


def _num(x: float | None, d: int = 2) -> str:
    return "—" if x is None else f"{x:.{d}f}".replace(".", ",")


def _band(ranges: dict | None, key: str) -> str:
    if not ranges or key not in ranges:
        return ""
    lo, hi = ranges[key]
    return f" ({_pct(lo, 0)}–{_pct(hi, 0)})"


def match_card_svg(res: dict, ranges: dict | None = None, local_time: str = "") -> str:
    """800x440 paylasilabilir mac analiz karti (saf SVG; harici kutuphane gerektirmez)."""
    mk = res["markets"]
    p1, px, p2 = mk["1x2"]["1"], mk["1x2"]["X"], mk["1x2"]["2"]
    home = html.escape(str(res["home"]["name"]))
    away = html.escape(str(res["away"]["name"]))
    th = html.escape(str(res["tiers"]["home"][0]))
    ta = html.escape(str(res["tiers"]["away"][0]))
    method = html.escape(str(res.get("method") or "Dixon-Coles"))
    when = html.escape(local_time or str(res.get("kickoff_utc", ""))[:16].replace("T", " "))
    w_tot = 720
    w1 = max(2, round(w_tot * p1))
    wx = max(2, round(w_tot * px))
    w2 = max(2, w_tot - w1 - wx)
    scores = "  ·  ".join(
        f"{a}-{b} ({_pct(p, 1)})" for a, b, p in (mk.get("top_scores") or [])[:3]
    )
    ou25 = mk["over_under"]["2.5"]["ust"]
    btts = mk["btts"]["var"]
    dc12 = mk["double_chance"]["12"]
    lh = _num(res["lambda_home"], 2)
    la = _num(res["lambda_away"], 2)
    b1 = html.escape(_band(ranges, "1"))
    bx = html.escape(_band(ranges, "X"))
    b2 = html.escape(_band(ranges, "2"))
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="800" height="440" viewBox="0 0 800 440">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
  </defs>
  <rect width="800" height="440" rx="18" fill="url(#bg)"/>
  <text x="40" y="42" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="14" font-weight="600">
    FUTBOL MAÇ SİMÜLASYONU · {when} · {method}
  </text>
  <text x="40" y="92" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="28" font-weight="700">
    {home}  –  {away}
  </text>
  <text x="40" y="120" fill="#cbd5e1" font-family="system-ui,sans-serif" font-size="14">
    Beklenen gol (λ): {lh} – {la}   ·   Veri kademesi: Ev {th} / Deplasman {ta}
  </text>
  <rect x="40" y="148" width="{w1}" height="28" rx="6" fill="#16a34a"/>
  <rect x="{40 + w1}" y="148" width="{wx}" height="28" fill="#64748b"/>
  <rect x="{40 + w1 + wx}" y="148" width="{w2}" height="28" rx="6" fill="#2563eb"/>
  <text x="40" y="204" fill="#4ade80" font-family="system-ui,sans-serif" font-size="16" font-weight="700">
    MS 1: {_pct(p1)}{b1}
  </text>
  <text x="315" y="204" fill="#cbd5e1" font-family="system-ui,sans-serif" font-size="16" font-weight="700">
    Beraberlik: {_pct(px)}{bx}
  </text>
  <text x="580" y="204" fill="#60a5fa" font-family="system-ui,sans-serif" font-size="16" font-weight="700">
    MS 2: {_pct(p2)}{b2}
  </text>
  <rect x="40" y="232" width="228" height="78" rx="12" fill="#0b1220" stroke="#334155"/>
  <text x="58" y="260" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="13">2,5 ÜST</text>
  <text x="58" y="294" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="24" font-weight="700">
    {_pct(ou25)}
  </text>
  <rect x="286" y="232" width="228" height="78" rx="12" fill="#0b1220" stroke="#334155"/>
  <text x="304" y="260" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="13">KARŞILIKLI GOL</text>
  <text x="304" y="294" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="24" font-weight="700">
    {_pct(btts)}
  </text>
  <rect x="532" y="232" width="228" height="78" rx="12" fill="#0b1220" stroke="#334155"/>
  <text x="550" y="260" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="13">ÇİFTE ŞANS 12</text>
  <text x="550" y="294" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="24" font-weight="700">
    {_pct(dc12)}
  </text>
  <text x="40" y="352" fill="#cbd5e1" font-family="system-ui,sans-serif" font-size="15">
    En olası skorlar: {html.escape(scores)}
  </text>
  <line x1="40" y1="384" x2="760" y2="384" stroke="#334155"/>
  <text x="40" y="414" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="13">
    Bu bir bahis tavsiyesi değildir. Olasılıklar ve %80 güven aralıkları istatistiksel model çıktısıdır.
  </text>
</svg>"""


def match_markdown(
    res: dict,
    ranges: dict | None = None,
    ctx: dict | None = None,
    local_time: str = "",
) -> str:
    """Paylasilabilir Turkce Markdown mac analiz ozeti."""
    mk = res["markets"]
    lines = [
        f"# {res['home']['name']} – {res['away']['name']}",
        f"- **Tarih:** {local_time or res.get('kickoff_utc', '')[:16]}",
        f"- **Yöntem:** {res.get('method', '—')} · **Veri kademesi:** "
        f"Ev {res['tiers']['home'][0]} / Deplasman {res['tiers']['away'][0]}",
        f"- **Beklenen gol (λ):** {_num(res['lambda_home'])} – {_num(res['lambda_away'])}",
        "",
        "## Olasılıklar (ve %80 güven aralığı)",
        f"- **MS 1 ({res['home']['name']}):** {_pct(mk['1x2']['1'])}{_band(ranges, '1')}",
        f"- **Beraberlik (X):** {_pct(mk['1x2']['X'])}{_band(ranges, 'X')}",
        f"- **MS 2 ({res['away']['name']}):** {_pct(mk['1x2']['2'])}{_band(ranges, '2')}",
        f"- **2,5 Üst:** {_pct(mk['over_under']['2.5']['ust'])}{_band(ranges, 'ust25')} · "
        f"**KG Var:** {_pct(mk['btts']['var'])}{_band(ranges, 'kg')}",
        f"- **Çifte Şans 12:** {_pct(mk['double_chance']['12'])}{_band(ranges, 'dc12')}",
        "",
        "## En olası skorlar",
    ]
    for a, b, p in (mk.get("top_scores") or [])[:5]:
        lines.append(f"- **{a}-{b}:** {_pct(p)}")
    if ctx:
        lines += ["", "## Bağlam (açıklayıcı)"]
        if ctx.get("rest_home") is not None or ctx.get("rest_away") is not None:
            lines.append(
                f"- **Dinlenme günü:** Ev {ctx.get('rest_home', '—')} gün / "
                f"Deplasman {ctx.get('rest_away', '—')} gün"
            )
        if ctx.get("travel_km") is not None:
            lines.append(
                f"- **Deplasman mesafesi:** {ctx['travel_km']} km "
                f"(rakım: {ctx.get('altitude_m', '—')} m)"
            )
        wx = ctx.get("weather") or {}
        if wx.get("temp_c") is not None:
            lines.append(
                f"- **Maç saati hava ({wx.get('city', '')}):** {_num(wx['temp_c'], 1)} °C, "
                f"rüzgar {_num(wx.get('wind_kmh'), 0)} km/s, yağış {_num(wx.get('precip_mm'), 1)} mm"
            )
    lines += ["", "> Bu bir bahis tavsiyesi değildir."]
    return "\n".join(lines)


def season_markdown(r: dict, league_name: str) -> str:
    """Sezon simulasyonu ozet raporu (Markdown tablo)."""
    places = r.get("places") or []
    labels = {
        "champion": "Şamp.",
        "top2": "İlk 2",
        "top4": "İlk 4",
        "europe": "Avrupa",
        "relegation": "Düşme",
    }
    cols = ["#", "Takım", "O", "P", "B. Puan", *[labels.get(k, k) for k in places]]
    lines = [
        f"# {league_name} — {r['season']}-{r['season'] + 1} Sezon Simülasyonu",
        f"Oynanan: {r['played']} · Kalan: {r['remaining']} maç",
        "",
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for row in sorted(r["table"], key=lambda x: x["rank"]):
        vals = [
            str(row["rank"]),
            str(row["team"]),
            str(row["played"]),
            str(row["points"]),
            _num(row["xpts"], 1),
            *[_pct(float(row.get(k, 0.0)), 1) for k in places],
        ]
        lines.append("| " + " | ".join(vals) + " |")
    lines += ["", "> Bu bir bahis tavsiyesi değildir."]
    return "\n".join(lines)


def performance_markdown(
    done: list[dict],
    diag: dict,
    cal: dict | None = None,
    lc: dict | None = None,
    ctx_ab: dict | None = None,
) -> str:
    """Acik performans karnesi (Markdown): RPS, pazar Brier skorlari, dilim kalibrasyonu, ablasyonlar."""
    lines = [
        "# Futbol Maç Simülasyonu — Açık Performans Karnesi",
        f"- **Sonuçlanan kilitli tahmin:** {len(done)}",
    ]
    if done:
        avg_rps = sum(r["rps"] for r in done) / len(done)
        lines.append(f"- **Ortalama RPS (1-X-2):** {_num(avg_rps, 4)}")
        both = [r for r in done if "market_rps" in r]
        if both:
            m_rps = sum(r["rps"] for r in both) / len(both)
            p_rps = sum(r["market_rps"] for r in both) / len(both)
            lines.append(
                f"- **Piyasa kıyası ({len(both)} maç):** Model {_num(m_rps, 4)} / "
                f"Piyasa {_num(p_rps, 4)}"
            )
    if diag and diag.get("n"):
        lines += [
            "",
            "## Pazar Kalibrasyonu",
            f"- **2,5 Alt/Üst Brier:** {_num(diag['brier_ou25'], 4)} "
            f"(ortalama tahmin {_pct(diag['ou25_pred'])} · gerçekleşen {_pct(diag['ou25_actual'])})",
            f"- **Çifte Şans 12 Brier:** {_num(diag['brier_dc12'], 4)} "
            f"(ortalama tahmin {_pct(diag['dc12_pred'])} · gerçekleşen {_pct(diag['dc12_actual'])})",
        ]
        if diag.get("buckets"):
            lines += [
                "",
                "## Yüksek Güven Dilimleri",
                "| Dilim | Adet | Model Ort. | Gerçekleşen | Sapma | Durum |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            for b in diag["buckets"]:
                flag = "⚠️ Aşırı emin" if b["asiri_emin"] else "✅ Dengeli"
                lines.append(
                    f"| {b['dilim']} | {b['adet']} | {_pct(b['tahmin'])} | {_pct(b['gercek'])} "
                    f"| {_pct(b['sapma'])} | {flag} |"
                )
    if cal:
        lines += [
            "",
            f"- **Otomatik sıcaklık kalibrasyonu:** {'Aktif' if cal.get('active') else 'Kapalı'} "
            f"(a = {_num(cal.get('a', 1.0), 2)})",
        ]
    if lc:
        lines.append(
            f"- **Kadro katmanı ablasyonu:** {'Aktif' if lc.get('enabled') else 'Kapalı'} "
            f"(hazır lig: {len(lc.get('ready_leagues') or [])})"
        )
    if ctx_ab:
        lines.append(
            f"- **Bağlam katmanı ablasyonu:** {'Aktif' if ctx_ab.get('improved') else 'Açıklayıcı'} "
            f"(örnek: {ctx_ab.get('n', 0)} maç)"
        )
    lines += ["", "> Bu bir bahis tavsiyesi değildir."]
    return "\n".join(lines)
