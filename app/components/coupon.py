"""Coklu mac olasilik senaryosu (kombine) ve tekil mac kupon olasilik kutusu."""

import html
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import streamlit as st
import ui

from matchsim import config, explore, preview, service
from matchsim import coupons as coupon_mod

# risk duzeyi -> secim basina olasilik araligi (ana pazarlar MS / 2.5 / KG icin gercekci araliklar)
RISK = {
    "Düşük risk": (0.62, 0.88),
    "Orta risk": (0.50, 0.68),
    "Yüksek risk": (0.35, 0.52),
    "Çok yüksek risk": (0.18, 0.36),
}

COUPON_GROUPS = {
    "Maç sonucu": {
        "MS 1": lambda i, j: i > j,
        "MS X": lambda i, j: i == j,
        "MS 2": lambda i, j: i < j,
    },
    "Çifte şans": {
        "1X": lambda i, j: i >= j,
        "X2": lambda i, j: i <= j,
        "12": lambda i, j: i != j,
    },
    "Alt / Üst": {
        f"{line} {side}": (lambda i, j, t=t: i + j > t) if side == "Üst" else (lambda i, j, t=t: i + j < t)
        for t, line in ((0.5, "0.5"), (1.5, "1.5"), (2.5, "2.5"), (3.5, "3.5"), (4.5, "4.5"))
        for side in ("Alt", "Üst")
    },
    "Karşılıklı gol": {
        "KG Var": lambda i, j: (i > 0) & (j > 0),
        "KG Yok": lambda i, j: (i == 0) | (j == 0),
    },
}


def _candidates(_conn, days, band, ids, exclude_uncertain, allowed_categories=None):
    stamp = (
        str(config.DB_PATH),
        _conn.total_changes,
        _conn.execute("PRAGMA data_version").fetchone()[0],
        _conn.execute("SELECT max(id) FROM forecast_history").fetchone()[0],
    )
    candidates = _cached_candidates(_conn, days, band, ids, exclude_uncertain, allowed_categories, stamp)
    now = datetime.now(UTC)
    return [c for c in candidates if datetime.fromisoformat(c["kickoff_utc"]) > now]


@st.cache_data(ttl=180, max_entries=32, show_spinner="Yaklaşan maçlar hesaplanıyor…")
def _cached_candidates(_conn, days, band, ids, exclude_uncertain, allowed_categories, stamp):
    return service.coupon_candidates(
        _conn,
        days,
        band[0],
        band[1],
        match_ids=set(ids),
        exclude_uncertain=exclude_uncertain,
        allowed_categories=allowed_categories,
    )


def coupon_options(res: dict) -> dict[str, dict]:
    """Grup -> {secenek: skor matrisinde maske}; tam skor icin en olasi skorlar."""
    m = np.array(res["matrix"])
    i, j = np.indices(m.shape)
    groups = {g: {k: f(i, j) for k, f in opts.items()} for g, opts in COUPON_GROUPS.items()}
    groups["Tam skor"] = {f"Skor {a}-{b}": (i == a) & (j == b) for a, b, _ in res["markets"]["top_scores"]}
    return groups


def coupon_suggestion(conn, fx) -> None:
    """Coklu mac olasilik senaryosu: veri kalitesi kapisi, pazar cesitliligi ve bilesik risk uyarisi."""
    with st.expander("🎫 Çoklu maç olasılık senaryosu (kombine)"):
        st.caption(
            "Yukarıdaki filtreye uyan yaklaşan maçlardan seçtiğin olasılık bandında örnek çoklu senaryo "
            "kurar. Her maçtan en fazla bir seçenek alınır; aynı pazarın (ör. Çifte Şans 12) art arda "
            "yığılması çeşitlilik sınırıyla engellenir. Piyasa destekli hibrit mod açıkken maç öncesi "
            "oranlar olasılıklara dahildir; yine de dış bahisçi kâr payı hesaba katılmaz."
        )
        c1, c2, c3 = st.columns(3)
        days = c1.slider("Kaç gün içindeki maçlar", 1, 7, 3, key="cs_days")
        picks = c2.slider("Maç sayısı", 1, 6, 3, key="cs_picks")
        max_same = c3.slider(
            "Aynı pazardan en fazla",
            1,
            3,
            1,
            key="cs_max_same",
            help="Örneğin 1 seçildiğinde aynı pazar türü bir kuponda en fazla 1 maçta yer alır.",
        )
        cats = st.pills(
            "Dahil edilecek pazarlar (Çifte şans ve 1.5 Üst / 3.5 Alt varsayılan olarak kapalıdır)",
            list(service.COUPON_MARKET_CATEGORIES),
            selection_mode="multi",
            default=list(service.DEFAULT_COUPON_CATEGORIES),
            key="cs_cats",
        )
        exclude_unc = st.toggle(
            "Yüksek belirsizlikli maçları hariç tut (Kademe M, farklı lig/kupa veya az maçlı takımlar)",
            True,
            key="cs_excl_unc",
        )
        risk = (
            st.segmented_control(
                "Risk düzeyi (düşük risk = yüksek olasılık)",
                list(RISK),
                default="Orta risk",
                key="cs_risk",
            )
            or "Orta risk"
        )
        band = st.slider(
            "Seçim başına olasılık aralığı",
            0.10,
            0.95,
            RISK[risk],
            0.01,
            format="%.2f",
            key=f"band_{risk}",
        )
        st.caption(
            f"Seçim başına adil oran {ui.odds(band[1])} – {ui.odds(band[0])}. "
            "Parametre belirsizliği ve geçmiş pazar güvenilirliği sıralamaya dahildir."
        )
        mode = (
            st.segmented_control("Seçim", ["En güvenilir", "Rastgele"], default="En güvenilir")
            or "En güvenilir"
        )
        label = "Yeni senaryo oluştur" if st.session_state.get("coupon_suggestion") else "Senaryo oluştur"
        b1, b2 = st.columns([2, 1])
        if b1.button(label, type="primary", key="cs_run", width="stretch"):
            seed = None
            if mode == "Rastgele":
                seed = st.session_state["coupon_seed"] = st.session_state.get("coupon_seed", 0) + 1
            until = (datetime.now(UTC) + timedelta(days=days)).isoformat(timespec="seconds")
            ids = tuple(
                sorted(m["id"] for m in explore.fixtures(conn, replace(fx, until=until), "upcoming", 500))
            )
            cands = _candidates(
                conn,
                days,
                band,
                ids,
                exclude_unc,
                tuple(cats) if cats else service.DEFAULT_COUPON_CATEGORIES,
            )
            st.session_state["coupon_suggestion"] = service.pick_coupon(
                cands, picks, seed, max_same_market=max_same
            )
            st.session_state.pop("cs_ai_review", None)
        if b2.button("🎫 Kuponlar sayfasına git", key="cs_goto_coupons", width="stretch"):
            st.switch_page("views/kuponlar.py")
        res = st.session_state.get("coupon_suggestion")
        if not res:
            return
        if not res["picks"]:
            st.warning(
                "Bu ayarlarla uygun seçenek bulunamadı; olasılık aralığını genişletmeyi, gün sayısını "
                "artırmayı veya yüksek belirsizlik filtresini gevşetmeyi deneyin."
            )
            return
        if len(res["picks"]) < picks:
            st.caption("Pazar sınırları veya filtreler nedeniyle daha az maç seçildi.")
        st.caption("Birleşik olasılık, farklı maçların bağımsız olduğu varsayımıyla hesaplanır.")
        for c in res["picks"]:
            tier = c.get("tier", "C")
            unc_tag = " · ⚠️ yüksek belirsizlik" if c.get("high_uncertainty") else ""
            hyb_tag = " · piyasa hibrit" if c.get("market_applied") else ""
            div_tag = (
                f" · ⚠️ model–piyasa farkı ({c['market_gap_pp']:.0f} puan)"
                if c.get("market_divergent") and c.get("market_gap_pp") is not None
                else ""
            )
            st.html(
                f'<div class="ms-card" style="display:flex;justify-content:space-between;gap:1rem">'
                f"<div><b>{html.escape(c['home'])} – {html.escape(c['away'])}</b><br>"
                f'<span class="ms-muted">{html.escape(c["league"] or "")} · {ui.local_time(c["kickoff_utc"])}'
                f" · Kademe {html.escape(tier)}{hyb_tag}{unc_tag}{div_tag}"
                f'</span></div><div style="text-align:right"><b>{html.escape(c["pick"])}</b><br>'
                f"{ui.pct(c['p'])} · adil oran {ui.odds(c['p'])}</div></div>"
            )
        st.markdown(
            f"**Hepsinin birlikte gerçekleşme olasılığı: {ui.pct(res['p'])}** · "
            f"adil bileşik oran {ui.odds(res['p'])}"
        )
        ac1, ac2 = st.columns(2)
        if ac1.button("💾 Kuponu kaydet (Kuponlar'da takip et)", key="cs_save_btn", width="stretch"):
            ai_txt = (st.session_state.get("cs_ai_review") or {}).get("text")
            cid = coupon_mod.save_coupon(
                conn,
                res["picks"],
                risk_level=risk,
                source="auto",
                ai_review=ai_txt,
            )
            st.success(f"Kupon #{cid} kaydedildi; maçlar bittikçe Kuponlar sayfasında otomatik sonuçlanır.")
        if ac2.button("🤖 Yapay zeka kupon incelemesi", key="cs_ai_btn", width="stretch"):
            with st.spinner("Kupon inceleniyor…"):
                rel = coupon_mod.market_reliability(conn)
                st.session_state["cs_ai_review"] = preview.review_coupon(
                    conn, res["picks"], res["p"], reliability=rel.get("markets")
                )
        ai_rev = st.session_state.get("cs_ai_review")
        if ai_rev:
            with st.container(border=True):
                st.markdown(ai_rev["text"])
                st.caption(
                    f"Kaynak: {ai_rev['source']}" + (f" · {ai_rev['note']}" if ai_rev.get("note") else "")
                )
        if len(res["picks"]) >= 4:
            st.warning(
                f"{len(res['picks'])} maçlık kombinede her maç yüksek olasılıklı görünse bile bileşik "
                "olasılık hızla düşer ve dış piyasa marjı her maçta katlanarak büyür. " + ui.DISCLAIMER
            )
        st.caption(
            f"{res['candidates']} uygun maç tarandı. Örneğin %80 olasılıklı 5 bağımsız seçimin "
            f"hepsinin birlikte tutma şansı yaklaşık %33'tür ($0,80^5$). " + ui.DISCLAIMER
        )


def coupon_box(res: dict) -> None:
    """Ayni mactaki secenekler skor matrisinden ortak hesaplanir; farkli maclar carpilir (mac bazli tekil)."""
    m = np.array(res["matrix"])
    groups = coupon_options(res)
    masks = {k: v for g in groups.values() for k, v in g.items()}
    coupon = st.session_state.setdefault("coupon", {})
    mkey = service.coupon_match_key(res)
    if res["id"] in coupon and mkey not in coupon:
        coupon[mkey] = coupon.pop(res["id"])
    saved = coupon.get(mkey, {}).get("picks", [])
    label = f"{res['home']['name']} – {res['away']['name']}"
    with st.expander("🎫 Kupon olasılığı hesapla", expanded=bool(coupon)):
        st.caption(
            f"Bu maçtan ({label}) seçenek ekleyin; her seçeneğin yanında modelin olasılığı yazar. "
            "MS 1 ev sahibi, MS 2 deplasman takımıdır. Aynı maça yeni seçim eklendiğinde önceki seçim "
            "güncellenir (kendisiyle çarpılmaz)."
        )
        picks = []
        for g, opts in groups.items():
            picks += st.pills(
                g,
                list(opts),
                format_func=lambda k: f"{k} · {ui.pct(float(m[masks[k]].sum()), 0)}",
                selection_mode="multi",
                default=[k for k in saved if k in opts],
                key=f"cp_{mkey}_{g}",
            )
        if picks:
            mask = np.logical_and.reduce([masks[k] for k in picks])
            coupon[mkey] = {
                "match_key": mkey,
                "match_id": res.get("match_id"),
                "sim_id": res.get("id"),
                "picks": picks,
                "p": float(m[mask].sum()),
                "label": label,
            }
        else:
            coupon.pop(mkey, None)
        if not coupon:
            return
        st.divider()
        st.markdown("**Seçili Senaryo**")
        total = 1.0
        for sid, v in list(coupon.items()):
            c1, c2, c3 = st.columns([6, 2, 1], vertical_alignment="center")
            v_lbl = v.get("label") or v.get("match") or "Maç"
            v_picks = ", ".join(v.get("picks") or ([v["pick"]] if v.get("pick") else []))
            c1.markdown(f"**{html.escape(v_lbl)}**  \n{v_picks}")
            c2.markdown(f"{ui.pct(v['p'])} · adil oran {ui.odds(v['p'])}")
            if c3.button("✕", key=f"cp_del_{sid}", help="Bu maçı listeden çıkar"):
                coupon.pop(sid)
                for g in COUPON_GROUPS.keys() | {"Tam skor"}:
                    st.session_state.pop(f"cp_{sid}_{g}", None)
                st.rerun()
            total *= v["p"]
        if any(v["p"] < 1e-9 for v in coupon.values()):
            st.warning("Bir maçtaki seçenekler birlikte gerçekleşemez (ör. MS 1 ve MS 2); olasılık sıfır.")
        c1, c2, c3 = st.columns(3)
        c1.html(ui.stat_card("Maç sayısı", ui.fmt_int(len(coupon)), "tekil maç"))
        c2.html(ui.stat_card("Hepsinin tutma olasılığı", ui.pct(total), "bağımsız bileşik"))
        c3.html(ui.stat_card("Adil bileşik oran", ui.odds(total), "marjsız karşılık"))
        if len(coupon) >= 4:
            st.warning(
                "4+ maçlı kombinelerde tek tek maçlar yüksek olasılıklı olsa da birlikte tutma şansı "
                "hızla düşer. " + ui.DISCLAIMER
            )
        st.caption(
            "Aynı maçtaki seçenekler skor dağılımından birlikte hesaplanır (bağımsız sayılıp çarpılmaz); "
            "farklı maçlar bağımsız kabul edilip çarpılır. " + ui.DISCLAIMER
        )
        if st.button("Listeyi temizle"):
            for sid in list(coupon):
                for g in COUPON_GROUPS.keys() | {"Tam skor"}:
                    st.session_state.pop(f"cp_{sid}_{g}", None)
            coupon.clear()
            st.rerun()


def draft(gen):
    """Seçimleri üretilen kupondan ayrı tut, kayıttan sonra değişikliğe kapat."""
    original = gen["picks"]
    excluded = set(st.session_state.get("kp_excluded", ()))
    saved = bool(st.session_state.get("kp_saved_id"))
    legs = [c for c in original if c["match_id"] not in excluded]
    prob = coupon_mod.hit_distribution(legs)
    if not saved and len(original) > 1:
        with st.expander(
            "Seçimleri düzenle" + (f" · {len(excluded)} maç çıkarıldı" if excluded else ""),
            expanded=bool(excluded),
        ):
            for leg in original:
                mid = leg["match_id"]
                off = mid in excluded
                left, right = st.columns([4, 1], vertical_alignment="center")
                proposed = legs + [leg] if off else [c for c in legs if c["match_id"] != mid]
                effect = ui.pct(coupon_mod.hit_distribution(proposed)[-1]) if proposed else "—"
                name = html.escape(f"{leg['home']} – {leg['away']}")
                left.html(
                    f'<b>{name}</b><div class="ms-muted">{"Eklenirse" if off else "Çıkarılırsa"}'
                    f" tümünün tutma olasılığı {effect}</div>"
                )
                if right.button(
                    "Geri ekle" if off else "Çıkar",
                    key=f"edit_leg_{mid}",
                    disabled=not proposed,
                    width="stretch",
                ):
                    st.session_state["kp_excluded"] = excluded ^ {mid}
                    st.session_state.pop("kp_ai_review", None)
                    st.rerun()
    bars = "".join(
        f'<div><small>{ui.pct(p, 1)}</small><span><i style="height:{100 * p / max(prob):.3f}%"></i></span>'
        f"<b>{k}/{len(legs)}</b></div>"
        for k, p in enumerate(prob)
    )
    st.html(f"""<div class="fs-ticket"><div><small>TÜM SEÇİMLER</small>
    <strong>{ui.pct(prob[-1])}</strong>
    <span>{len(legs)} maç · {len({c["competition"] for c in legs})} lig</span>
    <span>En az bir hata {ui.pct(1 - prob[-1])}</span></div>
    <div><small>DOĞRU SEÇİM SAYISI</small><div class="fs-bars">{bars}</div></div></div>""")
    st.caption("Her sütun tam o sayıda seçimin gerçekleşme olasılığıdır. Maçlar bağımsız varsayılır.")
    return {**gen, "picks": legs, "p": prob[-1]}


def saved_ticket(cp):
    """Kayıt anındaki tahmin ile sonuçların ilerleyişini ayrı göster."""
    labels = {"pending": "Bekliyor", "won": "Tuttu", "lost": "Tutmadı", "void": "İptal"}
    details = {
        "PST": "Ertelendi",
        "ABD": "Yarıda kaldı",
        "SUSP": "Durduruldu",
        "AET": "90 dk skoru bekleniyor",
        "PEN": "90 dk skoru bekleniyor",
        "CANC": "İptal edildi",
    }
    legs = cp["legs"]
    statuses = [leg["outcome"] for leg in legs]
    meter = "".join(f'<i class="leg-{outcome}"></i>' for outcome in statuses if outcome in labels)
    summary = " · ".join(
        f"{statuses.count(k)} {label}"
        for k, label in (("won", "doğru"), ("lost", "yanlış"), ("pending", "bekliyor"), ("void", "iptal"))
        if k in statuses
    )
    rows = []
    for leg in legs:
        state = leg["outcome"] if leg["outcome"] in labels else "pending"
        score = leg["actual_score"] or details.get(leg["fixture_status"]) or "—"
        stamp = ui.local_time(leg["kickoff_utc"]) if leg["kickoff_utc"] else ""
        teams = html.escape(f"{leg['home_name']} – {leg['away_name']}")
        league = html.escape(leg["league"] or "—")
        tier = html.escape(leg["data_tier"] or "—")
        pick = html.escape(leg["pick"])
        rows.append(f"""<div class="fs-legline">
            <div><b>{teams}</b><small>{league} · {stamp}</small></div>
            <div>{pick}<small>{ui.pct(leg["prob"])} · Kademe {tier}</small></div>
            <div><b>{html.escape(score)}</b><small class="leg-{state}">{labels[state]}</small></div>
            </div>""")
    title = html.escape(cp["name"] or "Kupon")
    source = "Manuel" if cp["source"] == "manual" else "Otomatik"
    risk = html.escape(cp["risk_level"] or "")
    created = ui.local_time(cp["created_at_utc"])
    price = ui.odds(cp["combined_prob"])
    st.html(f"""<div class="fs-slip">
    <div class="fs-slip-head"><div><small>#{cp["id"]} · {source} · {created}</small>
    <strong>{title}</strong></div><b>{labels.get(cp["status"], "—")}</b></div>
    <div class="fs-slip-meter" aria-hidden="true">{meter}</div><small>{summary}</small>
    {"".join(rows)}
    <small>Kayıt anında {ui.pct(cp["combined_prob"])} · Adil oran {price} {risk}</small>
    </div>""")


def overlap(legs, counts):
    shared = [leg for leg in legs if counts.get(leg.get("match_id"))]
    if shared:
        with st.expander(f"{len(shared)} maç açık kuponlarda da var", icon=":material/layers:"):
            st.caption("Seçimler farklı olsa bile aynı maç birden fazla kuponun sonucunu etkileyebilir.")
            for leg in shared:
                st.text(f"{leg['home']} – {leg['away']} · {counts[leg['match_id']]} açık kupon")


def compare_drafts(gen, other):
    excluded = st.session_state.get("kp_excluded", set())
    current = [c for c in gen["picks"] if c["match_id"] not in excluded]
    alternative = [leg for leg in other["picks"] if leg["match_id"] not in other.get("omitted", set())]
    with st.container(border=True):
        for side, title, legs in zip(
            st.columns(2), ["Taslak", "Alternatif"], [current, alternative], strict=True
        ):
            side.markdown(f"**{title} · {len(legs)} maç · {ui.pct(coupon_mod.hit_distribution(legs)[-1])}**")
            for leg in legs:
                side.text(f"{leg['home']} – {leg['away']} · {leg['pick']}")
        st.caption("Maçlar bağımsız varsayılır. Karşılaştırırken seçim sayılarını da dikkate al.")
        if st.button("Alternatifi kullan", key="kp_swap"):
            st.session_state["kp_generated"] = other
            st.session_state["kp_other"] = {**gen, "omitted": set(excluded)}
            st.session_state["kp_excluded"] = set(other.get("omitted", set()))
            st.session_state.pop("kp_ai_review", None)
            st.session_state.pop("kp_pool", None)
            st.rerun()
