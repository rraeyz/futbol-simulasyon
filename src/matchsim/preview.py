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

from matchsim import config, dossier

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
    ]
    if not res.get("dossier"):  # analiz dosyasi varsa pazarlar tekrar edilmez (ekranda zaten var)
        parts += [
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
    body = " ".join(parts)
    if res.get("dossier"):
        body += "\n\n" + _analysis(res)
    rp_text = _risk_profiles_text(res)
    if rp_text:
        body += "\n\n" + rp_text
    return (
        body
        + "\n\nFutbolda en olası sonuç bile sık sık gerçekleşmez; olasılıklar buna göre okunmalı. "
        + DISCLAIMER
    )


def _risk_profiles_text(res: dict) -> str:
    """Sablon ciktisi icin 3 risk profilindeki one cikan pazar ozetini uretir."""
    rp = _risk_profiles(res)
    labels = (
        ("temkinli", "Temkinli profil"),
        ("dengeli", "Dengeli profil"),
        ("riskli", "Yüksek getirili / Riskli profil"),
    )
    lines = []
    for key, title in labels:
        items = rp.get(key) or []
        if not items:
            continue
        desc = ", ".join(
            f"{it['pazar']} ({_pct(it['olasilik'])}, adil oran {_num(it['adil_oran'])})" for it in items
        )
        lines.append(f"- **{title}:** {desc}.")
    if not lines:
        return ""
    return "**Öne Çıkan Pazarlar ve Risk Profilleri**\n\n" + "\n".join(lines)


def _team_lines(t: dict, home: bool) -> list[str]:
    """Analiz dosyasindan tek takimin durumu (sablon; yalnizca dosyadaki sayilar)."""
    name, f, out = t["takim"], t["form"], []
    last = f.get("son_maclar") or []
    if not last:
        return [f"{name} için veritabanında bitmiş maç yok; yorum yalnızca modele dayanıyor."]
    seq = "-".join(g["sonuc"] for g in last)
    key = next((k for k in f if k.startswith("son_") and k != "son_maclar"), None)
    line = f"{name} son maçlarında {seq} serisinde"
    if key:
        x = f[key]
        line += (
            f"; son {key.split('_')[1]} maçta {x['galibiyet']} galibiyet, {x['beraberlik']} beraberlik, "
            f"{x['maglubiyet']} mağlubiyet, maç başına {_num(x['attigi_gol_ort'])} gol atıp "
            f"{_num(x['yedigi_gol_ort'])} gol yedi"
        )
    out.append(line + ".")
    xg = f.get("xg")
    if xg:
        d, c = xg["gol_eksi_xg"], xg["yenilen_eksi_rakip_xg"]
        if abs(d) >= 2:
            out.append(
                f"Attığı gol xG'sinin {_num(abs(d), 1)} {'üstünde' if d > 0 else 'altında'}: "
                + ("bitiricilik ya da şans; bu fark genelde sürmez." if d > 0 else "üretiyor ama atamıyor.")
            )
        if abs(c) >= 2:
            out.append(
                f"Yediği gol rakip xG'sinin {_num(abs(c), 1)} {'üstünde' if c > 0 else 'altında'}: "
                + ("savunma beklenenden kötü sonuç almış." if c > 0 else "kaleci ya da şans yardım etmiş.")
            )
    pos = t.get("lig_sirasi")
    if pos:
        out.append(
            f"{pos['lig']} sıralamasında {pos['takim_sayisi']} takım içinde {pos['sira']}. sırada "
            f"({pos['oynanan']} maçta {pos['puan']} puan)."
        )
    venue = t.get("ev_deplasman_kaydi")
    if venue:
        where = "iç saha" if home else "deplasman"
        out.append(
            f"Son {venue['mac']} {where} maçında {venue['galibiyet']} galibiyet, {venue['beraberlik']} "
            f"beraberlik, {venue['maglubiyet']} mağlubiyet."
        )
    return out


def _analysis(res: dict) -> str:
    d = res["dossier"]
    h, a = d["ev_sahibi"], d["deplasman"]
    secs = ["**Durum**\n\n" + " ".join(_team_lines(h, True) + _team_lines(a, False))]
    squad = []
    for t in (h, a):
        regular = [m for m in t["eksikler"] if m["son_1_yil_ilk11"] >= 5 or m["gol"] + m["asist"] >= 3]
        if regular:
            squad.append(
                f"{t['takim']} için önemli eksikler: "
                + ", ".join(
                    f"{m['ad']} ({m['neden'] or 'eksik'}; {m['son_1_yil_ilk11']} maç ilk 11, {m['gol']} gol)"
                    for m in regular
                )
                + "."
            )
        elif t.get("eksik_durumu") == "sakatlik_verisi_cekilmedi_bilinmiyor":
            squad.append(f"{t['takim']} için sakat/cezalı verisi çekilmedi (bilinmiyor).")
        elif t["eksikler"]:
            squad.append(f"{t['takim']} tarafında eksikler var ama düzenli ilk 11 oyuncusu değiller.")
        stars = [k["ad"] for k in t["kilit_oyuncular"] if k["bugunku_11de"]]
        if stars:
            squad.append(f"{t['takim']} için kilit isimlerden sahada: {', '.join(stars)}.")
        if t["kadro_kaynagi"] == "Tahmini 11":
            squad.append(f"{t['takim']} kadrosu tahmini; resmi 11 açıklanınca yeniden simüle etmek iyi olur.")
        elif not t["ilk_11"]:
            squad.append(f"{t['takim']} için kadro verisi yok; kadro etkisi hesaba girmedi.")
    if squad:
        secs.append("**Kadro**\n\n" + " ".join(squad))
    watch = []
    rest = [t["form"].get("dinlenme_gun") for t in (h, a)]
    if None not in rest and abs(rest[0] - rest[1]) >= 2 and max(rest) <= 30:  # eski veride anlamsiz
        fresh = h if rest[0] > rest[1] else a
        ctx_note = (
            " (modele dahil)"
            if d.get("baglam_modele_dahil")
            else " (açıklayıcı bilgi; modele dahil değil)"
        )
        watch.append(
            f"Dinlenme farkı: {h['takim']} {rest[0]} gün, {a['takim']} {rest[1]} gün; "
            f"{fresh['takim']} daha dinç{ctx_note}."
        )
    if d.get("piyasa"):
        m_raw, k_raw = d["piyasa"]["piyasa_1x2"], d["piyasa"]["model_1x2"]
        m = [m_raw[o] for o in ("1", "X", "2")] if isinstance(m_raw, dict) else list(m_raw)
        k = [k_raw[o] for o in ("1", "X", "2")] if isinstance(k_raw, dict) else list(k_raw)
        gap = max(range(3), key=lambda i: abs(m[i] - k[i]))
        if abs(m[gap] - k[gap]) >= 0.05:
            label = ("ev sahibi galibiyeti", "beraberlik", "deplasman galibiyeti")[gap]
            watch.append(
                f"Piyasa ({d['piyasa']['kaynak']}) {label} için {_pct(m[gap])} görüyor, model "
                f"{_pct(k[gap])}; piyasa genelde daha iyi kalibre olduğundan bu fark modelin bilmediği bir "
                "bilgiye işaret edebilir."
            )
    weak = [t["takim"] for t in (h, a) if t["veri_kademesi"] in ("C", "M")]
    if weak:
        watch.append(f"{', '.join(weak)} için oyuncu verisi zayıf; tahmin takım gücüne dayanıyor.")
    if watch:
        secs.append("**İzlenecekler**\n\n" + " ".join(watch))
    return "\n\n".join(secs)


def _risk_profiles(res: dict) -> dict[str, list[dict]]:
    """Modelin kesin olasiliklarindan birbiriyle celismeyen 3 risk profili uretir.

    Temkinli ve Dengeli profiller ana yonu verir; Yuksek Getirili/Riskli profil Dengeli'nin
    tam ziddini degil, ana senaryoyla tutarli yuksek oranli secenekleri (2+ fark, kombine,
    ilk 3 skor kumesi, 3.5 Ust/1.5 Alt) sunar.
    """
    k = res["markets"]
    h, a = res["home"]["name"], res["away"]["name"]
    p1, px, p2 = float(k["1x2"]["1"]), float(k["1x2"]["X"]), float(k["1x2"]["2"])
    fav_side = "1" if p1 >= p2 else "2"
    fav_name = h if fav_side == "1" else a
    ou25_u = float(k["over_under"]["2.5"]["ust"])
    ou25_a = float(k["over_under"]["2.5"]["alt"])
    btts_v = float(k["btts"]["var"])
    btts_y = float(k["btts"]["yok"])

    # Birbiriyle celismemesi icin her cift pazardan yalniz baskin yon secilir
    dominant = [
        (f"MS {fav_side} ({fav_name})", p1 if fav_side == "1" else p2),
        (
            "Çifte Şans 1X" if fav_side == "1" else "Çifte Şans X2",
            float(k["double_chance"]["1X" if fav_side == "1" else "X2"]),
        ),
        ("Çifte Şans 12", float(k["double_chance"]["12"])),
        ("1,5 Üst", float(k["over_under"]["1.5"]["ust"])),
        ("2,5 Üst" if ou25_u >= ou25_a else "2,5 Alt", max(ou25_u, ou25_a)),
        ("3,5 Alt" if ou25_a >= 0.45 else "3,5 Üst", float(
            k["over_under"]["3.5"]["alt"] if ou25_a >= 0.45 else k["over_under"]["3.5"]["ust"]
        )),
        ("KG Var" if btts_v >= btts_y else "KG Yok", max(btts_v, btts_y)),
    ]
    dominant.sort(key=lambda t: -t[1])

    def _fmt(items: list[tuple[str, float]]) -> list[dict]:
        out, seen = [], set()
        for name, p in items:
            if name in seen or p <= 0.02:
                continue
            seen.add(name)
            out.append(
                {
                    "pazar": name,
                    "olasilik": round(float(p), 2),
                    "adil_oran": round(1.0 / float(p), 2),
                }
            )
            if len(out) >= 3:
                break
        return out

    temkinli = _fmt([(n, p) for n, p in dominant if 0.68 <= p <= 0.94])
    dengeli = _fmt([(n, p) for n, p in dominant if 0.50 <= p < 0.68])

    # Yuksek getirili / riskli: ana senaryoyla tutarli yuksek oranli turetilmis pazarlar
    riskli_cands: list[tuple[str, float]] = []
    mat = res.get("matrix") or k.get("matrix")
    if mat:
        p_hcap = 0.0
        p_combo = 0.0
        p_cs_win = 0.0
        for i, row in enumerate(mat):
            for j, prob in enumerate(row):
                pv = float(prob)
                if fav_side == "1":
                    if i - j >= 2:
                        p_hcap += pv
                    if i > j and (i + j) >= 3:
                        p_combo += pv
                    if i > j and j == 0:
                        p_cs_win += pv
                else:
                    if j - i >= 2:
                        p_hcap += pv
                    if j > i and (i + j) >= 3:
                        p_combo += pv
                    if j > i and i == 0:
                        p_cs_win += pv
        if 0.15 <= p_combo <= 0.50:
            riskli_cands.append((f"MS {fav_side} ({fav_name}) ve 2,5 Üst", p_combo))
        if 0.15 <= p_hcap <= 0.50:
            riskli_cands.append((f"{fav_name} 2+ farkla kazanır (-1,5 Handikap)", p_hcap))
        if 0.15 <= p_cs_win <= 0.50:
            riskli_cands.append((f"{fav_name} gol yemeden kazanır", p_cs_win))
    top3 = list(k.get("top_scores") or [])[:3]
    if top3:
        top3_lbl = " / ".join(f"{i}-{j}" for i, j, _ in top3)
        top3_p = sum(float(p) for _, _, p in top3)
        if 0.15 <= top3_p <= 0.55:
            riskli_cands.append((f"En olası 3 skor kümesi ({top3_lbl})", top3_p))
    # Baski yone uygun 3.5 Ust veya MS X ekle (celismeden)
    if ou25_u >= ou25_a:
        p35 = float(k["over_under"]["3.5"]["ust"])
        if 0.18 <= p35 <= 0.48:
            riskli_cands.append(("3,5 Üst", p35))
    elif 0.18 <= px <= 0.45:
        riskli_cands.append(("MS X (Beraberlik)", px))
    riskli_cands.sort(key=lambda t: -t[1])
    riskli = _fmt(riskli_cands)
    return {"temkinli": temkinli, "dengeli": dengeli, "riskli": riskli}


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
    eh, ea = res["markets"]["exp_goals"]
    nums.append(eh + ea)  # toplam beklenen gol (modele de verilir)
    walk(_risk_profiles(res))
    if res.get("review"):
        walk(res["review"])
    ints = set(range(13))  # skorlar 0-10, "ilk 11" ve "Cifte Sans 12"
    if res.get("dossier"):  # analiz dosyasinin sayilari (form, gol ortalamasi, oyuncu golleri, sira ...)
        mark = len(nums)
        walk(res["dossier"])
        ints |= {v for v in nums[mark:] if float(v).is_integer()}
    notes = " ".join(res.get("notes") or []) + " ".join(str(t) for t in (res.get("tiers") or {}).values())
    noted = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:,\d+)?", notes)]  # veri notlari
    return pcts, nums + noted, ints | {v for v in noted if v.is_integer()}


def check(text: str, res: dict) -> list[str]:
    """JSON'la uyusmayan sayilar ve yasakli ifadeler; bos liste = metin gecerli."""
    clean = text
    names = {res[side]["name"] for side in ("home", "away")} | dossier.strings(res.get("dossier"))
    for name in sorted(names, key=len, reverse=True):  # addaki sayilar (orn. "Schalke 04") denetlenmez
        clean = clean.replace(name, " ")
    pcts, nums, ints = _allowed(res)
    bad = [m.group(0) for m in BANNED.finditer(text)]
    if DISCLAIMER not in text:  # sorumluluk notu her metinde aynen bulunur (CLAUDE.md 0.2)
        bad.append("sorumluluk notu eksik")
    ko = _local(res)
    days = {f"{ko:%d.%m.%Y}"} | dossier.dates(res.get("dossier"))  # macin ve son maclarin tarihleri
    for pat, ok in ((DATE, days), (TIME, {f"{ko:%H:%M}"})):
        bad += [m.group(0) for m in pat.finditer(clean) if m.group(0) not in ok]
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
    "Sen deneyimli, net ve sistematik bir futbol analistisin. Sana bir maç simülasyon motorunun kesin "
    "olasılık çıktısı, birbiriyle tutarlı 3 risk profilindeki öne çıkan pazarlar (risk_profilleri) ve "
    "takım analiz dosyası (form, xG, turnuva dağılımı, dinlenme günü, baglam_modele_dahil, lig sırası, "
    "ilk 11, eksik_durumu, sakat/cezalılar, kilit oyuncular, piyasa oranları ve maç bitmişse mac_sonucu) "
    "verilecek.\n"
    "Dağınık uzun paragraflar yazma; aşağıdaki kısa, net ve taranabilir Markdown başlıklarını kullan:\n"
    "### ⚡ Tek Bakışta Özet\n"
    "2-3 cümlede maçın ana hikayesini, modelin yönünü ve varsa piyasayla farkını netçe özetle (model "
    "oranlarıyla piyasa oranlarını birbirine karıştırmadan ayrı ayrı belirt).\n"
    "### 📊 Form, xG ve Oyun Dinamiği\n"
    "İki takımın son formunu, xG sapmasını ve savunma direncini 3-4 kısa maddeyle yaz. xG kıyasını "
    "YALNIZCA `xg` bloğundaki aynı maçların gol ortalamasıyla yap (`ayni_maclarda_attigi_gol_ort` / "
    "`ayni_maclarda_yedigi_gol_ort`); eğer `turnuva_dagilimi` varsa Avrupa ve lig maçlarını birbirine "
    "karıştırmadan ayrı belirt.\n"
    "### 🧩 Kadro ve Eşleşme\n"
    "İlk 11'in resmi mi tahmini mi olduğunu yaz. `eksik_durumu` 'sakatlik_verisi_cekilmedi_bilinmiyor' ise "
    "açıkça 'sakat/cezalı verisi bu maç için çekilmedi (bilinmiyor)' de; asla 'bildirilen eksik yok' yazma. "
    "Tahmini 11'de görünmeyen bir kilit oyuncu için kesin sakat/yok deme, 'son maç ilk 11'inde olmadığı için "
    "tahmini 11'de yer almadı' diye belirt. Dinlenme farkını yazarken `baglam_modele_dahil` false ise "
    "bunun modele dahil olmadığını (yalnızca açıklayıcı bilgi olduğunu) açıkça söyle.\n"
    "### 🎯 Öne Çıkan Pazarlar ve Risk Profilleri\n"
    "Yalnızca `risk_profilleri` içindeki kesin model olasılıklarını ve adil oranlarını kullanarak:\n"
    "- **Temkinli profil** (yüksek olasılıklı ana yön)\n"
    "- **Dengeli profil** (orta risk / uyumlu yön)\n"
    "- **Yüksek getirili / Riskli profil** (ana senaryoyla tutarlı yüksek oranlı seçenekler)\n"
    "başlıklarında hangi pazarların matematiksel olarak öne çıktığını özetle (bahis tavsiyesi değil, "
    "model olasılıklarının senaryo ve kupon adayı özetidir).\n"
    "### ⚠️ Modelin Eleştirisi ve Riskler\n"
    "Veri kademesi, kadro/sakatlık belirsizliği, xG sapması veya piyasayla farka göre modelin hangi "
    "senaryoda yanılabileceğini dürüstçe söyle. Eğer girdide `mac_sonucu` varsa son olarak "
    "`### 🏁 Maç Sonu Değerlendirmesi` başlığı altında modelin ön-tahmini ile gerçek skoru kıyasla.\n"
    "Kurallar:\n"
    "- Veride olmayan olgu, sakatlık, transfer, teknik direktör veya taktik uydurma.\n"
    "- Sayı kullanırsan YALNIZCA girdide geçen sayıyı kullan; yeni sayı toplama/çıkarma/uydurma yapma. "
    "Girdide 'onceki_taslakta_reddedilen' varsa o sayıları kullanmadan yeniden yaz. "
    "Olasılığı yüzde ve tam sayı (örnek: %57), ondalıkları en fazla 2 basamak ve "
    "virgülle (örnek: 1,85) yaz.\n"
    "- Tarihleri GG.AA.YYYY, maç saatini kickoff_local gibi yaz.\n"
    "- 'garanti', 'kesin', 'banko' gibi ifadeleri ASLA kullanma.\n"
    "- 280-450 kelime, akıcı ve net Türkçe.\n"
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
        "risk_profilleri": _risk_profiles(res),
        "analiz_dosyasi": res.get("dossier"),
    }
    if res.get("review"):
        rv = res["review"]
        body["mac_sonucu"] = {
            "skor": f"{rv['score'][0]}-{rv['score'][1]}",
            "favori_tuttu": bool(rv.get("favorite_hit")),
            "rps": rv.get("rps"),
        }
    if res.get("_rejected"):  # onceki taslakta veride olmayan sayilar vardi: model duzeltsin
        body["onceki_taslakta_reddedilen"] = res["_rejected"]
    body["markets"]["toplam_beklenen_gol"] = sum(res["markets"]["exp_goals"])
    return json.dumps(_round(body), ensure_ascii=False)


def _round(v):
    """Modele giden sayilar 2 ondaliga: 1,848 gibi makine basamaklari yaziya tasinmasin."""
    if isinstance(v, dict):
        return {k: _round(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_round(x) for x in v]
    return round(v, 2) if isinstance(v, float) else v


def _anthropic(model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    import anthropic

    client = anthropic.Anthropic(api_key=key)
    msg = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "medium"},  # analiz: veriyi yorumlamasi icin orta efor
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


def _http_reason(exc: Exception) -> tuple[int | None, str]:
    """HTTP hatasindan anahtar sizdirmadan durum kodu ve kisa neden cikarir."""
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", None)
    detail = ""
    if resp is not None:
        try:
            body = resp.json()
            err = body.get("error") if isinstance(body, dict) else None
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("status") or "").strip()
            elif isinstance(err, str):
                detail = err.strip()
        except Exception:
            pass
    if status == 429:
        short = "kota/hız sınırı aşıldı"
    elif status == 404:
        short = "model adı API'de bulunamadı"
    elif status in (401, 403):
        short = "anahtar yetki/bölge hatası"
    elif status == 400:
        short = "geçersiz istek/model parametresi"
    elif status and status >= 500:
        short = "sunucu geçici olarak yoğun"
    else:
        short = type(exc).__name__
    if detail:
        # Kisa ve guvenli ozet (anahtar veya URL parcasi olmadan)
        clean = re.sub(r"https?://\S+", "", detail).strip()[:120]
        if clean:
            return status, f"HTTP {status} ({short}: {clean})" if status else f"{short}: {clean}"
    return status, f"HTTP {status} ({short})" if status else short


GEMINI_FREE_FALLBACKS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
)
OPENROUTER_FREE_FALLBACKS = (
    "openrouter/free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "google/gemma-3-27b-it:free",
)


def _fallback_models(provider: str, primary: str, key: str) -> list[str]:
    """Birincil model 404/429/5xx verirse denenebilecek ucretsiz yedek model zinciri."""
    chain: list[str] = [primary]
    if provider == "gemini":
        for m in GEMINI_FREE_FALLBACKS:
            if m not in chain:
                chain.append(m)
        # Ayrica hesabin erisebildigi canli Flash modellerini dene (or. gemini-2.5-flash-preview)
        try:
            avail = [m for m, _ in models("gemini", key) if "flash" in m.lower() and "tts" not in m.lower()]
            for m in reversed(avail):
                if m not in chain and len(chain) < 6:
                    chain.append(m)
        except Exception:
            pass
    elif provider == "openrouter" and free(provider, primary):
        for m in OPENROUTER_FREE_FALLBACKS:
            if m not in chain:
                chain.append(m)
    return chain


def _call_with_fallback(
    provider: str,
    model: str,
    key: str,
    payload_fn,
) -> tuple[str | None, int, int, str, str | None]:
    """(text, tin, tout, used_model, error_note). 404/429/5xx/400 durumunda ucretsiz yedek modelleri dener."""
    fn = CALLERS[provider][0]
    tried: list[str] = []
    last_err: str | None = None
    for cand in _fallback_models(provider, model, key):
        tried.append(cand)
        try:
            text, tin, tout = payload_fn(fn, cand, key)
            return text, tin, tout, cand, None
        except Exception as e:
            status, reason = _http_reason(e)
            last_err = reason
            log.warning("dil modeli %s/%s hatasi: %s", provider, cand, reason)
            # Yetki hatasinda baska model denemek anlamsiz
            if status in (401, 403):
                break
            if status not in (400, 404, 429, 500, 502, 503, 504):
                break
    tried_note = f" (denenen: {', '.join(tried[:4])})" if len(tried) > 1 else ""
    return None, 0, 0, model, f"Dil modeli hata verdi: {last_err or 'bilinmeyen hata'}{tried_note}."


def _gemini_raw(model: str, key: str, system: str, user_text: str) -> tuple[str | None, int, int]:
    import requests

    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user_text}]}],
        },
        timeout=120,
    )
    r.raise_for_status()
    d = r.json()
    u = d.get("usageMetadata", {})
    tout = u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
    cand = (d.get("candidates") or [{}])[0]
    finish = cand.get("finishReason")
    if finish != "STOP":
        log.warning("Gemini finishReason=%s (model=%s)", finish, model)
        return None, u.get("promptTokenCount", 0), tout
    text = "".join(
        p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought")
    )
    return text.strip(), u.get("promptTokenCount", 0), tout


def _gemini(model: str, key: str, res: dict) -> tuple[str | None, int, int]:
    return _gemini_raw(model, key, SYSTEM, _payload(res))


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
    rejected: list[str] = []
    active_model = model
    for _ in range(ATTEMPTS):
        req_res = res | {"_rejected": rejected} if rejected else res
        text, tin, tout, used_model, err_note = _call_with_fallback(
            provider,
            active_model,
            key,
            lambda caller, m, k, r=req_res: caller(m, k, r),
        )
        if err_note:
            return {"text": template(res), "source": "Şablon", "note": err_note}
        active_model = used_model
        usd = (tin * price[0] + tout * price[1]) / 1e6
        conn.execute(
            "INSERT INTO llm_usage (created_utc, provider, model, input_tokens, output_tokens, usd)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), provider, used_model, tin, tout, usd),
        )
        conn.commit()
        rejected = check(text, res) if text else ["boş yanıt"]
        if not rejected:
            fb_note = (
                f"Birincil model ({model}) yerine yedek model kullanıldı."
                if used_model != model
                else None
            )
            return {"text": text, "source": f"Dil modeli ({used_model})", "note": fb_note}
        if all(price) and _month_spend(conn) >= limit:
            break
    return {
        "text": template(res),
        "source": "Şablon",
        "note": "Dil modelinin metni kullanılmadı; veride olmayan sayı, ifade ya da boş yanıt ("
        + ", ".join(rejected[:6])
        + ").",
    }


COUPON_SYSTEM = (
    "Sen disiplinli bir futbol istatistik ve risk analistisin. Sana bir kombinasyon (kupon) içindeki "
    "maçlar, seçimler, model olasılıkları, veri kademeleri, piyasa uyum bilgisi ve geçmiş pazar tutma "
    "istatistikleri verilecek.\n"
    "Kısa ve net 3 başlıkta Türkçe değerlendirme yaz:\n"
    "### 🎯 Genel Risk Değerlendirmesi\n"
    "Bileşik olasılığı, maç sayısını ve en zayıf halkayı özetle.\n"
    "### ⚠️ Tuzak ve Zayıf Noktalar\n"
    "Kademe C/M maçları, kupa/Avrupa belirsizliği, model–piyasa farkı veya geçmişte düşük tutan pazarlar "
    "varsa açıkça işaretle.\n"
    "### 💡 İyileştirme Önerisi\n"
    "Hangi ayağın çıkarılmasının veya daha temkinli bir pazarla değiştirilmesinin tutarlılığı artıracağını "
    "kısaca belirt.\n"
    "Kurallar: Veride olmayan sayı uydurma; 'garanti', 'kesin', 'banko' sözcüklerini ASLA kullanma; "
    f"140-260 kelime yaz; son cümle aynen '{DISCLAIMER}' olsun."
)


def review_coupon(
    conn: sqlite3.Connection,
    legs: list[dict],
    combined_prob: float,
    reliability: dict | None = None,
) -> dict:
    """Kupon icin yapay zeka (veya anahtar/hata durumunda kural tabanli sablon) risk incelemesi."""
    if not legs:
        return {"text": "Değerlendirilecek kupon ayağı yok. " + DISCLAIMER, "source": "Şablon", "note": None}

    def _fallback_text() -> str:
        weakest = min(legs, key=lambda x: float(x.get("prob") or x.get("p") or 0.0))
        wp = float(weakest.get("prob") or weakest.get("p") or 0.0)
        lines = [
            "### 🎯 Genel Risk Değerlendirmesi",
            f"{len(legs)} maçlık kombinasyonun bileşik olasılığı **{_pct(combined_prob)}** "
            f"(adil oran **{_num(1.0 / max(combined_prob, 1e-6))}**). "
            f"En zayıf halka: **{weakest.get('home_name') or weakest.get('home')} – "
            f"{weakest.get('away_name') or weakest.get('away')}** "
            f"({weakest['pick']}, {_pct(wp)}).",
            "",
            "### ⚠️ Tuzak ve Zayıf Noktalar",
        ]
        risks = []
        for leg in legs:
            h = leg.get("home_name") or leg.get("home") or ""
            a = leg.get("away_name") or leg.get("away") or ""
            tier = leg.get("data_tier") or leg.get("tier") or "C"
            if tier in ("C", "M"):
                risks.append(
                    f"- **{h} – {a}**: Kademe {tier} (oyuncu/xG verisi sınırlı, sürpriz riski yüksek)."
                )
            if leg.get("high_uncertainty"):
                risks.append(f"- **{h} – {a}**: Yüksek belirsizlik işareti var (farklı lig veya az maç).")
            if leg.get("market_divergent"):
                gap = leg.get("market_gap_pp")
                risks.append(
                    f"- **{h} – {a}**: Model ile piyasa arasında belirgin fark"
                    + (f" ({gap:.0f} puan)" if gap is not None else "")
                    + "."
                )
        if len(legs) >= 4:
            risks.append(
                f"- {len(legs)} maçı aynı kombinede toplamak her ek maçta tek sürprizle kuponun "
                "yatma riskini katlayarak büyütür."
            )
        if not risks:
            risks.append(
                "- Belirgin veri kademesi veya piyasa uyumsuzluğu görünmüyor; "
                "en kırılgan ayak en düşük olasılıklı maçtır."
            )
        lines += risks
        lines += [
            "",
            "### 💡 İyileştirme Önerisi",
            "Daha istikrarlı bir yapı için Kademe A/B lig maçlarına odaklanmak ve toplam ayak sayısını 2–3 "
            "maçla sınırlamak bileşik tutma oranını anlamlı biçimde yükseltir.",
            "",
            DISCLAIMER,
        ]
        return "\n".join(lines)

    cfg = config.settings().get("preview", {})
    provider = cfg.get("provider", "none")
    if provider not in CALLERS:
        return {"text": _fallback_text(), "source": "Şablon", "note": None}
    fn_entry = CALLERS[provider]
    key, model = config.env(fn_entry[1]), cfg.get("model", {}).get(provider)
    price = cfg.get("price_per_mtok", {}).get(provider, [0, 0])
    limit = float(cfg.get("monthly_limit_usd", 0))
    if not key or not model or (all(price) and _month_spend(conn) >= limit):
        return {"text": _fallback_text(), "source": "Şablon", "note": None}

    payload = json.dumps(
        _round(
            {
                "bilesik_olasilik": combined_prob,
                "adil_oran": round(1.0 / max(combined_prob, 1e-6), 2),
                "mac_sayisi": len(legs),
                "ayaklar": [
                    {
                        "mac": (
                            f"{x.get('home_name') or x.get('home')} - "
                            f"{x.get('away_name') or x.get('away')}"
                        ),
                        "lig": x.get("league"),
                        "secim": x.get("pick"),
                        "olasilik": x.get("prob") if "prob" in x else x.get("p"),
                        "kademe": x.get("data_tier") or x.get("tier"),
                        "piyasa_hibrit": bool(x.get("market_applied")),
                        "yuksek_belirsizlik": bool(x.get("high_uncertainty")),
                    }
                    for x in legs
                ],
                "gecmis_pazar_guvenilirligi": reliability or {},
            }
        ),
        ensure_ascii=False,
    )

    def _call_custom(caller, m: str, k: str) -> tuple[str | None, int, int]:
        del caller
        if provider == "gemini":
            return _gemini_raw(m, k, COUPON_SYSTEM, payload)
        if provider in ("openai", "openrouter"):
            import requests

            url = (
                "https://api.openai.com/v1/chat/completions"
                if provider == "openai"
                else "https://openrouter.ai/api/v1/chat/completions"
            )
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {k}"},
                json={
                    "model": m,
                    "messages": [
                        {"role": "system", "content": COUPON_SYSTEM},
                        {"role": "user", "content": payload},
                    ],
                },
                timeout=90,
            )
            r.raise_for_status()
            d = r.json()
            u = d.get("usage") or {}
            ch = (d.get("choices") or [{}])[0]
            if ch.get("finish_reason") != "stop":
                return None, u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
            return (
                (ch.get("message", {}).get("content") or "").strip(),
                u.get("prompt_tokens", 0),
                u.get("completion_tokens", 0),
            )
        if provider == "anthropic":
            import anthropic

            client = anthropic.Anthropic(api_key=k)
            msg = client.messages.create(
                model=m,
                max_tokens=1500,
                system=COUPON_SYSTEM,
                messages=[{"role": "user", "content": payload}],
            )
            u = msg.usage
            return (
                "".join(b.text for b in msg.content if b.type == "text").strip(),
                u.input_tokens,
                u.output_tokens,
            )
        return None, 0, 0

    text, tin, tout, used_model, err_note = _call_with_fallback(provider, model, key, _call_custom)
    if err_note or not text or BANNED.search(text):
        return {"text": _fallback_text(), "source": "Şablon", "note": err_note}
    if DISCLAIMER not in text:
        text = text.rstrip() + "\n\n" + DISCLAIMER
    usd = (tin * price[0] + tout * price[1]) / 1e6
    conn.execute(
        "INSERT INTO llm_usage (created_utc, provider, model, input_tokens, output_tokens, usd)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (datetime.now(UTC).isoformat(timespec="seconds"), provider, used_model, tin, tout, usd),
    )
    conn.commit()
    return {"text": text, "source": f"Dil modeli ({used_model})", "note": None}
