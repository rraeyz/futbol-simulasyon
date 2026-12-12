"""API-Football v3 (api-sports.io). Ucretsiz plan: 100 istek/gun."""

import json
import time

from matchsim.ingest.providers.base import Provider, ProviderError

BASE = "https://v3.football.api-sports.io"


class ApiFootball(Provider):
    source = "api_football"
    key_env = "API_FOOTBALL_KEY"

    def call(
        self, endpoint: str, params: dict, cache: bool = True, bulk: bool = False, patient: bool = True
    ) -> list:
        """patient=False: ekranda beklenen istek; dakikalik sinirda 61 sn beklemeden hata verir."""
        for attempt in range(3):
            body, _ = self.get(
                f"{BASE}/{endpoint}",
                params,
                cache=cache,
                bulk=bulk,
                key_header="x-apisports-key",
            )
            data = json.loads(body)
            if not data.get("errors"):  # hata govdede, HTTP 200 ile gelir
                return data["response"]
            self._cache_path(f"{BASE}/{endpoint}", params).unlink(missing_ok=True)  # hata onbellege girmez
            if isinstance(data["errors"], dict) and "rateLimit" in data["errors"] and attempt < 2 and patient:
                time.sleep(61)  # dakikalik sinir: bekle, tekrar dene
                continue
            raise ProviderError(f"api_football {endpoint}: {data['errors']}")

    def _key_error(self, content: bytes) -> str | None:
        """Anahtar hatalari HTTP 200 ile govdede gelir ("access" askisi 2026-12-12 olculdu)."""
        try:
            errors = json.loads(content).get("errors")
        except ValueError:
            return None
        if isinstance(errors, dict):
            for field, label in (
                ("access", "hesap askıda"),
                ("token", "geçersiz anahtar"),
                ("requests", "günlük kota doldu"),
            ):
                if field in errors:
                    return label
        return None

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

    def match(
        self, fixture_id: int, cache: bool = True, bulk: bool = False, patient: bool = True
    ) -> dict | None:
        """Tek istekte mac + ilk 11/yedekler + oyuncu istatistigi + olaylar (2026-12-12 yanitla)."""
        res = self.call("fixtures", {"id": fixture_id}, cache=cache, bulk=bulk, patient=patient)
        return res[0] if res else None

    def lineups(self, fixture_id: int, cache: bool = True) -> list:
        return self.call("fixtures/lineups", {"fixture": fixture_id}, cache=cache)

    def player_stats(self, fixture_id: int) -> list:
        return self.call("fixtures/players", {"fixture": fixture_id}, bulk=True)

    def injuries(self, fixture_id: int) -> list:
        """Maca ozel sakat / cezali / suphe listesi (1 istek)."""
        return self.call("injuries", {"fixture": fixture_id}, cache=False)

    def odds(self, fixture_id: int) -> list:
        return self.call("odds", {"fixture": fixture_id}, cache=False)
