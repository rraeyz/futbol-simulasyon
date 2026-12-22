"""Maç merkezinin özetleri, filtreleri ve tahmin geçmişi."""

import html
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui

from matchsim import service


def header(conn, now):
    local = now.astimezone(ui.TZ)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    dates = [d.astimezone(UTC).isoformat() for d in (start, start + timedelta(days=1))]
    total, finished = conn.execute(
        "SELECT count(*),count(home_goals) FROM matches WHERE kickoff_utc>=? AND kickoff_utc<?"
        " AND coalesce(status,'NS') NOT IN ('PST','CANC','ABD','SUSP','AWD','WO')",
        dates,
    ).fetchone()
    horizon = (now + timedelta(hours=48)).isoformat()
    ready, confirmed = conn.execute(
        "SELECT count(*),coalesce(sum((SELECT count(*) FROM prematch_xi x WHERE x.match_id=m.id"
        " AND x.team_id IN (m.home_team_id,m.away_team_id) AND x.observed<m.kickoff_utc)=2),0)"
        " FROM matches m WHERE kickoff_utc>? AND kickoff_utc<? AND home_goals IS NULL "
        "AND coalesce(m.status,'NS') NOT IN ('PST','CANC','ABD','SUSP','AWD','WO','FT','AET','PEN') "
        "AND EXISTS"
        " (SELECT 1 FROM predictions p WHERE p.match_id=m.id AND p.locked=0)",
        (now.isoformat(), horizon),
    ).fetchone()
    months = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()
    days = "Pazartesi Salı Çarşamba Perşembe Cuma Cumartesi Pazar".split()
    date = f"{local.day} {months[local.month - 1]} {local.year} · {days[local.weekday()]}"
    stats = [
        ("Bugünkü maçlar", total),
        ("Tamamlanan", finished),
        ("48 saatte tahmin", ready),
        ("İki kadro hazır", confirmed),
    ]
    cards = "".join(f"<div><b>{n}</b><span>{title}</span></div>" for title, n in stats)
    st.html(f"""<header class="fs-hero">
    <div class="fs-eyebrow">{date}</div>
    <h1>Maç merkezi</h1><div class="fs-kpis">{cards}</div>
    <div aria-hidden="true" class="fs-field"><i></i><i></i><i></i><i></i></div></header>""")


def shortlist(matches, fav_teams, fav_leagues, now):
    labels = ["Tümü", "Bugün", "Yarın", "48 saat", "Favoriler", "Kadrolar açıklandı"]
    selected = st.pills("Hızlı seçim", labels, default="Tümü", key="quick_day", label_visibility="collapsed")
    if selected == "Kadrolar açıklandı":
        return [m for m in matches if m["confirmed"] == 2]
    if selected == "Favoriler":
        if not (fav_teams or fav_leagues):
            st.caption("Favorilerini Ayarlar bölümünden ekleyebilirsin.")
        return [
            m
            for m in matches
            if m["competition"] in fav_leagues or {m["home_team_id"], m["away_team_id"]} & fav_teams
        ]
    if selected == "48 saat":
        return [m for m in matches if datetime.fromisoformat(m["kickoff_utc"]) < now + timedelta(hours=48)]
    if selected in ("Bugün", "Yarın"):
        day = now.astimezone(ui.TZ).date() + timedelta(days=int(selected == "Yarın"))
        return [
            m for m in matches if datetime.fromisoformat(m["kickoff_utc"]).astimezone(ui.TZ).date() == day
        ]
    return matches


def forecast_cards(conn, matches):
    if not matches:
        return {}
    ids = [m["id"] for m in matches]
    return {
        r["match_id"]: dict(r)
        for r in conn.execute(
            "SELECT match_id,p_home,p_draw,p_away,p_over25,p_btts,created_at_utc FROM predictions"
            f" WHERE locked=0 AND match_id IN ({','.join('?' for _ in ids)}) ORDER BY id",
            ids,
        )
    }


def strip(probs, caption):
    labels = ("1", "X", "2")
    values = "".join(f"<span>{k} <b>{ui.pct(v, 0)}</b></span>" for k, v in zip(labels, probs, strict=True))
    return f'<div class="fs-probs">{values}</div><div class="ms-muted">{html.escape(caption)}</div>'


def timeline(conn, res):
    if not res.get("match_id"):
        st.info("Zaman çizelgesi fikstürden açılan maçların otomatik tahminlerini gösterir.")
        return
    rows = conn.execute(
        "SELECT * FROM forecast_history WHERE match_id=? ORDER BY id", (res["match_id"],)
    ).fetchall()
    st.subheader("Tahmin geçmişi")
    st.caption("Otomatik modelin değişen tahminleri kaydedilir. Kişisel senaryolar bu grafiğe girmez.")
    if not rows:
        st.info("Bu maç için henüz zaman damgalı tahmin yok. Kayıtlar bu sürümden itibaren birikir.")
        return
    chart = pd.DataFrame(
        [
            {
                "Zaman": ui.local_time(r["at_utc"]),
                "1": r["p_home"],
                "X": r["p_draw"],
                "2": r["p_away"],
                "Ev": r["source_home"] or "—",
                "Deplasman": r["source_away"] or "—",
                "Piyasa": "Dahil" if r["blended"] else "Hariç",
                "Sürüm": r["model_version"],
            }
            for r in rows
        ]
    )
    if len(rows) > 1:
        delta = 100 * (rows[-1]["p_home"] - rows[0]["p_home"])
        st.caption(
            f"Ev sahibi galibiyeti ilk kayıttan bu yana {delta:+.2f} puan değişti.".replace(".", ",", 1)
        )
        plot = chart[["1", "X", "2"]] * 100
        plot.index = pd.to_datetime([r["at_utc"] for r in rows], utc=True).tz_convert(ui.TZ)
        st.line_chart(plot, color=["#10b981", "#94a3b8", "#4789ff"], y_label="Olasılık (%)")
    st.dataframe(
        chart.iloc[::-1],
        hide_index=True,
        width="stretch",
        column_config={k: st.column_config.NumberColumn(format="percent") for k in ("1", "X", "2")},
    )
    st.download_button(
        "Geçmişi indir",
        chart.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"tahmin-{res['match_id']}.csv",
        mime="text/csv",
    )


def archive(conn, open_sim):
    count = conn.execute("SELECT count(*) FROM simulations").fetchone()[0]
    if not count:
        st.caption("İlk simülasyonundan sonra geçmişini burada görebilirsin.")
        return
    pages = (count + 5) // 6
    page = st.number_input(f"{count} kayıt · Sayfa", min_value=1, max_value=pages, step=1, key="histpage")
    hist = service.history(conn, limit=6, offset=(page - 1) * 6)
    for r in hist:
        with st.container(border=True):
            a, b, c, d = st.columns([4, 5, 1, 1], vertical_alignment="center")
            a.html(ui.team_html(r["home"]) + ui.team_html(r["away"]))
            a.caption(ui.local_time(r["created_at_utc"]))
            b.html(ui.prob_bar(*(r["markets"]["1x2"][key] for key in ("1", "X", "2"))))
            rv = service.match_review(conn, r)
            if rv:
                b.caption(f"Sonuç {rv['score'][0]} – {rv['score'][1]} · RPS {ui.fmt_num(rv['rps'], 3)}")
            if c.button("Aç", key=f"open_{r['id']}"):
                open_sim(r["id"])
                st.rerun()
            with d.popover(":material/delete:", help="Kaydı sil"):
                st.write("Bu simülasyon geçmişten silinsin mi?")
                if st.button("Sil", key=f"del_{r['id']}"):
                    service.delete(conn, r["id"])
                    st.rerun()


def compare(base, current):
    """En fazla beş geçici senaryoyu aynı maçın model çıktısıyla karşılaştır."""
    key = f"variants_{base['id']}_{base.get('fingerprint', '')}"
    cases = st.session_state.setdefault(key, {})
    if not cases and not current.get("scenario"):
        return

    def row(r):
        k = r["markets"]
        return {
            **{label: ui.pct(v) for label, v in k["1x2"].items()},
            "2,5 üst": ui.pct(k["over_under"]["2.5"]["ust"]),
            "KG var": ui.pct(k["btts"]["var"]),
            "Beklenen gol": " – ".join(ui.fmt_num(v) for v in k["exp_goals"]),
        }

    with st.expander("Senaryoları karşılaştır", icon=":material/compare_arrows:"):
        st.caption(
            "Değişimler sırasıyla ev ve deplasmanın hücum / savunma yüzdeleridir. Bu oturumda saklanır."
        )
        if current.get("scenario"):
            changes = current["changes"]
            label = "Ev {:+.0%} / {:+.0%}   ·   Dep {:+.0%} / {:+.0%}".format(*changes)
            if st.button("Karşılaştırmaya ekle", disabled=len(cases) >= 5 or label in cases):
                cases[label] = row(current)
        if cases:
            data = pd.DataFrame.from_dict({"Model": row(base), **cases}, orient="index")
            st.dataframe(data, width="stretch")
            st.download_button(
                "Karşılaştırmayı indir",
                data.to_csv().encode("utf-8-sig"),
                file_name="senaryolar.csv",
                mime="text/csv",
            )
            if st.button("Karşılaştırmayı temizle"):
                cases.clear()
                st.rerun()


def find_matches(matches):
    import unicodedata

    def fold(value):
        return (
            unicodedata.normalize("NFKD", value.casefold().replace("ı", "i"))
            .encode("ascii", "ignore")
            .decode()
        )

    search, order = st.columns([3, 2])
    words = fold(
        search.text_input(
            "Fikstürde ara", placeholder="Takım veya lig adı", icon=":material/search:", key="fixture_text"
        )
    ).split()
    sort = order.selectbox(
        "Sıralama", ["Favoriler önce", "Başlama saati", "En dengeli", "En belirgin favori"]
    )
    if words:

        def matches_words(m):
            names = fold(" ".join(m.get(k) or "" for k in ("home", "away", "league")))
            return all(word in names for word in words)

        matches = [m for m in matches if matches_words(m)]
    if sort == "Başlama saati":
        matches = sorted(matches, key=lambda m: m["kickoff_utc"])
    elif sort in ("En dengeli", "En belirgin favori"):

        def rank(m):
            probs = [m.get(k) for k in ("p_home", "p_draw", "p_away")]
            if None in probs:
                return (1, 0, m["kickoff_utc"])
            return (0, max(probs) if sort == "En dengeli" else -max(probs), m["kickoff_utc"])

        matches = sorted(matches, key=rank)
        st.caption(
            "Otomatik 1-X-2 tahminindeki en yüksek olasılığa göre sıralandı. Tahminsiz maçlar en sonda."
        )
    return matches


def scoreboard(slot, home, away, res, review):
    def side(team, key):
        badge = ui.badge(*res["tiers"][key])
        return f"<div>{ui.logo(team)}<strong>{html.escape(team['name'])}</strong>{badge}</div>"

    if review:
        value = " – ".join(map(str, review["score"]))
        label = "Maç bitti"
    else:
        value = " – ".join(ui.fmt_num(v, 2) for v in res["markets"]["exp_goals"])
        label = "Senaryo · Beklenen gol" if res.get("scenario") else "Beklenen gol"
    k = res["markets"]["1x2"]
    slot.html(f"""<section class="fs-board">
    <div class="fs-eyebrow">{ui.local_time(res["kickoff_utc"])} ·
    {service.MATCH_TYPES[res["match_type"]]}</div>
    <div class="fs-duel">{side(home, "home")}<div><small>{label}</small>
    <b>{value}</b></div>{side(away, "away")}</div>
    {strip([k[x] for x in ("1", "X", "2")], "")}
    <div class="fs-line" aria-hidden="true">
    {"".join(f'<i style="flex:{k[x]}"></i>' for x in ("1", "X", "2"))}
    </div></section>""")


def fixture_html(match, home, away, probs, source, favorite, confirmed):
    """İki takım ve üç olasılık aynı sırada okunur."""
    stamp = datetime.fromisoformat(match["kickoff_utc"]).astimezone(ui.TZ)
    league = html.escape(ui.comp_label(match.get("competition"), match.get("league")))
    star = '<span class="fs-star" aria-label="Favori">★</span>' if favorite else ""
    status = {0: "", 1: "1 resmî kadro", 2: "2 resmî kadro"}.get(confirmed, "")
    tag = f'<span class="fs-xi">{status}</span>' if status else ""
    if probs is None:
        panel = '<span class="ms-muted">Henüz tahmin yok</span>'
    else:
        cells = "".join(
            f'<span class="{"lead" if p == max(probs) else ""}">{label} <b>{ui.pct(p, 0)}</b></span>'
            for label, p in zip(("1", "X", "2"), probs, strict=True)
        )
        track = "".join(f'<i style="flex:{p:.8f}"></i>' for p in probs)
        panel = f'<div class="fs-odds">{cells}</div><div class="fs-track">{track}</div>'
    return f"""<div class="fs-match">
    <div class="fs-clock"><b>{stamp:%H:%M}</b><span>{stamp:%d.%m}</span></div>
    <div class="fs-clubs"><div class="ms-muted">{star}{league} {tag}</div>
    {ui.team_html(home)}{ui.team_html(away)}</div>
    <div class="fs-prices">{panel}<small>{html.escape(source)}</small></div></div>"""


def choose_fixtures(matches):
    by_id = {m["id"]: m for m in matches}

    def label(mid):
        m = by_id[mid]
        return f"{m['home']} – {m['away']} · {ui.local_time(m['kickoff_utc'])}"

    ready = [m["id"] for m in matches if m.get("p_home") is not None]
    selected = st.multiselect(
        "En fazla dört maç seç",
        list(by_id),
        default=(ready or list(by_id))[:2],
        format_func=label,
        max_selections=4,
        key="compare_matches",
    )
    return [by_id[mid] for mid in selected if mid in by_id]


def fixture_comparison(matches, forecasts, teams):
    panels = []
    for match in matches:
        row = forecasts.get(match["id"], {})
        fields = [
            ("Ev sahibi", "p_home"),
            ("Beraberlik", "p_draw"),
            ("Deplasman", "p_away"),
            ("2,5 Üst", "p_over25"),
            ("KG Var", "p_btts"),
        ]
        bars = []
        for title, key in fields:
            p = row.get(key)
            size = f"{100 * p:.2f}%" if p is not None else "0%"
            bars.append(f'<div>{title}<b>{ui.pct(p)}</b><span><i style="width:{size}"></i></span></div>')
        home = teams.get(match["home_team_id"], {"name": match["home"]})
        away = teams.get(match["away_team_id"], {"name": match["away"]})
        stamp = ui.local_time(match["kickoff_utc"])
        panels.append(f"""<section><small>{stamp}</small>{ui.team_html(home)}{ui.team_html(away)}
            <div class="fs-breakdown">{"".join(bars)}</div></section>""")
    st.html(f'<div class="fs-versus">{"".join(panels)}</div>')
    st.caption(
        "Otomatik tahminler karşılaştırılır. Çizgi, kayıt bulunmadığını gösterir. "
        "Aşağıdan simülasyon açmak bu değerleri değiştirmez."
    )


def score_map(res):
    """Skor matrisinin kuyruk olasılıklarını son satır ve sütunda topla."""
    import numpy as np

    with st.expander("Skor haritası · Tüm olasılıklar", icon=":material/grid_view:"):
        matrix = np.asarray(res["matrix"])
        cells = np.zeros((6, 6))
        i, j = np.indices(matrix.shape)
        np.add.at(cells, (np.minimum(i, 5), np.minimum(j, 5)), matrix)
        peak = max(float(cells.max()), 1e-10)
        labels = ["0", "1", "2", "3", "4", "5+"]
        parts = ["<b>Ev ↓</b>"] + [f"<b>{x}</b>" for x in labels]
        for i, row in enumerate(cells):
            parts.append(f"<b>{labels[i]}</b>")
            for j, value in enumerate(row):
                parts.append(
                    f'<span title="{labels[i]} – {labels[j]} · {ui.pct(value, 2)}" '
                    f'style="--power:{value / peak:.4f}">'
                    f"{ui.pct(value, 1) if value >= 0.001 else '&lt;%0,1'}</span>"
                )
        st.caption("Satırlar ev sahibi, sütunlar deplasman golleridir. 5+ en az beş golü kapsar.")
        st.html('<div class="fs-heat">' + "".join(parts) + "</div>")
