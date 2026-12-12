import json
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from matchsim import config, service
from matchsim.db import repo
from matchsim.eval import odds_freshness
from matchsim.ingest import scheduler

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

SOURCES = {
    "football_data_uk": "Kulüp ligleri (football-data.co.uk)",
    "intl": "Milli maçlar (martj42 arşivi)",
    "football_data_org": "Avrupa kupaları (football-data.org)",
    "odds_api": "Fikstür ve oranlar (The Odds API)",
    "beyondelo": "Avrupa kupaları (beyondELO, CC BY 4.0)",
    "api_football": "API-Football",
}
st.subheader("Kaynak başına maç")
by_source = dict(conn.execute("SELECT coalesce(source, '?'), count(*) FROM matches GROUP BY 1").fetchall())
st.dataframe(
    pd.DataFrame(
        [{"Kaynak": label, "Maç": by_source.get(key, 0)} for key, label in SOURCES.items()]
    ).set_index("Kaynak"),
    width="content",
)
if not by_source.get("football_data_uk"):
    st.warning(
        "Kulüp ligi sonuçları yok: takım güçleri ve sezon simülasyonu bu veriyle çalışır. Bilgisayarınızdan "
        "football-data.co.uk sitesine ulaşılamıyor olabilir; aşağıdaki son güncelleme raporuna bakın."
    )
last = scheduler.LAST_FREE_JOB
if last.exists():
    info = json.loads(last.read_text(encoding="utf-8"))
    when = pd.Timestamp(info["utc"]).tz_convert(tz).strftime("%d.%m.%Y %H:%M")
    st.subheader(f"Son ücretsiz veri güncellemesi · {when}")
    errors, warnings = scheduler.problems(info["report"])
    for e in errors:
        st.error(e)
    if warnings:
        with st.expander(f"Uyarılar ve notlar ({len(warnings)})"):
            for w in warnings:
                st.caption(w)
    failed = {e.split(":")[0] for e in errors}
    for step, result in info["report"].items():
        if step in failed or (isinstance(result, str) and result.startswith("HATA")):
            continue
        n = sum(v for v in result.values() if isinstance(v, int)) if isinstance(result, dict) else result
        st.caption(f"✅ {step}: {n} yeni kayıt" if result else f"⚪ {step}: kapalı ya da yeni veri yok")

st.subheader("Tahmin günlüğü (son 14 gün)")
health = service.prediction_log_health(conn)
if not health["days"]:
    st.caption("Son 14 günde başlamış maç yok.")
else:
    msg = (
        f"Başlamadan önce kilitlenmiş tahmini olan maç oranı: %{health['coverage'] * 100:.0f}. "
        f"Günlük {health['span_days']} gündür tutuluyor."
    )
    if health["passed"]:
        st.success(msg + " Faz 3 kapısı: 2 hafta kesintisiz.")
    else:
        gaps = ", ".join(pd.Timestamp(d).strftime("%d.%m") for d in health["gap_days"][-7:])
        st.info(msg + (f" Tahminsiz günler: {gaps} (program kapalıydı olabilir)." if gaps else ""))
    st.bar_chart(
        pd.DataFrame(health["days"], columns=["gün", "maç", "tahminli"]).set_index("gün"),
        stack=False,
    )

st.subheader("Oran tazeliği (API-Football)")
fresh = odds_freshness.measure(conn)
if not fresh["n"]:
    st.caption(
        "Henüz ölçüm yok: toplayıcı maçtan 45 dakika önce API-Football oranını kaydettikçe, oranın kaynakta "
        "ne kadar önce güncellendiği buradan ölçülür."
    )
else:
    txt = (
        f"{fresh['n']} kayıtta oranın yaşı: ortanca {fresh['age_median']:.0f} dk, "
        f"%90'ı {fresh['age_p90']:.0f} dk'dan genç."
    )
    if fresh.get("interval_median") is not None:
        txt += (
            f" Güncellemeler arası ortanca {fresh['interval_median']:.0f} dk ({fresh['n_interval']} aralık)."
        )
    st.caption(txt + " Yaş büyükse kaydedilen değer 'son mevcut oran'dır, gerçek kapanış değil.")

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
    st.info(
        "Henüz maç yok. Program açıkken veriler kendiliğinden indirilir; hemen başlatmak için "
        "Ayarlar → Veri kaynakları → 'Ücretsiz kaynaklardan verileri şimdi güncelle'."
    )
else:
    df["saat (İstanbul)"] = pd.to_datetime(df.pop("kickoff_utc")).dt.tz_convert(tz).dt.strftime("%d.%m %H:%M")
    st.dataframe(df.set_index("saat (İstanbul)"), width="stretch")
