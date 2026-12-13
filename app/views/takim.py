"""Takim sayfasi: form, kadro, sakat/cezali listesi, Elo grafigi ve fikstur."""

import altair as alt
import pandas as pd
import streamlit as st
import ui

from matchsim import config, service
from matchsim.db import aliases, repo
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

fav_cfg = config.settings().get("favorites") or {}
fav_teams = list(fav_cfg.get("teams") or [])
team_ids = [r["id"] for r in teams]


def _default_team_index() -> int:
    for ft in fav_teams:
        if ft in team_ids:
            return team_ids.index(ft)
    # Favori yoksa Super Lig veya buyuk 5 ligden aktif (kadrosu/maci olan) ilk takim
    preferred = conn.execute(
        "SELECT m.home_team_id AS tid FROM matches m"
        " WHERE m.competition IN (203, 39, 140, 78, 135, 61) AND m.home_goals IS NOT NULL"
        " GROUP BY m.home_team_id ORDER BY m.competition != 203, count(*) DESC LIMIT 1"
    ).fetchone()
    if preferred and preferred["tid"] in team_ids:
        return team_ids.index(preferred["tid"])
    return 0


labels = {
    r["id"]: r["name"]
    + (" · milli takım" if r["national"] else f" · {ui.country_tr(r['country'])}" if r["country"] else "")
    for r in teams
}
team_id = st.selectbox(
    "Takım seçin",
    team_ids,
    index=_default_team_index(),
    format_func=labels.get,
    key="team_page_pick",
)
info = service.team_info(conn, team_id)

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
        "SELECT m.kickoff_utc, m.competition, m.home_team_id, m.away_team_id, m.home_goals, m.away_goals,"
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
                    "Turnuva": ui.comp_label(r["competition"], r["league"]),
                    "Ev/Dep": "Ev" if is_h else "Dep",
                    "Rakip": r["away_name"] if is_h else r["home_name"],
                    "Skor": f"{gf}-{ga}",
                    "Sonuç": res_ch,
                    "xG": (
                        f"{ui.fmt_num(xg_f, 2)} – {ui.fmt_num(xg_a, 2)}"
                        if xg_f is not None and xg_a is not None
                        else "—"
                    ),
                }
            )
        st.html(ui.stat_card(f"Son {len(rows)} maç puanı", f"{pts} / {3 * len(rows)}"))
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
                        "Mevki": ui.pos_label(r["position"]),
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
        # Gorunum katmaninda da normalize ad bazli tekillestirme (cift oyuncu koruyucusu)
        deduped: dict[str, dict] = {}
        for p in squad:
            nk = aliases.normalize(p["name"]) or str(p["player_id"])
            st_row = stats.get(p["player_id"], {})
            entry = {
                "Oyuncu": p["name"],
                "Mevki": p["position"],
                "Maç": int(st_row.get("games", 0) or 0),
                "Dakika": int(st_row.get("minutes", 0) or 0),
                "Gol": int(st_row.get("goals", 0) or 0),
                "Asist": int(st_row.get("assists", 0) or 0),
                "Puan": (
                    round(float(st_row["rating"]), 2)
                    if st_row.get("rating") is not None
                    else None
                ),
            }
            if nk not in deduped:
                deduped[nk] = entry
            else:
                prev = deduped[nk]
                prev["Mevki"] = prev["Mevki"] or entry["Mevki"]
                prev["Maç"] += entry["Maç"]
                prev["Dakika"] += entry["Dakika"]
                prev["Gol"] += entry["Gol"]
                prev["Asist"] += entry["Asist"]
                if prev["Puan"] is None and entry["Puan"] is not None:
                    prev["Puan"] = entry["Puan"]
        squad_rows = []
        for row in deduped.values():
            row["Mevki"] = ui.pos_label(row["Mevki"])
            squad_rows.append(row)
        squad_df = pd.DataFrame(squad_rows).sort_values(
            ["Dakika", "Maç", "Oyuncu"], ascending=[False, False, True]
        )
        st.dataframe(
            squad_df,
            hide_index=True,
            width="stretch",
            column_config={
                "Puan": st.column_config.NumberColumn("Puan", format="%.2f"),
            },
        )

with tab_elo:
    elo_rows = conn.execute(
        "SELECT date, elo, source FROM elo WHERE team_id = ? ORDER BY date", (team_id,)
    ).fetchall()
    if not elo_rows:
        st.info("Bu takım için kayıtlı Elo zaman serisi yok.")
    else:
        edf = pd.DataFrame([dict(r) for r in elo_rows])
        st.html(ui.stat_card("Son Elo", ui.fmt_int(edf.iloc[-1]["elo"])))
        chart = (
            alt.Chart(edf)
            .mark_line(point=True)
            .encode(
                x=alt.X("date:T", title="Tarih"),
                y=alt.Y("elo:Q", title="Elo", scale=alt.Scale(zero=False)),
                color="source:N",
                tooltip=["date", alt.Tooltip("elo:Q", format=".1f"), "source"],
            )
            .properties(height=320, usermeta={"embedOptions": {"actions": False}})
        )
        st.altair_chart(chart, width="stretch")

with tab_fix:
    fix_rows = conn.execute(
        "SELECT m.id, m.kickoff_utc, m.competition, l.name AS league, th.name AS home, ta.name AS away,"
        " m.home_goals, m.away_goals, m.home_team_id, m.away_team_id, m.round"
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
                        "Turnuva": ui.comp_label(r["competition"], r["league"]),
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
