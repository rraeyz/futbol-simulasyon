from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from matchsim import config
from matchsim.db import repo

conn = repo.connect()
tz = ZoneInfo(config.settings()["timezone"])
st.title("Veri durumu")

LABELS = {
    "matches": "Maç",
    "teams": "Takım",
    "players": "Oyuncu",
    "lineups": "Kadro satırı",
    "player_match_stats": "Oyuncu istatistiği",
    "odds": "Oran satırı",
    "elo": "Elo kaydı",
}
counts = {label: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t, label in LABELS.items()}
cols = st.columns(len(counts))
for col, (t, n) in zip(cols, counts.items(), strict=True):
    col.metric(t, n)

st.subheader("Toplanan maçlar")
df = pd.read_sql_query(
    """SELECT m.kickoff_utc, l.name AS lig, h.name AS ev, a.name AS deplasman, m.status AS durum,
              coalesce(m.home_goals || '-' || m.away_goals, '–') AS skor,
              (SELECT count(*) FROM odds o WHERE o.match_id = m.id AND o.missing = 0) AS "oran",
              CASE WHEN EXISTS (SELECT 1 FROM odds o WHERE o.match_id = m.id AND o.missing = 1)
                   THEN 'kaçtı' ELSE '' END AS "oran durumu",
              (SELECT count(*) FROM lineups x WHERE x.match_id = m.id AND x.is_starter = 1) AS "ilk 11",
              (SELECT count(*) FROM player_match_stats s WHERE s.match_id = m.id) AS "oyuncu ist."
       FROM matches m JOIN teams h ON h.id = m.home_team_id JOIN teams a ON a.id = m.away_team_id
       LEFT JOIN leagues l ON l.id = m.competition
       WHERE m.season >= (SELECT max(season) FROM matches) ORDER BY m.kickoff_utc DESC LIMIT 200""",
    conn,
)
if df.empty:
    st.info("Henüz maç yok. Toplayıcıyı başlatın: `uv run python -m matchsim collect`")
else:
    df["saat (İstanbul)"] = pd.to_datetime(df.pop("kickoff_utc")).dt.tz_convert(tz).dt.strftime("%d.%m %H:%M")
    st.dataframe(df.set_index("saat (İstanbul)"), width="stretch")
