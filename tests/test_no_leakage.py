"""Bir macin tahmininde sadece baslama saatinden onceki veri kullanilir (CLAUDE.md 0.3)."""

from matchsim.features.data_tier import team_tier
from matchsim.ingest import fixtures as store
from tests.conftest import make_fixture


def _season(conn, n, start_day=1):
    for i in range(n):
        store.upsert_fixture(
            conn,
            make_fixture(
                100 + i,
                league=71,
                date=f"2024-05-{start_day + i:02d}T20:00:00+00:00",
                status="FT",
                goals=(1, 1),
                home=(500, "Palmeiras"),
                away=(600 + i, f"Rakip {i}"),
            ),
        )
    return conn.execute("SELECT team_id FROM team_aliases WHERE source_key = '500'").fetchone()[0]


def test_tier_c_fallback_and_m(conn):
    team = _season(conn, 12)
    assert team_tier(conn, team, "2024-06-01T00:00:00+00:00") == (
        "C",
        "ClubElo puanı yok; kendi liginin 12 maç sonucu",
    )
    assert team_tier(conn, team, "2024-05-01T00:00:00+00:00")[0] == "M"


def test_future_results_not_used(conn):
    team = _season(conn, 12)
    # 10. mactan once: sadece 9 mac biliniyor -> C olamaz
    assert team_tier(conn, team, "2024-05-10T00:00:00+00:00")[0] == "M"


def test_future_elo_not_used(conn):
    team = _season(conn, 1)
    conn.execute(
        "INSERT INTO elo (team_id, date, elo, source) VALUES (?, '2024-07-01', 1500, 'clubelo')", (team,)
    )
    assert team_tier(conn, team, "2024-06-01T00:00:00+00:00")[0] == "M"
    assert team_tier(conn, team, "2024-08-01T00:00:00+00:00") == ("C", "Elo modu (ClubElo)")
