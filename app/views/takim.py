"""Takim sayfasi: form, kadro, sakat/cezali listesi, Elo grafigi ve fikstur."""

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import config, service
from matchsim.db import repo
from matchsim.features import lineup_editor as le
from matchsim.features import player_value

conn = repo.connect()
ui.css()

st.title("🛡️ Takım profili")
teams = conn.execute(
    "SELECT t.id, t.name, t.country, t.national FROM teams t WHERE t.id IN ("
    " SELECT home_team_id FROM matches UNION SELECT away_team_id FROM matches"
    ") ORDER BY t.national, t.name COLLATE NOCASE"
).fetchall()
if not teams:
    st.info("Henüz takım verisi yok. Veriler indirildikten sonra takım profilleri burada görünür.")
    st.stop()

labels = {
    r["id"]: r["name"] + (" · milli" if r["national"] else f" · {r['country']}" if r["country"] else "")
    for r in teams
}
team_id = st.selectbox("Takım seçin", list(labels), format_func=labels.get, key="team_page_pick")
info = service.team_info(conn, team_id)

fav_cfg = config.settings().get("favorites") or {}
fav_teams = list(fav_cfg.get("teams") or [])
is_fav = team_id in fav_teams
c_head1, c_head2 = st.columns([6, 2], vertical_alignment="center")
c_head1.html(f'<div class="ms-team">{ui.logo(info)}<span>{info["name"]}</span></div>')
if c_head2.button("⭐ Favoriden çıkar" if is_fav else "☆ Favorilere ekle", key="team_fav_btn"):
    updated = [t for t in fav_teams if t != team_id] if is_fav else [*fav_teams, team_id]
    config.save_local("favorites.teams", updated)
    st.toast("Favoriler güncellendi")
    st.rerun()

tab_form, tab_squad, tab_elo, tab_fix = st.tabs(["Form ve sakatlıklar", "Kadro", "Elo grafiği", "Fikstür"])

with tab_form:
    rows = conn.execute(
        "SELECT m.kickoff_utc, m.home_team_id, m.away_team_id, m.home_goals, m.away_goals,"
        " m.home_xg, m.away_xg, l.name AS league, th.name AS home_name, ta.name AS away_name"
        " FROM matches m"
        " JOIN teams th ON th.id = m.home_team_id JOIN teams ta ON ta.id = m.away_team_id"
        " LEFT JOIN leagues l ON l.id = m.competition"
        " WHERE m.home_goals IS NOT NULL AND ? IN (m.home_team_id, m.away_team_id)"
        " ORDER BY m.kickoff_utc DESC LIMIT 10",
        (team_id,),
    ).fetchall()
    if not rows:
        st.info("Bu takım için oynanmış maç kaydı yok.")
    else:
        form_rows = []
        pts = 0
        for r in rows:
            is_h = r["home_team_id"] == team_id
            gf, ga = (r["home_goals"], r["away_goals"]) if is_h else (r["away_goals"], r["home_goals"])
            res_ch = "G" if gf > ga else "B" if gf == ga else "M"
            pts += 3 if res_ch == "G" else 1 if res_ch == "B" else 0
            xg_f = r["home_xg"] if is_h else r["away_xg"]
            xg_a = r["away_xg"] if is_h else r["home_xg"]
            form_rows.append(
                {
                    "Tarih": ui.local_time(r["kickoff_utc"])[:10],
                    "Turnuva": r["league"] or "—",
                    "Ev/Dep": "Ev" if is_h else "Dep",
                    "Rakip": r["away_name"] if is_h else r["home_name"],
                    "Skor": f"{gf}-{ga}",
                    "Sonuç": res_ch,
                    "xG": f"{xg_f:.2f}-{xg_a:.2f}" if xg_f is not None and xg_a is not None else "–",
                }
            )
        st.metric(f"Son {len(rows)} maç puanı", f"{pts} / {3 * len(rows)}")
        st.dataframe(pd.DataFrame(form_rows), hide_index=True, width="stretch")

    unavail = conn.execute(
        "SELECT p.name, p.position, u.kind, u.reason, u.fetched_at_utc"
        " FROM unavailable u JOIN players p ON p.id = u.player_id"
        " WHERE u.team_id = ? ORDER BY u.fetched_at_utc DESC LIMIT 30",
        (team_id,),
    ).fetchall()
    st.subheader("Sakat ve cezalı oyuncular")
    if not unavail:
        st.caption("Kayıtlı güncel sakat veya cezalı oyuncu yok.")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Oyuncu": r["name"],
                        "Mevki": r["position"] or "—",
                        "Durum": "Şüpheli" if r["kind"] == "doubtful" else "Eksik",
                        "Neden": r["reason"] or "—",
                        "Güncelleme": ui.local_time(r["fetched_at_utc"]),
                    }
                    for r in unavail
                ]
            ),
            hide_index=True,
            width="stretch",
        )

with tab_squad:
    squad = le.squad(conn, team_id)
    if not squad:
        st.info("Bu takım için kayıtlı kadro verisi yok.")
    else:
        a, b = player_value.ws_to_api(conn)
        stats = {
            r["player_id"]: dict(r)
            for r in conn.execute(
                "SELECT s.player_id, count(*) AS games, sum(s.minutes) AS minutes,"
                " sum(coalesce(s.goals, 0)) AS goals, sum(coalesce(s.assists, 0)) AS assists,"
                " avg(coalesce(s.rating, ? + ? * s.rating_ws)) AS rating"
                " FROM player_match_stats s WHERE s.team_id = ? AND s.minutes > 0 GROUP BY s.player_id",
                (a, b, team_id),
            ).fetchall()
        }
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Oyuncu": p["name"],
                        "Mevki": p["position"] or "—",
                        "Maç": stats.get(p["player_id"], {}).get("games", 0),
                        "Dakika": stats.get(p["player_id"], {}).get("minutes", 0),
                        "Gol": stats.get(p["player_id"], {}).get("goals", 0),
                        "Asist": stats.get(p["player_id"], {}).get("assists", 0),
                        "Puan": (
                            round(stats[p["player_id"]]["rating"], 2)
                            if stats.get(p["player_id"], {}).get("rating") is not None
                            else None
                        ),
                    }
                    for p in squad
                ]
            ),
            hide_index=True,
            width="stretch",
        )

with tab_elo:
    elo_rows = conn.execute(
        "SELECT date, elo, source FROM elo WHERE team_id = ? ORDER BY date", (team_id,)
    ).fetchall()
    if not elo_rows:
        st.info("Bu takım için kayıtlı Elo zaman serisi yok.")
    else:
        edf = pd.DataFrame([dict(r) for r in elo_rows])
        st.metric("Son Elo", f"{edf.iloc[-1]['elo']:.0f}")
        chart = (
            alt.Chart(edf)
            .mark_line(point=True)
            .encode(
                x=alt.X("date:T", title="Tarih"),
                y=alt.Y("elo:Q", title="Elo", scale=alt.Scale(zero=False)),
                color="source:N",
                tooltip=["date", alt.Tooltip("elo:Q", format=".1f"), "source"],
            )
            .properties(height=320)
        )
        st.altair_chart(chart, width="stretch")

with tab_fix:
    fix_rows = conn.execute(
        "SELECT m.id, m.kickoff_utc, l.name AS league, th.name AS home, ta.name AS away,"
        " m.home_goals, m.away_goals, m.home_team_id, m.away_team_id, m.competition, m.round"
        " FROM matches m"
        " JOIN teams th ON th.id = m.home_team_id JOIN teams ta ON ta.id = m.away_team_id"
        " LEFT JOIN leagues l ON l.id = m.competition"
        " WHERE ? IN (m.home_team_id, m.away_team_id)"
        " ORDER BY m.kickoff_utc DESC LIMIT 30",
        (team_id,),
    ).fetchall()
    if not fix_rows:
        st.info("Fikstür bulunamadı.")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Tarih": ui.local_time(r["kickoff_utc"]),
                        "Turnuva": r["league"] or "—",
                        "Ev sahibi": r["home"],
                        "Skor": (
                            f"{r['home_goals']}-{r['away_goals']}"
                            if r["home_goals"] is not None
                            else "—"
                        ),
                        "Deplasman": r["away"],
                    }
                    for r in fix_rows
                ]
            ),
            hide_index=True,
            width="stretch",
        )
