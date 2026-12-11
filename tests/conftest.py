import pytest

from matchsim.db import repo


@pytest.fixture
def conn(tmp_path):
    c = repo.connect(tmp_path / "test.sqlite")
    yield c
    c.close()


def make_fixture(
    fid=1,
    league=203,
    season=2026,
    date="2026-12-11T17:00:00+00:00",
    status="NS",
    home=(10, "Fenerbahçe"),
    away=(20, "Galatasaray"),
    goals=(None, None),
):
    """API-Football /fixtures yanit ogesiyle ayni yapida, elle yazilmis ornek."""
    return {
        "fixture": {"id": fid, "date": date, "status": {"short": status}},
        "league": {
            "id": league,
            "name": "Süper Lig",
            "country": "Turkey",
            "season": season,
            "round": "Regular Season - 15",
        },
        "teams": {"home": {"id": home[0], "name": home[1]}, "away": {"id": away[0], "name": away[1]}},
        "goals": {"home": goals[0], "away": goals[1]},
    }
