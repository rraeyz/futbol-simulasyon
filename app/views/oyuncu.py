"""Oyuncu sayfasi: sezon grafigi, mac dokumu ve takim icindeki yeri."""

import altair as alt
import pandas as pd
import streamlit as st
import ui
from components import players as player_ui

from matchsim import config, explore
from matchsim.db import aliases
from matchsim.features import lineup_editor, player_value

conn = ui.conn()


@st.cache_data(ttl=300, show_spinner="Oyuncu listesi hazırlanıyor…")
def _load_all_players(_conn, database: str, revision: int) -> list[dict]:
    rows = _conn.execute(
        "SELECT p.id, p.name, p.position, t.id AS team_id, t.name AS team, sum(s.minutes) AS minutes"
        " FROM players p JOIN player_match_stats s ON s.player_id = p.id"
        " LEFT JOIN teams t ON t.id = coalesce(p.team_id, s.team_id)"
        " WHERE s.minutes > 0 GROUP BY p.id ORDER BY minutes DESC"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["_nn"] = aliases.normalize(d["name"] or "")
        d["_nt"] = aliases.normalize(d["team"] or "")
        out.append(d)
    return out


ui.heading("Oyuncu profili", "Keşfet")
total = conn.execute("SELECT count(*) FROM players").fetchone()[0]
if not total or not conn.execute("SELECT 1 FROM player_match_stats WHERE minutes>0 LIMIT 1").fetchone():
    st.info(
        "Henüz oyuncu istatistiği yok. Oyuncu verileri kadro kaynaklarından (API-Football, ESPN, "
        "WhoScored, FBref) geldikçe burada görünür."
    )
    st.stop()

fav_teams = set((config.settings().get("favorites") or {}).get("teams") or [])
search_raw = st.text_input(
    "Oyuncu veya takım ara",
    placeholder=(
        f"{ui.fmt_int(total)} oyuncu içinde ad veya takım yazın (ör. Lamine Yamal, Cristiano Ronaldo)…"
    ),
    key="player_page_search",
)
search_norm = aliases.normalize(search_raw) if search_raw.strip() else ""


def _label(r) -> str:
    return f"{r['name']} · {r['team'] or '—'} ({ui.pos_label(r['position'])}, {ui.fmt_int(r['minutes'])} dk)"


pid: int | None = None
if search_norm:
    revision = conn.execute("PRAGMA data_version").fetchone()[0]
    all_players = _load_all_players(conn, str(config.DB_PATH), revision)
    matches = [r for r in all_players if search_norm in r["_nn"] or search_norm in r["_nt"]]
    if not matches:
        st.info(f"'{search_raw.strip()}' ile eşleşen oyuncu bulunamadı.")
        st.stop()
    # Tam ad eslesmesini one al, ardindan sureye gore sirala
    matches.sort(
        key=lambda r: (
            r["_nn"] == search_norm,
            r["_nn"].startswith(search_norm),
            int(r["minutes"] or 0),
        ),
        reverse=True,
    )
    if len(matches) == 1:
        pid = matches[0]["id"]
        players = matches
    else:
        players = matches[:100]
        labels = {r["id"]: _label(r) for r in players}
        pid = st.selectbox(
            f"Eşleşen oyuncular ({len(matches)})",
            [r["id"] for r in players],
            index=0,
            format_func=labels.get,
            key="player_page_pick",
        )
else:
    fav_players = []
    for tid in sorted(fav_teams):
        active = [r["player_id"] for r in lineup_editor.squad(conn, tid)]
        if not active:
            continue
        placeholders = ",".join("?" for _ in active)
        fav_players.extend(
            dict(r)
            for r in conn.execute(
                "SELECT p.id,p.name,p.position,t.id team_id,t.name team,sum(s.minutes) minutes "
                "FROM players p JOIN player_match_stats s ON s.player_id=p.id JOIN teams t ON t.id=s.team_id "
                f"WHERE t.id=? AND s.minutes>0 AND p.id IN ({placeholders}) "
                "GROUP BY p.id ORDER BY minutes DESC",
                (tid, *active),
            )
        )
    fav_players = list({r["id"]: r for r in fav_players}.values())
    if fav_players:
        players = fav_players[:200]
        labels = {r["id"]: _label(r) for r in players}
        pid = st.selectbox(
            "Favori takım oyuncuları",
            [r["id"] for r in players],
            index=0,
            format_func=labels.get,
            key="player_page_pick",
        )
    else:
        st.info(
            "İncelemek istediğiniz oyuncunun adını veya takımını yukarıdaki arama kutusuna yazın "
            "(veritabanındaki tüm oyuncular anında aranır). Takım profilinde bir takımı ⭐ Favorilere "
            "eklerseniz oyuncuları burada hızlı seçim olarak görünür."
        )
        st.stop()
picked = next(r for r in players if r["id"] == pid)

rows = explore.player_matches(conn, pid, explore.Filter())
if not rows:
    st.info("Bu oyuncu için maç kaydı bulunamadı.")
    st.stop()

df = pd.DataFrame(rows).sort_values("kickoff_utc")
total_min = int(df["minutes"].fillna(0).sum())
total_goals = int(df["goals"].fillna(0).sum())
total_assists = int(df["assists"].fillna(0).sum())
avg_rating = float(df["rating"].dropna().mean()) if df["rating"].notna().any() else None
total_xg = float(df["xg"].dropna().sum()) if df["xg"].notna().any() else None

st.subheader(f"{picked['name']} · {picked['team'] or '—'} ({ui.pos_label(picked['position'], long=True)})")
c1, c2, c3, c4, c5 = st.columns(5)
c1.html(ui.stat_card("Maç", ui.fmt_int(len(df))))
c2.html(ui.stat_card("Dakika", ui.fmt_int(total_min)))
c3.html(ui.stat_card("Gol / Asist", f"{total_goals} / {total_assists}"))
c4.html(ui.stat_card("Ortalama puan", ui.fmt_num(avg_rating, 2)))
c5.html(
    ui.stat_card(
        "Toplam xG",
        ui.fmt_num(total_xg, 2),
        "" if total_xg is not None else "Sportmonks / FBref ile dolar",
    )
)

with st.expander("Son maçlarda süre ve hücum katkısı", icon=":material/query_stats:"):
    recent = df[df["minutes"].fillna(0) > 0].tail(10)
    if not recent.empty:
        stats = recent[["goals", "assists", "xg"]].apply(pd.to_numeric, errors="coerce")
        rates = st.columns(3)
        for column, field, label in zip(rates, stats, ["Gol", "Asist", "xG"], strict=True):
            covered = recent.loc[stats[field].notna(), "minutes"].sum()
            value = ui.fmt_num(90 * stats[field].sum() / covered, 2) if covered else "—"
            column.html(ui.stat_card(label + " / 90", value, f"{int(covered)} dk veri"))
        st.bar_chart(
            pd.DataFrame({"Tarih": recent["kickoff_utc"].str[:10], "Dakika": recent["minutes"]}),
            x="Tarih",
            y="Dakika",
            color="#15b78a",
            height=190,
        )
    else:
        st.caption("Oynama süresi kaydı yok.")

player_ui.compare(
    conn,
    picked,
    lambda: (
        all_players
        if search_norm
        else _load_all_players(conn, str(config.DB_PATH), conn.execute("PRAGMA data_version").fetchone()[0])
    ),
    _label,
)
st.subheader("Sezon grafiği")
df["Tarih"] = pd.to_datetime(df["kickoff_utc"]).dt.strftime("%d.%m.%Y")
df["TarihISO"] = pd.to_datetime(df["kickoff_utc"]).dt.strftime("%Y-%m-%d")
df["Gol+Asist"] = df["goals"].fillna(0) + df["assists"].fillna(0)
if df["rating"].notna().any():
    chart = (
        alt.Chart(df.dropna(subset=["rating"]))
        .mark_line(point=True, color="#1f8a5b")
        .encode(
            x=alt.X("TarihISO:T", title="Maç tarihi"),
            y=alt.Y("rating:Q", title="Maç puanı", scale=alt.Scale(zero=False), axis=alt.Axis(format=".2f")),
            tooltip=[
                "Tarih",
                "home",
                "away",
                "minutes",
                "goals",
                "assists",
                alt.Tooltip("rating:Q", format=".2f"),
            ],
        )
        .properties(height=280, usermeta={"embedOptions": {"actions": False}})
    )
    st.altair_chart(chart, width="stretch")
elif float(df["Gol+Asist"].sum()) > 0:
    chart = (
        alt.Chart(df)
        .mark_bar(color="#1f8a5b")
        .encode(
            x=alt.X("Tarih:N", title="Maç tarihi"),
            y=alt.Y("Gol+Asist:Q", title="Gol + Asist", axis=alt.Axis(format=".0f")),
            tooltip=["Tarih", "home", "away", "minutes", "goals", "assists"],
        )
        .properties(height=280, usermeta={"embedOptions": {"actions": False}})
    )
    st.altair_chart(chart, width="stretch")
else:
    st.info(
        "Bu oyuncu için kayıtlı maç puanı veya gol/asist katkısı bulunmuyor; yalnızca süre dökümü "
        "aşağıdaki maç tablosunda listelenmektedir."
    )

if picked["team_id"] is not None:
    a, b = player_value.ws_to_api(conn)
    st.subheader(f"Takım içindeki yeri ({picked['team'] or '—'})")
    past = st.toggle("Kulüp arşivini dahil et", key="all_mates")
    active = {p["player_id"] for p in lineup_editor.squad(conn, picked["team_id"])}
    mates = conn.execute(
        "SELECT p.id, p.name, coalesce(max(s.position), p.position) AS pos,"
        " sum(s.minutes) AS minutes, sum(coalesce(s.goals, 0)) AS goals,"
        " sum(coalesce(s.assists, 0)) AS assists,"
        " avg(coalesce(s.rating, ? + ? * s.rating_ws)) AS rating"
        " FROM player_match_stats s JOIN players p ON p.id = s.player_id"
        " WHERE (s.team_id = ? OR (s.team_id IS NULL AND p.team_id = ?)) AND s.minutes > 0"
        " GROUP BY p.id ORDER BY minutes DESC",
        (a, b, picked["team_id"], picked["team_id"]),
    ).fetchall()
    mdf = pd.DataFrame([dict(r) for r in mates if past or r["id"] in active])
    if not mdf.empty:
        mdf["G+A/90"] = ((mdf["goals"] + mdf["assists"]) * 90 / mdf["minutes"]).round(2)
        mdf["pos"] = mdf["pos"].map(ui.pos_label)
        current = mdf.loc[mdf["id"] == pid]
        if not current.empty:
            min_rank = int((mdf["minutes"] > current.iloc[0]["minutes"]).sum()) + 1
            ga_rank = int((mdf["G+A/90"] > current.iloc[0]["G+A/90"]).sum()) + 1
            st.caption(
                f"Kulüpteki dakika sırası {min_rank} / {len(mdf)} · G+A/90 sırası {ga_rank} / {len(mdf)}"
            )
        else:
            st.caption("Güncel kadroda görünmeyen oyuncunun sırası hesaplanmadı.")
        mdf["G+A/90"] = mdf["G+A/90"].map(ui.fmt_num)
        mdf["rating"] = mdf["rating"].map(ui.fmt_num)
        st.dataframe(
            mdf.rename(
                columns={
                    "name": "Oyuncu",
                    "pos": "Mevki",
                    "minutes": "Dakika",
                    "goals": "Gol",
                    "assists": "Asist",
                    "rating": "Puan",
                }
            ).drop(columns=["id"]),
            hide_index=True,
            width="stretch",
            column_config={
                "G+A/90": st.column_config.TextColumn("G+A/90"),
                "Puan": st.column_config.TextColumn("Puan"),
            },
        )

st.subheader("Maç dökümü")
match_view = df[
    [
        "Tarih",
        "league",
        "home",
        "away",
        "minutes",
        "goals",
        "assists",
        "shots",
        "shots_on_target",
        "xg",
        "rating",
        "source",
    ]
].copy()
match_view["league"] = match_view["league"].fillna("—")
match_view["source"] = match_view["source"].fillna("—")
for col in ("minutes", "goals", "assists", "shots", "shots_on_target"):
    match_view[col] = match_view[col].map(ui.fmt_int)
for col in ("xg", "rating"):
    match_view[col] = match_view[col].map(ui.fmt_num)
st.dataframe(
    match_view.rename(
        columns={
            "league": "Turnuva",
            "home": "Ev",
            "away": "Deplasman",
            "minutes": "Dakika",
            "goals": "Gol",
            "assists": "Asist",
            "shots": "Şut",
            "shots_on_target": "İsabetli",
            "xg": "xG",
            "rating": "Puan",
            "source": "Kaynak",
        }
    ),
    hide_index=True,
    width="stretch",
    column_config={
        "xG": st.column_config.TextColumn("xG"),
        "Puan": st.column_config.TextColumn("Puan"),
    },
)
