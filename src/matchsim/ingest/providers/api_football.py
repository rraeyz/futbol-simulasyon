"""API-Football v3 (api-sports.io). Ucretsiz plan: 100 istek/gun."""

import json

from matchsim.ingest.providers.base import Provider, ProviderError

BASE = "https://v3.football.api-sports.io"


class ApiFootball(Provider):
    source = "api_football"
    key_env = "API_FOOTBALL_KEY"

    def call(self, endpoint: str, params: dict, cache: bool = True, bulk: bool = False) -> list:
        body, _ = self.get(
            f"{BASE}/{endpoint}",
            params,
            headers={"x-apisports-key": self.key or ""},
            cache=cache,
            bulk=bulk,
        )
        data = json.loads(body)
        if data.get("errors"):  # hata govdede, HTTP 200 ile gelir
            self._cache_path(f"{BASE}/{endpoint}", params).unlink(missing_ok=True)
            raise ProviderError(f"api_football {endpoint}: {data['errors']}")
        return data["response"]

    def league(self, league_id: int) -> dict:
        """Lig ve sezonlari; her sezonun 'coverage' alani ucretsiz planda neyin geldigini soyler."""
        res = self.call("leagues", {"id": league_id}, cache=False)
        if not res:
            raise ProviderError(f"api_football: lig {league_id} bulunamadi")
        return res[0]

    def fixtures(self, league: int, season: int) -> list:
        """Bir lig-sezonun tum maclari (tek istek). Ucretsiz plan: 2022-2024 sezonlari."""
        return self.call("fixtures", {"league": league, "season": season}, bulk=True)

    def fixtures_on(self, day: str) -> list:
        """Tum liglerde o gunun maclari (tek istek). Ucretsiz plan: sadece dun/bugun/yarin."""
        return self.call("fixtures", {"date": day}, cache=False)

    def lineups(self, fixture_id: int, cache: bool = True) -> list:
        return self.call("fixtures/lineups", {"fixture": fixture_id}, cache=cache)

    def player_stats(self, fixture_id: int) -> list:
        return self.call("fixtures/players", {"fixture": fixture_id}, bulk=True)

    def odds(self, fixture_id: int) -> list:
        return self.call("odds", {"fixture": fixture_id}, cache=False)
