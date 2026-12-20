import html
import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st
import ui
from components import centre, lineup_ui, match_panels, onboarding
from components import coupon as coupon_ui

from matchsim import config, explore, service
from matchsim.features.typical_xi import fetch_recent_lineup, lineup_for
from matchsim.ingest import router
from matchsim.ingest.providers.api_football import ApiFootball

# Geriye donuk uyumluluk (testler ve dis cagrilar)
COUPON_GROUPS = coupon_ui.COUPON_GROUPS
coupon_options = coupon_ui.coupon_options
coupon_box = coupon_ui.coupon_box

conn = ui.conn()
ui.css()


def open_sim(sim_id: int):
    st.session_state["sim"] = sim_id
    st.query_params["sim"] = str(sim_id)


def close_sim():
    st.session_state.pop("sim", None)
    st.query_params.pop("sim", None)


@st.cache_data(ttl=600)
def team_options(database: str) -> list[tuple[int, str]]:
    rows = conn.execute(
        "SELECT t.id, t.name, t.country, t.national FROM teams t WHERE t.id IN ("
        " SELECT home_team_id FROM matches UNION SELECT away_team_id FROM matches"
        ") ORDER BY t.national, t.name COLLATE NOCASE"
    ).fetchall()

    def label(r):
        if r["national"]:
            return f"{r['name']} · milli takım"
        return r["name"] + (f" · {ui.country_tr(r['country'])}" if r["country"] else "")

    return [(r["id"], label(r)) for r in rows]


def coupon_suggestion(fx):
    coupon_ui.coupon_suggestion(conn, fx)


def review_tag(rv: dict) -> str:
    hg, ag = rv["score"]
    mark = "✅" if rv["favorite_hit"] else "❌"
    return f"Sonuç {hg}-{ag} · {mark} favori · RPS {rv['rps']:.3f}".replace(".", ",")


def started_box(sel: dict):
    """Baslamis ve bitmis maclar: listeden kaybolmaz; maca kilitli tahmin ve sonucla karsilastirma.
    Ustteki filtrenin lig ve takim secimi burada da uygulanir."""
    app_cfg = config.settings().get("app") or {}
    if not app_cfg.get("show_started_matches", True):
        return
    hours = int(app_cfg.get("started_hours", 48))
    only_default = bool(app_cfg.get("started_only_predicted", True))
    games = [
        g
        for g in service.recent(conn, hours=hours)
        if (not sel["leagues"] or g["competition"] in sel["leagues"])
        and (not sel["teams"] or {g["home_team_id"], g["away_team_id"]} & set(sel["teams"]))
    ]
    if not games:
        return
    st.subheader("Başlayan ve biten maçlar")
    st.caption(
        f"Son {hours} saat (üstteki lig ve takım filtresiyle; Ayarlar → Görünüm'den değiştirilebilir). "
        "Maç bitince tahmin gerçek sonuçla karşılaştırılır; bu karşılaştırmalar birikince "
        "model kendini kalibre eder (Performans sayfası)."
    )
    only_pred = st.toggle("Yalnızca tahmini olanlar", value=only_default, key="started_pred")
    if only_pred:
        games = [g for g in games if g["pred"]]
    num = st.session_state.get("started_n", 6)
    visible_started = games[:num]
    if len(games) > num and st.button("Daha fazla sonuç göster", key="more_started"):
        st.session_state["started_n"] = num + 6
        st.rerun()
    tmap_started = service.teams_info_bulk(
        conn, [t for g in visible_started for t in (g["home_team_id"], g["away_team_id"])]
    )
    ui.prefetch_teams(tmap_started.values(), max_wait=1.0)
    cols = st.columns(3)
    for i, g in enumerate(visible_started):
        h = tmap_started.get(g["home_team_id"], {"id": g["home_team_id"], "name": ""})
        a = tmap_started.get(g["away_team_id"], {"id": g["away_team_id"], "name": ""})
        score = f"{g['home_goals']} – {g['away_goals']}" if g["home_goals"] is not None else "–"
        body = (
            f'<div class="ms-muted">{html.escape(ui.comp_label(g.get("competition"), g.get("league")))} · '
            f"{ui.local_time(g['kickoff_utc'])} · <b>{g['state']}</b></div>"
            f'{ui.team_html(h)}{ui.team_html(a)}<div style="font-size:1.4rem;text-align:center">{score}</div>'
        )
        if g["pred"]:
            k = g["pred"]["1x2"]
            body += ui.prob_bar(k["1"], k["X"], k["2"]) + f'<div class="ms-muted">{g["pred"]["source"]}</div>'
        if g["review"]:
            body += f'<div class="ms-muted">{review_tag(g["review"])}</div>'
        with cols[i % 3], st.container(border=True):
            st.html(body)
            if g["review"]:
                with st.popover("Karşılaştırma", width="stretch"):
                    for line in g["review"]["lines"]:
                        st.markdown(f"- {line}")
            if g["sim_id"] and st.button("Simülasyonu aç", key=f"st_{g['id']}", width="stretch"):
                open_sim(g["sim_id"])
                st.rerun()


# ---------------------------------------------------------------------------------------------
def home_screen():
    now = datetime.now(UTC)
    centre.header(conn, now)
    with st.expander("Serbest eşleşme · İki takım seç", icon=":material/swap_horiz:"):
        opts = team_options(str(config.DB_PATH))
        labels = dict(opts)
        c1, c2, c3 = st.columns([5, 5, 3], vertical_alignment="bottom")
        home = c1.selectbox(
            "Ev sahibi",
            [o[0] for o in opts],
            index=None,
            format_func=labels.get,
            placeholder="Takım adı yaz…",
        )
        away = c2.selectbox(
            "Deplasman",
            [o[0] for o in opts],
            index=None,
            format_func=labels.get,
            placeholder="Takım adı yaz…",
        )
        mtype = c3.selectbox("Maç tipi", list(service.MATCH_TYPES), format_func=service.MATCH_TYPES.get)
        if st.button(
            "Simüle et", type="primary", disabled=not (home and away) or home == away, width="stretch"
        ):
            with st.spinner("Hesaplanıyor…"):
                res = service.run(conn, home, away, mtype)
            open_sim(res["id"])
            st.rerun()

    st.subheader("Yaklaşan maçlar")
    opts = explore.fixture_options(conn, now.isoformat(), (now + timedelta(days=15)).isoformat())
    with st.expander("Lig, ülke, takım ve tarih filtreleri", icon=":material/tune:"):
        sel = ui.match_filter("up", opts)
        days = st.slider("Kaç gün içindeki maçlar", 1, 14, 7, key="up_days")
    fx = explore.Filter(
        countries=sel["countries"],
        kind=sel["kind"],
        leagues=sel["leagues"],
        teams=sel["teams"],
        since=now.isoformat(timespec="seconds"),
        until=(now + timedelta(days=days)).isoformat(timespec="seconds"),
    )
    shown = st.session_state.get("up_n", 9)
    up = explore.fixtures(conn, fx, "upcoming", limit=500)
    fav_cfg = config.settings().get("favorites") or {}
    fav_teams = set(fav_cfg.get("teams") or [])
    fav_leagues = set(fav_cfg.get("leagues") or [])
    if fav_teams or fav_leagues:
        up = sorted(
            up,
            key=lambda m: (
                not (
                    m["competition"] in fav_leagues
                    or m["home_team_id"] in fav_teams
                    or m["away_team_id"] in fav_teams
                ),
                m["kickoff_utc"],
            ),
        )
    up = centre.shortlist(up, fav_teams, fav_leagues, now)
    if not opts["teams"]:
        total_matches = conn.execute("SELECT count(*) FROM matches").fetchone()[0]
        if total_matches == 0:
            onboarding.render_onboarding()
        else:
            st.info(
                "Kayıtlı yaklaşan maç yok. Program açıkken fikstür her gün kendiliğinden güncellenir "
                "(ilk açılışta birkaç dakika sürebilir)."
            )
    elif not up:
        st.info("Bu filtreyle yaklaşan maç yok; filtreyi genişlet ya da gün sayısını artır.")
    else:
        st.caption(f"{len(up)} maç · Saatler {ui.TZ} saat diliminde")
    visible_up = up[:shown]
    tmap_up = service.teams_info_bulk(
        conn, [t for m in visible_up for t in (m["home_team_id"], m["away_team_id"])]
    )
    ui.prefetch_teams(tmap_up.values(), max_wait=1.5)
    sim_by_match: dict[int, tuple[int, dict]] = {}
    if visible_up:
        mids = [int(m["id"]) for m in visible_up]
        ph = ",".join("?" * len(mids))
        for sr in conn.execute(
            f"SELECT id, match_id, result_json FROM simulations WHERE match_id IN ({ph}) ORDER BY id DESC",
            mids,
        ):
            if sr["match_id"] not in sim_by_match:
                try:
                    sim_by_match[sr["match_id"]] = (sr["id"], json.loads(sr["result_json"]))
                except ValueError:
                    pass
    cols = st.columns(3)
    forecasts = centre.forecast_cards(conn, visible_up)
    for i, m in enumerate(visible_up):
        h = tmap_up.get(m["home_team_id"], {"id": m["home_team_id"], "name": m.get("home", "")})
        a = tmap_up.get(m["away_team_id"], {"id": m["away_team_id"], "name": m.get("away", "")})
        is_fav = (
            m["competition"] in fav_leagues
            or m["home_team_id"] in fav_teams
            or m["away_team_id"] in fav_teams
        )
        star = "⭐ " if is_fav else ""
        sim_hit = sim_by_match.get(m["id"])
        pill = ""
        if sim_hit:
            sk = sim_hit[1]["markets"]["1x2"]
            pill = centre.strip([sk[k] for k in ("1", "X", "2")], "Kayıtlı simülasyon")
        elif m["id"] in forecasts:
            row = forecasts[m["id"]]
            pill = centre.strip(
                [row[k] for k in ("p_home", "p_draw", "p_away")],
                "Otomatik · " + ui.local_time(row["created_at_utc"]),
            )
        with cols[i % 3], st.container(border=True):
            st.html(
                f'<div class="ms-muted">{star}'
                f"{html.escape(ui.comp_label(m.get('competition'), m.get('league')))} · "
                f"{ui.local_time(m['kickoff_utc'])}</div>"
                f"{ui.team_html(h)}{ui.team_html(a)}{pill}"
            )
            if sim_hit:
                b1, b2 = st.columns(2)
                if b1.button("Aç", key=f"up_open_{m['id']}", type="primary", width="stretch"):
                    open_sim(sim_hit[0])
                    st.rerun()
                if b2.button("Yenile", key=f"up_{m['id']}", width="stretch"):
                    try:
                        with st.spinner("Hesaplanıyor…"):
                            res = service.run_fixture(conn, m)
                        open_sim(res["id"])
                        st.rerun()
                    except sqlite3.OperationalError:
                        st.warning(
                            "Veritabanı şu an arka plan güncellemesi tarafından kullanılıyor; "
                            "birkaç saniye sonra tekrar deneyin."
                        )
            elif st.button("Simüle et", key=f"up_{m['id']}", width="stretch"):
                try:
                    with st.spinner("Hesaplanıyor…"):
                        res = service.run_fixture(conn, m)
                    open_sim(res["id"])
                    st.rerun()
                except sqlite3.OperationalError:
                    st.warning(
                        "Veritabanı şu an arka plan güncellemesi tarafından kullanılıyor; "
                        "birkaç saniye sonra tekrar deneyin."
                    )
    if len(up) > shown and st.button(f"Daha fazla göster ({len(up) - shown} maç daha)"):
        st.session_state["up_n"] = shown + 9
        st.rerun()

    st.subheader("Analiz araçları")
    with st.expander("Toplu simülasyon · Gelişmiş filtreler"):
        st.caption(
            "Seçili filtreye (ülke, kulüp/milli, lig, takım) uyan maçlar tek düğmeyle parça parça "
            "simüle edilir. Başlamış/bitmiş maçlar yalnızca kendi başlama saatinden önceki veriyle "
            "(sızıntısız) hesaplanır ve 'geriye dönük' etiketi alır; aynı maç ve veri için önceki "
            "simülasyon güncellenir."
        )
        b_col1, b_col2 = st.columns([3, 2])
        batch_when = (
            b_col1.segmented_control(
                "Kapsam",
                ["upcoming", "played", "all"],
                default="all",
                format_func={"upcoming": "Yaklaşan", "played": "Başlamış / bitmiş", "all": "Hepsi"}.get,
                key="batch_when",
            )
            or "all"
        )
        batch_days = b_col2.slider("Geçmiş/gelecek gün penceresi", 1, 30, days, key="batch_days")
        batch_fx = explore.Filter(
            countries=sel["countries"],
            kind=sel["kind"],
            leagues=sel["leagues"],
            teams=sel["teams"],
            since=(now - timedelta(days=batch_days)).isoformat(timespec="seconds")
            if batch_when != "upcoming"
            else now.isoformat(timespec="seconds"),
            until=(now + timedelta(days=batch_days)).isoformat(timespec="seconds"),
        )
        batch_rows = explore.fixtures(conn, batch_fx, batch_when, limit=200)
        st.caption(
            f"Lig ve takım filtrelerine göre {len(batch_rows)} maç · En fazla 200 · Hızlı seçim hariç."
        )
        if st.button(
            f"Filtredeki {len(batch_rows)} maçı simüle et",
            disabled=not batch_rows,
            key="run_batch_btn",
        ):
            bar = st.progress(0.0, text="Toplu simülasyon başlatılıyor…")
            rep = service.run_batch(
                conn,
                batch_rows,
                progress=lambda frac: bar.progress(frac, text=f"Simüle ediliyor… {ui.pct(frac, 0)}"),
            )
            bar.empty()
            st.success(
                f"{rep['total']} maç işlendi: {rep['created']} yeni, {rep['updated']} güncellendi "
                f"({rep['retrospective']} geriye dönük)."
            )
    coupon_suggestion(fx)
    started_box(sel)
    st.subheader("Son simülasyonlar")
    centre.archive(conn, open_sim)


# ---------------------------------------------------------------------------------------------
def _hydrate_xi(saved_pairs: list, current_lu: dict, team_id: int) -> list[dict]:
    """Simulasyonda dondurulmus (player_id, position) listesini saha cizimi icin oyuncu kartina cevirir."""
    if not saved_pairs:
        return []
    by_id = {
        r["player_id"]: dict(r) for r in (current_lu.get("starters") or []) + (current_lu.get("subs") or [])
    }
    missing_ids = [int(x[0]) for x in saved_pairs if int(x[0]) not in by_id]
    if missing_ids:
        ph = ",".join("?" * len(missing_ids))
        for r in conn.execute(
            f"SELECT id, api_id, name, position, photo_url FROM players WHERE id IN ({ph})", missing_ids
        ):
            by_id[r["id"]] = {
                "player_id": r["id"],
                "api_id": r["api_id"],
                "photo_url": r["photo_url"],
                "name": r["name"],
                "position": r["position"],
                "grid": None,
                "number": None,
            }
    out = []
    for pair in saved_pairs:
        pid, pos = int(pair[0]), pair[1]
        base = by_id.get(pid, {"player_id": pid, "api_id": None, "name": f"Oyuncu {pid}"})
        out.append({**base, "position": pos or base.get("position")})
    return out


def lineups(res: dict):
    before = res["kickoff_utc"]
    xi = {}
    saved_lu = res.get("lineup") or {}
    saved_xi = saved_lu.get("xi") or {}
    saved_sources = saved_lu.get("sources") or {}
    stale_lineup = False
    for side in ("home", "away"):
        team = res[side]
        lu = lineup_for(conn, team["id"], before, res.get("match_id"), as_of=True)
        tried = st.session_state.setdefault("lineup_tried", set())
        if (
            lu["source"] is None
            and team["id"] not in tried
            and router.api_football_enabled()
            and config.env("API_FOOTBALL_KEY")
        ):
            tried.add(team["id"])  # oturumda bir kez dene (1 istek, onbellekli)
            with st.spinner(f"{team['name']}: son maç kadrosu API-Football'dan çekiliyor…"):
                got = fetch_recent_lineup(conn, ApiFootball(conn), team["id"], before)
            if got:
                lu = lineup_for(conn, team["id"], before, res.get("match_id"), as_of=True)
        if saved_xi.get(side) or side in saved_sources:
            if lu["source"] == "Resmi 11" and saved_sources.get(side) not in ("Resmi 11", "Seçilen 11"):
                stale_lineup = True
            cur_ids = [r["player_id"] for r in lu.get("starters") or []]
            sav_ids = [int(x[0]) for x in saved_xi.get(side, [])]
            if cur_ids and set(cur_ids) != set(sav_ids) and saved_sources.get(side) != "Seçilen 11":
                stale_lineup = True
            lu = {
                **lu,
                "starters": _hydrate_xi(saved_xi.get(side, []), lu, team["id"]),
                "source": saved_sources.get(side),
                "note": "Bu simülasyonda kullanılan kadro."
                if saved_xi.get(side)
                else "Kayıt sırasında kadro yoktu.",
            }
            lu["subs"] = _hydrate_xi((saved_lu.get("bench") or {}).get(side, []), lu, team["id"])
        xi[side] = lu
    if stale_lineup:
        r1, r2 = st.columns([5, 2], vertical_alignment="center")
        r1.info(
            "Veritabanında bu maç için daha güncel bir ilk 11 var; saha ve model şeffaflığı bu "
            "simülasyonun üretildiği 11'i tutarlı biçimde gösteriyor."
        )
        if r2.button("Güncel kadroyla yenile", key=f"refresh_lu_{res.get('id')}", width="stretch"):
            with st.spinner("Güncel kadroyla yeniden hesaplanıyor…"):
                fresh = service.run(
                    conn,
                    res["home"]["id"],
                    res["away"]["id"],
                    res["match_type"],
                    res["kickoff_utc"],
                    res.get("match_id"),
                )
            open_sim(fresh["id"])
            st.rerun()
    c1, c2 = st.columns(2)
    for col, side in ((c1, "home"), (c2, "away")):
        lu = xi[side]
        label = lu["source"] or "Kadro yok"
        form = f" · {lu['formation']}" if lu["formation"] else ""
        col.html(
            f'<div class="ms-muted"><b>{html.escape(res[side]["name"])}</b> — {label}{form}. '
            f"{html.escape(lu['note'])}</div>"
        )
    if not (xi["home"]["starters"] or xi["away"]["starters"]):
        st.info(
            "İki takım için de kadro verisi yok; tahmin takım güçlerinden yapıldı (Kademe C/M). "
            "Resmî 11 sağlayıcıdan alındığında tahmin yenilenir. API anahtarı varsa son maç kadrosu "
            "da otomatik çekilir."
        )
        return xi
    st.html(ui.pitch(xi["home"]["starters"], xi["away"]["starters"]))
    with st.expander("Yedekler"):
        c1, c2 = st.columns(2)
        for col, side in ((c1, "home"), (c2, "away")):
            subs = xi[side]["subs"]
            col.write(", ".join(f"{s['number'] or ''} {s['name']}".strip() for s in subs) or "—")
    return xi


def lineup_editor(res: dict, xi: dict):
    return lineup_ui.lineup_editor(conn, res, xi, _unavailable, open_sim)


def _unavailable(match_id, team_id) -> dict[int, str]:
    if match_id is None:
        return {}
    rows = conn.execute(
        "SELECT player_id, reason FROM unavailable WHERE match_id = ? AND team_id = ?", (match_id, team_id)
    ).fetchall()
    return {r[0]: r[1] for r in rows}


@st.cache_data(max_entries=200)
def ranges(key: str) -> dict:
    return service.prob_ranges(json.loads(key))


def market_box(res: dict) -> None:
    """Piyasanin (bahis oranlarindan, marji arindirilmis) olasiligi: hibrit ve saf model kirilimiyla."""
    mk = service.market_probs(conn, res.get("match_id"))
    if not mk:
        return
    k = res["markets"]
    mb = res.get("market_blend") or {}
    applied = bool(mb.get("applied") and mb.get("raw_1x2"))
    raw_1x2 = mb.get("raw_1x2") if applied else None
    rows = [
        (lab, model, market, (raw_1x2[idx] if raw_1x2 else None))
        for idx, (lab, model, market) in enumerate(
            zip(("1", "X", "2"), (k["1x2"]["1"], k["1x2"]["X"], k["1x2"]["2"]), mk["1x2"], strict=True)
        )
    ]
    if "ou" in mk:
        rows.append(
            (
                "2.5 Üst",
                k["over_under"]["2.5"]["ust"],
                mk["ou"][0],
                (mb.get("raw_ou25") if applied else None),
            )
        )
    src = "Pinnacle" if mk["bookmaker"] == "Pinnacle" else "bahisçi ortalaması"
    w_pct = int(round(float(mb.get("weight", 0.0)) * 100)) if applied else 0
    hdr = f"**Piyasa ile karşılaştırma** ({src}, {ui.local_time(mk['captured_utc'])})"
    if applied:
        hdr += f" · *Hibrit kalibrasyon aktif (%{w_pct} piyasa)*"
    st.markdown(hdr)
    import altair as alt

    c_tbl, c_cht = st.columns([3, 3])
    if applied:
        tbl_rows = [
            {
                "Seçenek": lab,
                "Saf model": ui.pct(r),
                "Piyasa": ui.pct(p),
                "Nihai (Hibrit)": ui.pct(m),
                "Saf–Piyasa": f"{((r or m) - p) * 100:+.1f}".replace(".", ","),
            }
            for lab, m, p, r in rows
        ]
        chart_rows = (
            [{"Seçenek": lab, "Kaynak": "Saf model", "Olasılık": r} for lab, _, _, r in rows if r is not None]
            + [{"Seçenek": lab, "Kaynak": "Nihai (Hibrit)", "Olasılık": m} for lab, m, _, _ in rows]
            + [{"Seçenek": lab, "Kaynak": "Piyasa", "Olasılık": p} for lab, _, p, _ in rows]
        )
        palette = ["#8da095", "#1f8a5b", "#3c7dd9"]
    else:
        tbl_rows = [
            {
                "Seçenek": lab,
                "Model": ui.pct(m),
                "Piyasa": ui.pct(p),
                "Fark (puan)": f"{(m - p) * 100:+.1f}".replace(".", ","),
            }
            for lab, m, p, _ in rows
        ]
        chart_rows = [{"Seçenek": lab, "Kaynak": "Model", "Olasılık": m} for lab, m, _, _ in rows] + [
            {"Seçenek": lab, "Kaynak": "Piyasa", "Olasılık": p} for lab, _, p, _ in rows
        ]
        palette = ["#1f8a5b", "#3c7dd9"]

    c_tbl.dataframe(pd.DataFrame(tbl_rows), hide_index=True, width="stretch")
    c_cht.altair_chart(
        alt.Chart(pd.DataFrame(chart_rows))
        .mark_bar()
        .encode(
            x=alt.X("Seçenek:N", sort=[r[0] for r in rows], axis=alt.Axis(labelAngle=0), title=None),
            xOffset="Kaynak:N",
            y=alt.Y("Olasılık:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]), title=None),
            color=alt.Color("Kaynak:N", scale=alt.Scale(range=palette)),
            tooltip=["Seçenek", "Kaynak", alt.Tooltip("Olasılık:Q", format=".1%")],
        )
        .properties(height=210),
        width="stretch",
    )
    if applied:
        st.caption(
            f"Nihai tahmin, istatistiksel model ile maç öncesi {src} olasılığının belirsizliğe duyarlı "
            f"ters-lambda harmanıdır (%{w_pct} piyasa); tüm skor matrisi, Alt/Üst, KG ve kupon "
            "olasılıkları bu tutarlı dağılımdan üretilir. Ayarlar → Simülasyon'dan saf istatistiksel "
            "moda geçebilirsiniz. " + ui.DISCLAIMER
        )
    else:
        st.caption(
            "Piyasa olasılığı bahis oranlarından, bahisçi payı Shin yöntemiyle çıkarılarak hesaplanır. "
            "Geçmiş ölçümlerde piyasa modelden biraz daha isabetli; büyük bir fark çoğu zaman modelin "
            "bilmediği bir bilgiye (sakatlık, rotasyon, transfer) işaret eder, fırsat anlamına gelmez. "
            + ui.DISCLAIMER
        )


def summary_tab(res: dict):
    k = res["markets"]
    x = k["1x2"]
    rg = ranges(
        json.dumps(
            {key: res.get(key) for key in ("lambda_home", "lambda_away", "rho", "seed", "tiers", "method")}
        )
    )
    st.html(ui.prob_bar(x["1"], x["X"], x["2"]))
    c = st.columns(3)
    for col, key, name in zip(
        c, ("1", "X", "2"), (res["home"]["name"], "Beraberlik", res["away"]["name"]), strict=True
    ):
        band_txt = f"%80 aralık {ui.pct(rg[key][0], 0)}–{ui.pct(rg[key][1], 0)[1:]}"
        col.html(ui.stat_card(name, ui.pct(x[key]), f"adil oran {ui.odds(x[key])} · {band_txt}"))
    c = st.columns(3)
    c[0].html(
        ui.stat_card(
            "2.5 Üst",
            ui.pct(k["over_under"]["2.5"]["ust"]),
            f"adil oran {ui.odds(k['over_under']['2.5']['ust'])} · "
            f"{ui.pct(rg['ust25'][0], 0)}–{ui.pct(rg['ust25'][1], 0)[1:]}",
        )
    )
    c[1].html(
        ui.stat_card(
            "KG Var",
            ui.pct(k["btts"]["var"]),
            f"adil oran {ui.odds(k['btts']['var'])} · {ui.pct(rg['kg'][0], 0)}–{ui.pct(rg['kg'][1], 0)[1:]}",
        )
    )
    eh, ea = k["exp_goals"]
    c[2].html(ui.stat_card("Beklenen skor", f"{eh:.2f} – {ea:.2f}".replace(".", ","), "beklenen gol"))
    labels = (("1", "1"), ("X", "X"), ("2", "2"), ("ust25", "2.5 Üst"), ("kg", "KG Var"), ("dc12", "ÇS 12"))
    st.caption(
        "**Belirsizlik (%80 güven aralığı):** "
        + " · ".join(f"{lab} {ui.pct(rg[key][0], 0)}–{ui.pct(rg[key][1], 0)[1:]}" for key, lab in labels)
        + ". Veri ne kadar azsa aralık o kadar geniş; tek sayı modelin merkez tahminidir."
    )
    market_box(res)
    if res.get("knockout"):
        ko = res["knockout"]
        st.info(
            f"**Tur atlama:** {res['home']['name']} {ui.pct(ko['advance_home'])} · "
            f"{res['away']['name']} {ui.pct(1 - ko['advance_home'])} "
            f"(uzatmaya kalma {ui.pct(ko['extra_time'])}, penaltılar {ui.pct(ko['penalties'])})"
        )
    st.markdown("**En olası skorlar**")
    top = k["top_scores"][:5]
    cols = st.columns(len(top))
    for col, (i, j, p) in zip(cols, top, strict=True):
        col.html(ui.stat_card(f"{i}-{j}", ui.pct(p), f"adil oran {ui.odds(p)}"))
    st.caption(
        "Tek bir skorun olasılığı düşüktür: en olası skor bile genellikle 10 maçtan yalnızca 1'inde çıkar. "
        "Bütün skorlar *Derin analiz* sekmesinde."
    )
    st.markdown("**Olasılık katmanları**")
    lay = ui.layers(k)
    cols = st.columns(len(lay))
    for col, (name, items) in zip(cols, lay.items(), strict=True):
        with col.container(border=True):
            st.markdown(f"**{name}**")
            for m, p in sorted(items, key=lambda t: -t[1]):
                st.markdown(f"{m}: **{ui.pct(p)}** · {ui.odds(p)}")
    st.caption("%75 olasılık, 4 maçtan 1'inde kaybetmek demektir. " + ui.DISCLAIMER)


def deep_tab(res: dict):
    k = res["markets"]
    h, a = res["home"]["name"], res["away"]["name"]
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("**Skor olasılıkları**")
        st.altair_chart(ui.heatmap(res["matrix"], h, a), width="stretch")
    with c2:
        top3 = list(k["top_scores"])[:3]
        if top3:
            t3_lbl = " / ".join(f"{i}-{j}" for i, j, _ in top3)
            t3_p = sum(float(p) for _, _, p in top3)
            mat = res.get("matrix") or k.get("matrix")
            b01 = b23 = b4p = 0.0
            if mat:
                for i, row in enumerate(mat):
                    for j, pv in enumerate(row):
                        tot_g = i + j
                        if tot_g <= 1:
                            b01 += float(pv)
                        elif tot_g <= 3:
                            b23 += float(pv)
                        else:
                            b4p += float(pv)
            sc1, sc2 = st.columns(2)
            sc1.html(
                ui.stat_card(
                    "En olası 3 skor toplamı",
                    ui.pct(t3_p),
                    f"{t3_lbl} · adil oran {ui.odds(t3_p)}",
                )
            )
            sc2.html(
                ui.stat_card(
                    "Toplam gol bandı",
                    f"2-3 gol {ui.pct(b23)}",
                    f"0-1 gol {ui.pct(b01)} · 4+ gol {ui.pct(b4p)}",
                )
            )
        st.markdown("**En olası 10 skor**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Skor": f"{i}-{j}", "Olasılık": ui.pct(p), "Adil oran": ui.odds(p)}
                    for i, j, p in k["top_scores"]
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Gol dağılımı**")
        g = pd.DataFrame(
            {
                "Gol": [str(i) if i < 6 else "6+" for i in range(7)],
                h: list(k["home_goals"][:6]) + [sum(k["home_goals"][6:])],
                a: list(k["away_goals"][:6]) + [sum(k["away_goals"][6:])],
            }
        )
        st.bar_chart(g.set_index("Gol"), stack=False, height=240)
    with c2:
        st.markdown("**Alt / Üst**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Çizgi": f"{t}.5", "Alt": ui.pct(v["alt"]), "Üst": ui.pct(v["ust"])}
                    for t, v in enumerate(k["over_under"].values())
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        dc = k["double_chance"]
        st.markdown(f"**Çifte şans** · 1X {ui.pct(dc['1X'])} · 12 {ui.pct(dc['12'])} · X2 {ui.pct(dc['X2'])}")
    st.markdown("**İlk yarı / maç sonucu**")
    ht = res["ht_ft"]
    st.dataframe(
        pd.DataFrame(
            [[ui.pct(ht[f"{i}/{j}"]) for j in "1X2"] for i in "1X2"],
            index=["İY 1", "İY X", "İY 2"],
            columns=["MS 1", "MS X", "MS 2"],
        ),
        width="stretch",
    )
    st.caption("İlk yarı/maç sonucu yarıların bağımsız olduğu varsayımıyla hesaplanır. " + ui.DISCLAIMER)


def transparency_tab(res: dict):
    st.markdown(f"**Yöntem:** {res['method']} · model sürümü {res['model_version']} · tohum {res['seed']}")
    c1, c2 = st.columns(2)
    for col, side in ((c1, "home"), (c2, "away")):
        with col:
            lam = res[f"lambda_{side}"]
            st.markdown(f"**{res[side]['name']}** — beklenen gol **{lam:.2f}**".replace(".", ","))
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Katkı": n, "Gol": f"{v:+.2f}".replace(".", ",")}
                        for n, v in res["contributions"][side]
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
            t, why = res["tiers"][side]
            st.html(f"{ui.badge(t, why)} <span class='ms-muted'>{html.escape(why)}</span>")
    st.markdown(f"Düşük skor düzeltmesi (ρ): {res['rho']:+.3f}".replace(".", ","))
    lu = res.get("lineup")
    if lu:
        src = " · ".join(
            f"{res[s]['name']}: {lu['sources'][s] or 'kadro verisi yok'}" for s in ("home", "away")
        )
        st.markdown(f"**Kullanılan 11:** {src}")
        if not lu["applied"]:
            st.caption(
                "Kadro katmanı bu tahminde etkisiz: katsayılar geçmiş maçların oyuncu verisiyle ölçülür ve "
                "ancak ayrı bir test sezonunda skoru iyileştirirse açılır. Oyuncu verisi biriktikçe "
                "`matchsim calibrate-lineup` ile yeniden ölçülür."
            )
    exp = service.lineup_explanation(conn, res)
    if exp and any(exp[s].get("players") for s in ("home", "away")):
        with st.expander("🔍 Bu 11 olasılığı neden değiştirdi? (Oyuncu oyuncu katkı)"):
            e1, e2 = st.columns(2)
            for ecol, side in ((e1, "home"), (e2, "away")):
                ecol.markdown(f"**{html.escape(res[side]['name'])}**")
                pl_rows = exp[side].get("players") or []
                if not pl_rows:
                    ecol.caption("Kadro oyuncu verisi yok.")
                    continue
                ecol.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Oyuncu": r["name"],
                                "Mevki": ui.pos_label(r["position"]),
                                "Puan": r["rating"],
                                "Mevki farkı": r["diff_pos"],
                                "λ katkısı": r["impact"],
                            }
                            for r in pl_rows
                        ]
                    ),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Puan": st.column_config.NumberColumn(format="%.2f"),
                        "Mevki farkı": st.column_config.NumberColumn(format="%+.2f"),
                        "λ katkısı": st.column_config.NumberColumn(format="%+.3f"),
                    },
                )
    if res["notes"]:
        st.markdown("**Eksik veri ve nedenleri**")
        for n in res["notes"]:
            st.markdown(f"- {n}")


def dynamic_tab(res: dict):
    n = config.settings()["simulation"]["n_match"]
    st.write(
        f"Dakika dakika {ui.fmt_int(n)} maç oynatılır: skor durumu (geride olan takım baskı kurar). "
        "Kırmızı kart ve veri kademesine göre beklenen gol belirsizliği de simülasyona dahildir."
    )
    signature = (res["id"], tuple(res.get("changes", [])))
    if res.get("scenario") and st.session_state.get("scenario_key") == signature:
        res["mc"] = st.session_state.get("scenario_mc")
    if st.button("Dinamik simülasyonu çalıştır", type="primary"):
        bar = st.progress(0.0, text="Simüle ediliyor…")
        service.monte_carlo(
            conn, res, progress=lambda f: bar.progress(f, text=f"Simüle ediliyor… {ui.pct(f, 0)}")
        )
        if res.get("scenario"):
            st.session_state.update(scenario_key=signature, scenario_mc=res["mc"])
        bar.empty()
    if res.get("mc"):
        mc, an = res["mc"]["markets"], res["markets"]
        items = [
            ("MS 1", an["1x2"]["1"], mc["1x2"]["1"]),
            ("MS X", an["1x2"]["X"], mc["1x2"]["X"]),
            ("MS 2", an["1x2"]["2"], mc["1x2"]["2"]),
            ("2.5 Üst", an["over_under"]["2.5"]["ust"], mc["over_under"]["2.5"]["ust"]),
            ("KG Var", an["btts"]["var"], mc["btts"]["var"]),
        ]
        df = pd.DataFrame(
            [
                {
                    "Pazar": label,
                    "Analitik": ui.pct(a_p),
                    "Dinamik": ui.pct(m_p),
                    "Fark": f"{(m_p - a_p) * 100:+.1f} puan".replace(".", ","),
                }
                for label, a_p, m_p in items
            ]
        )
        n_mc = res["mc"]["n"]
        max_se = 1.96 * (0.25 / max(1, n_mc)) ** 0.5 * 100
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption(
            f"{n_mc:,} simülasyon (simülasyon hassasiyeti en fazla ±{max_se:.2f} puan, %95 güven). ".replace(
                ",", "."
            )
            + "Analitik ile dinamik arasındaki fark skor durumu (geride olan takımın baskısı), "
            "kırmızı kart ve model belirsizliği etkilerinden gelir. " + ui.DISCLAIMER
        )


def scenario_box(res: dict) -> dict:
    """Senaryo kaydiricilari: analitik sonuc aninda yeniden hesaplanir, once/sonra gosterilir."""

    def reset():
        for k in ("att_home", "att_away", "def_home", "def_away"):
            st.session_state[f"{k}_{res['id']}"] = 0

    with st.expander("Senaryo · Takım gücünü değiştir", icon=":material/tune:"):
        st.button("Değişiklikleri sıfırla", key=f"reset_{res['id']}", on_click=reset)
        c1, c2 = st.columns(2)
        vals = {}
        for col, side in ((c1, "home"), (c2, "away")):
            col.markdown(f"**{html.escape(res[side]['name'])}**")
            vals[f"att_{side}"] = col.slider(
                "Hücum", -30, 30, 0, 5, format="%d%%", key=f"att_{side}_{res['id']}"
            )
            vals[f"def_{side}"] = col.slider(
                "Savunma", -30, 30, 0, 5, format="%d%%", key=f"def_{side}_{res['id']}"
            )
        if not any(vals.values()):
            st.caption("Kaydırıcılar sıfırdayken modelin kendi tahmini gösterilir.")
            return res
    new = service.scenario(res, *(vals[k] / 100 for k in ("att_home", "def_home", "att_away", "def_away")))
    b, n = res["markets"]["1x2"], new["markets"]["1x2"]
    st.warning(
        "**Senaryo** (modelin tahmini değil): "
        + " · ".join(
            f"{lab} {ui.pct(b[k])} → **{ui.pct(n[k])}**" for k, lab in (("1", "1"), ("X", "X"), ("2", "2"))
        )
    )
    return new


FORM_COLOR = {"G": "#15803d", "B": "#6b7280", "M": "#b91c1c"}


def form_row(res: dict):
    """Iki takimin son 5 maci: model bunlari zaman agirligiyla zaten kullanir; burada gorunur kilinir."""
    cols = st.columns(2)
    for col, side in zip(cols, ("home", "away"), strict=True):
        games = service.team_form(conn, res[side]["id"], res["kickoff_utc"])
        if not games:
            continue
        chips = "".join(
            f'<span title="{g["date"]} · {"ev" if g["home"] else "dep"} · {html.escape(g["opponent"])} '
            f'{g["gf"]}-{g["ga"]} · {html.escape(g["league"] or "")}" style="display:inline-block;width:22px;'
            f"height:22px;line-height:22px;margin:0 2px;border-radius:4px;color:#fff;text-align:center;"
            f'font-size:0.75rem;font-weight:700;background:{FORM_COLOR[g["result"]]}">{g["result"]}</span>'
            for g in reversed(games)
        )
        col.html(
            f'<div style="text-align:center"><span class="ms-muted">Son {len(games)} maç (soldan sağa '
            f"eskiden yeniye; üzerine gelince ayrıntı)</span><br>{chips}</div>"
        )


def match_screen(sim_id: int):
    res = service.load(conn, sim_id)
    if res is None:
        close_sim()
        st.rerun()
    if st.button("← Maçlara dön"):
        close_sim()
        st.rerun()
    h_info = service.team_info(conn, res["home"]["id"])
    a_info = service.team_info(conn, res["away"]["id"])
    h = {**res["home"], **{k: v for k, v in h_info.items() if v is not None}}
    a = {**res["away"], **{k: v for k, v in a_info.items() if v is not None}}
    ui.prefetch_teams([h, a], max_wait=1.5)
    c1, c2, c3 = st.columns([4, 2, 4], vertical_alignment="center")
    c1.html(
        f'<div class="ms-big">{ui.logo(h)}<div>{html.escape(h["name"])}</div>'
        f"{ui.badge(*res['tiers']['home'])}</div>"
    )
    rv = service.match_review(conn, res)
    center = c2.empty()
    eh, ea = res["markets"]["exp_goals"]
    if rv:
        mtype_lbl = service.MATCH_TYPES[res["match_type"]]
        center.html(
            f'<div class="ms-big"><div class="ms-muted">✅ Maç Bitti · {mtype_lbl}</div>'
            f'<div style="font-size:2.3rem;color:#22c55e">{rv["score"][0]} – {rv["score"][1]}</div>'
            + f'<div class="ms-muted">Model ön-tahmini: {eh:.1f} – {ea:.1f} gol · '.replace(".", ",")
            + f"{ui.local_time(res['kickoff_utc'])}</div></div>"
        )
    c3.html(
        f'<div class="ms-big">{ui.logo(a)}<div>{html.escape(a["name"])}</div>'
        f"{ui.badge(*res['tiers']['away'])}</div>"
    )
    if rv:
        with st.container(border=True):
            st.markdown(f"**Maç bitti: {rv['score'][0]} – {rv['score'][1]}.** Tahminle karşılaştırma:")
            for line in rv["lines"]:
                st.markdown(f"- {line}")
    form_row(res)
    if res["notes"]:
        st.warning("**Eksik veri:** " + " ".join(res["notes"]), icon="ℹ️")
    base = res
    res = scenario_box(base)
    if not rv:
        eh, ea = res["markets"]["exp_goals"]
        label = "Senaryo" if res.get("scenario") else service.MATCH_TYPES[res["match_type"]]
        center.html(
            f'<div class="ms-big"><div class="ms-muted">{label}</div>'
            f'<div style="font-size:2rem">{eh:.1f} – {ea:.1f}</div>'.replace(".", ",")
            + f'<div class="ms-muted">beklenen gol · {ui.local_time(res["kickoff_utc"])}</div></div>'
        )
    centre.compare(base, res)
    tabs = st.tabs(
        ["Özet", "Kadrolar", "Derin analiz", "Dinamik simülasyon", "Tahmin geçmişi", "Model şeffaflığı"],
        key=f"sections_{sim_id}",
        on_change="rerun",
    )
    panels = [
        lambda: summary_tab(res),
        lambda: lineup_editor(base, lineups(base)),
        lambda: deep_tab(res),
        lambda: dynamic_tab(res),
        lambda: centre.timeline(conn, base),
        lambda: transparency_tab(res),
    ]
    for tab, render in zip(tabs, panels, strict=True):
        if tab.open:
            with tab:
                render()
    if res.get("scenario"):
        st.caption("Senaryo geçici. Ana kayda dönmek için değişiklikleri sıfırla.")
        return
    ctx = match_panels.context_box(conn, res)
    rg_export = ranges(
        json.dumps(
            {key: res.get(key) for key in ("lambda_home", "lambda_away", "rho", "seed", "tiers", "method")}
        )
    )
    match_panels.export_box(res, rg_export, ctx)
    preview_box(res)
    coupon_box(res)


def preview_box(res: dict):
    with st.expander("📝 Maç önü analizi"):
        pv = res.get("preview")
        if st.button("Yazıyı oluştur" if not pv else "Yeniden oluştur", key=f"pv_{res.get('id')}"):
            with st.spinner("Yazı hazırlanıyor…"):
                pv = service.write_preview(conn, res)["preview"]
        if not pv:
            st.caption(
                "Takımların formu, gol ve xG eğilimi, lig sırası, eksikler ve kilit oyuncular üzerinden "
                "yorum. "
                "Ayarlar'da dil modeli seçiliyse analizi o yazar; yazdığı her sayı veriyle karşılaştırılır, "
                "uyuşmazsa şablon metin kullanılır."
            )
            return
        st.markdown(pv["text"])
        st.caption(f"Kaynak: {pv['source']}" + (f" · {pv['note']}" if pv.get("note") else ""))
        st.download_button(
            "Yazıyı indir (Markdown)",
            pv["text"],
            file_name=f"mac-onu-{res['home']['name']}-{res['away']['name']}.md",
            mime="text/markdown",
            key=f"pv_dl_{res.get('id')}",
        )


# Tarayici geri/ileri dugmesi URL'deki ?sim=... parametresini gunceller; tek dogruluk kaynagi URL'dir
_q_sim = st.query_params.get("sim", "")
sim = int(_q_sim) if str(_q_sim).isdigit() else None
if sim is not None:
    st.session_state["sim"] = sim
    match_screen(sim)
else:
    st.session_state.pop("sim", None)
    home_screen()
