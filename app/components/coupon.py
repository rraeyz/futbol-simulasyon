"""Kupon seçenekleri, maç olasılıkları ve kayıtlı kupon kartları."""

import html
from datetime import UTC, datetime

import numpy as np
import streamlit as st
import ui

from matchsim import config, service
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


def replay_panel(conn):
    import pandas as pd

    from matchsim.eval import coupon_test

    with st.expander("Kupon laboratuvarı · Geçmiş maçlar", icon=":material/experiment:"):
        st.caption(
            "Her UTC günü ilk maçtan önce kaydedilmiş kilitli tahminlerle tek kupon kurulur. "
            "Lig düzeltmesi en az 24 saat önceki maçlarla sadece seçim sırasını değiştirir. "
            "Birleşik olasılık bağımsız maç varsayımına dayanır. Kayıt oluşturulmaz."
        )
        a, b = st.columns(2)
        risk = a.selectbox("Olasılık aralığı", list(RISK), key="lab_band")
        size = b.slider("Kupondaki maç", 2, 6, 3, key="lab_size")
        c, d = st.columns(2)
        cap = c.slider("Aynı ligden en fazla", 1, size, min(size, 2), key="lab_comp")
        markets = d.slider("Aynı pazardan en fazla", 1, size, min(size, 2), key="lab_cap")
        inputs = (risk, size, cap, markets)
        if st.button("Geçmiş kuponları hesapla", key="lab_replay"):
            st.session_state["ticket_eval"] = (
                inputs,
                coupon_test.replay(conn, RISK[risk], size, markets, cap),
            )
        previous, report = st.session_state.get("ticket_eval", (None, None))
        if inputs == previous:
            rows, details, skipped = report
            st.caption(
                f"{len(rows) // 2} karşılaştırılabilir gün · {skipped} günde yeterli seçim yok. "
                "Küçük örneklemlerden kalıcı üstünlük çıkarılamaz."
            )
            if rows:
                frame = pd.DataFrame(rows)
                st.dataframe(
                    frame.groupby("Yöntem")
                    .agg({"Tuttu": ["sum", "mean"], "Beklenen": "mean", "Brier": "mean"})
                    .set_axis(["Tutan", "İsabet", "Beklenen", "Brier"], axis=1),
                    width="stretch",
                )
                st.bar_chart(frame.pivot(index="Gün", columns="Yöntem", values="Doğru"), stack=False)
                st.dataframe(pd.DataFrame(details), width="stretch", hide_index=True)
        st.markdown("**Kayıtlı kuponlarda kayıplar**")
        st.caption(
            "Sonuçlanan seçimler kupon başına sayılır. Tek hatalı kupon, yalnızca o seçimle kaybedildi."
        )
        records = coupon_test.failures(conn)
        if records:
            st.dataframe(pd.DataFrame(records), width="stretch", hide_index=True)
        else:
            st.caption("Henüz sonuçlanmış seçim yok.")
