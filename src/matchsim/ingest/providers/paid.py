"""Istege bagli kaynaklar (CLAUDE.md 3.1). Sadece iskelet: anahtar girilince, gercek API
davranisi dokumandan/kucuk istekle dogrulanarak doldurulur. Anahtar yoksa testleri atlanir."""

from matchsim.ingest.providers.base import Provider


class FootballDataOrg(Provider):
    source = "football_data_org"
    key_env = "FOOTBALL_DATA_ORG_KEY"
    test_url = "https://api.football-data.org/v4/competitions/PL"
    auth_header = "X-Auth-Token"


class Sportmonks(Provider):
    source = "sportmonks"
    key_env = "SPORTMONKS_KEY"


class TheStatsApi(Provider):
    source = "thestatsapi"
    key_env = "THESTATSAPI_KEY"


class OddsApi(Provider):
    source = "odds_api"
    key_env = "ODDS_API_KEY"


ALL = [FootballDataOrg, Sportmonks, TheStatsApi, OddsApi]
