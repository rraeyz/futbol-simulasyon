"""Hangi veri hangi kaynaktan: siradaki ilk kullanilabilir kaynak; kota dolar ya da hata verirse sonraki.

Kullanilabilir = anahtari girilmis (ucretsizlerde gerekmez) + baglayicisi hazir + bugunku kotasi dolmamis.
Varsayilan sira: daha zengin/guvenilir veren ucretli kaynak once, ucretsiz yedek sonra. Kullanici
Ayarlar'dan sirayi degistirebilir (data/settings.local.yaml -> routing).
Tum baglayicilar API-Football bicimine yakin sozluk dondurur; boylece kaydetme kodu tek.
"""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field

from matchsim import config, keystore
from matchsim.db import repo
from matchsim.ingest import keypool
from matchsim.ingest.providers.api_football import ApiFootball
from matchsim.ingest.providers.base import MissingKeyError, ProviderError, QuotaExceededError

log = logging.getLogger("matchsim.router")


@dataclass(frozen=True)
class Source:
    label: str
    key_env: str | None
    types: tuple[str, ...]
    ready: bool  # baglayici yazildi ve gercek istekle dogrulandi
    note: str = ""
    signup: str = ""
    quota_source: str | None = None
    extra: dict = field(default_factory=dict)


SOURCES = {
    "api_football": Source(
        "API-Football",
        "API_FOOTBALL_KEY",
        ("fixtures", "lineups", "player_stats", "odds", "results"),
        True,
        "Fikstür, resmi 11, oyuncu istatistiği, maç öncesi oranlar. Ücretsiz plan: 100 istek/gün.",
        "https://dashboard.api-football.com",
        "api_football",
    ),
    "football_data_uk": Source(
        "football-data.co.uk",
        None,
        ("results", "closing_odds"),
        True,
        "33 lig: sonuçlar, bazı liglerde xG, kapanış oranları. Ücretsiz, anahtarsız, kotasız.",
    ),
    "intl": Source(
        "Milli maç arşivi (martj42)",
        None,
        ("results",),
        True,
        "1872'den beri tüm milli maçlar. Ücretsiz, anahtarsız.",
    ),
    "sportmonks": Source(
        "Sportmonks",
        "SPORTMONKS_KEY",
        ("fixtures", "lineups", "player_stats", "xg"),
        True,
        "Gerçek maç ve oyuncu xG'si, resmi 11, oyuncu puanı ve 47 lig (API anahtarı gerekli).",
        "https://www.sportmonks.com",
        "sportmonks",
    ),
    "football_data_org": Source(
        "football-data.org",
        "FOOTBALL_DATA_ORG_KEY",
        ("fixtures", "results"),
        True,
        "Ücretsiz anahtar (10 istek/dk): Şampiyonlar Ligi sonuçları ve kalan fikstür günde bir yüklenir.",
        "https://www.football-data.org/client/register",
        "football_data_org",
    ),
    "odds_api": Source(
        "The Odds API",
        "ODDS_API_KEY",
        ("odds",),
        True,
        "Ücretsiz anahtar (aylık 500 kredi): Süper Lig ve UEFA maç öncesi oranları + UEFA fikstürü.",
        "https://the-odds-api.com",
    ),
    "beyondelo": Source(
        "beyondELO",
        "BEYONDELO_KEY",
        ("results",),
        True,
        "Ücretsiz anahtar (100 istek/gün): Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi lig aşaması "
        "sonuçları günde bir yüklenir. Veri: beyondELO (https://beyondelo.com), CC BY 4.0.",
        "https://beyondelo.com/developers",
        "beyondelo",
    ),
    "soccerdata": Source(
        "soccerdata (Understat xG)",
        None,
        ("xg",),
        True,
        "İsteğe bağlı: büyük 5 ligde maç xG'si (Understat), açık kaynak soccerdata kütüphanesiyle. "
        "Programla birlikte kurulur. Yanıt vermezse diğer kaynaklarla devam edilir.",
        "https://github.com/probberechts/soccerdata",
    ),
    "whoscored": Source(
        "WhoScored (soccerdata)",
        None,
        ("lineups", "player_stats"),
        True,
        "İsteğe bağlı: 25 turnuvada (Süper Lig, TFF 1. Lig, büyük ligler, UEFA kupaları, milli) ilk 11, "
        "oyuncu puanı, dakika, gol, şut. Bilgisayarda Chrome ya da Brave gerekir. API-Football verisine "
        "dokunmaz, boş alanlarını doldurur; ESPN ve FBref yedeğinin yerini alır.",
    ),
    "fbref": Source(
        "FBref (soccerdata)",
        None,
        ("lineups", "player_stats", "xg"),
        True,
        "İsteğe bağlı: 25 turnuvada ilk 11, dakika, gol, asist, şut, kart ve varsa oyuncu xG'si. "
        "Bilgisayarda Chrome ya da Brave gerekir. API-Football ve WhoScored kadrosuna dokunmaz, boş "
        "alanlarını (oyuncu xG'si) doldurur; ESPN yedeğinin yerini alır. TFF 1. Lig gibi başka kaynağı "
        "olmayan ligde maçları açar.",
    ),
    "sofascore": Source(
        "Sofascore (soccerdata)",
        None,
        ("results",),
        True,
        "İsteğe bağlı: bitmiş maçların eksik skoru; TFF 1. Lig gibi başka kaynağı olmayan ligde maçları açar "
        "(soccerdata'da Sofascore yalnız fikstür ve skor veriyor).",
    ),
    "espn": Source(
        "ESPN (Süper Lig kadroları)",
        None,
        ("lineups", "player_stats"),
        True,
        "İsteğe bağlı: Süper Lig maçlarının ilk 11'i, yedekleri ve oyuncu istatistiği (gol, asist, şut, "
        "kart, dakika; puan ve xG yok). Anahtarsız. Yalnızca boşlukları doldurur; API-Football verisi "
        "gelirse onun yerini ona bırakır.",
    ),
    "thestatsapi": Source(
        "TheStatsAPI", "THESTATSAPI_KEY", ("results", "player_stats"), False, "Uzun tarihsel veri (ücretli)."
    ),
}

DATA_TYPES = {
    "fixtures": "Fikstür (yaklaşan maçlar)",
    "lineups": "Resmi 11",
    "player_stats": "Oyuncu istatistiği",
    "odds": "Maç öncesi oranlar",
    "results": "Maç sonuçları",
}
DEFAULT_ORDER = {
    "fixtures": ["sportmonks", "api_football", "football_data_org"],
    "lineups": ["sportmonks", "api_football"],
    "player_stats": ["sportmonks", "thestatsapi", "api_football"],
    "odds": ["odds_api", "api_football"],
    "results": ["football_data_uk", "intl", "api_football", "football_data_org", "thestatsapi"],
}


class NoSourceError(ProviderError):
    """Bu veri turu icin kullanilabilir kaynak kalmadi."""


def order(dtype: str) -> list[str]:
    saved = (config.settings().get("routing") or {}).get(dtype) or []
    default = DEFAULT_ORDER[dtype]
    return [s for s in saved if s in default] + [s for s in default if s not in saved]


def api_football_enabled() -> bool:
    """API-Football acik mi (Ayarlar'dan VPN acikken kapatilabilir)."""
    return bool((config.settings().get("api_football") or {}).get("enabled", True))


def status(conn: sqlite3.Connection, name: str) -> tuple[bool, str]:
    """(kullanilabilir_mi, aciklama)."""
    src = SOURCES[name]
    if name == "football_data_uk":
        from matchsim.ingest import free_sources

        if not free_sources.football_data_uk_enabled():
            return False, "kapalı (aşağıdan açılır; VPN ile çalıştırılabilir)"
        return True, "hazır · ücretsiz"
    if name == "api_football" and not api_football_enabled():
        return False, "kapalı (aşağıdan açılır; VPN açıkken kapalı tutun)"
    if name == "sportmonks":
        from matchsim.ingest import sportmonks as sm_mod

        if not sm_mod.enabled():
            return False, "kapalı (aşağıdan açılır; deneme bitince kapatabilirsiniz)"
    if name == "espn":
        from matchsim.ingest import espn

        return (True, "açık · ücretsiz") if espn.enabled() else (False, "kapalı (aşağıdan açılır)")
    if name in ("whoscored", "fbref", "sofascore"):
        from matchsim.ingest import soccerdata_adapter as sda

        if not sda.on(name):
            return False, "kapalı (aşağıdan açılır)"
        return (True, "açık · ücretsiz") if sda.installed() else (False, "açık ama kütüphane yüklenemedi")
    if name == "soccerdata":
        from matchsim.ingest import soccerdata_adapter as sda

        if not sda.enabled():
            return False, "kapalı (aşağıdan açılır)"
        return (True, "açık · ücretsiz") if sda.installed() else (False, "açık ama kütüphane yüklenemedi")
    if src.key_env and not config.env(src.key_env):
        return False, "anahtar yok"
    if not src.ready:
        return False, "anahtar kayıtlı; bağlayıcı ilk gerçek istekle doğrulanınca açılacak"
    if src.quota_source:
        q = config.settings()["quota"].get(src.quota_source, {})
        limit = q.get("daily_limit")
        if q.get("limit_env") and config.env(q["limit_env"]):
            limit = int(config.env(q["limit_env"]))
        used = repo.usage_today(conn, src.quota_source)
        if src.key_env:  # sinir anahtar basina (her hesabin kendi kotasi)
            n, ok = (
                len(keystore.pool(src.key_env)),
                len(keypool.usable(conn, src.quota_source, src.key_env, limit)),
            )
            if not ok:
                return False, f"bugün kullanılabilir anahtar yok ({n} anahtar, {used} istek)"
            return True, f"hazır · {ok}/{n} anahtar · bugün {used} istek (anahtar başına {limit})"
        if limit is not None and used >= limit:
            return False, f"bugünkü kota doldu ({used}/{limit})"
        return True, f"hazır · bugün {used}/{limit} istek"
    return True, "hazır · ücretsiz"


def chain(conn: sqlite3.Connection, dtype: str) -> list[tuple[str, bool, str]]:
    return [(n, *status(conn, n)) for n in order(dtype)]


_FACTORIES: dict[str, Callable] = {"api_football": ApiFootball}


def call(conn: sqlite3.Connection, dtype: str, method: str, *args, **kw):
    """Siradaki kaynaklari dener; kota/hata/eksik baglayicida bir sonrakine gecer."""
    tried = []
    for name, ok, why in chain(conn, dtype):
        if not ok or name not in _FACTORIES:
            tried.append(f"{SOURCES[name].label}: {why}")
            continue
        try:
            return getattr(_FACTORIES[name](conn), method)(*args, **kw)
        except (QuotaExceededError, ProviderError, MissingKeyError, NotImplementedError) as e:
            log.warning("%s %s basarisiz, siradakine geciliyor: %s", name, method, e)
            tried.append(f"{SOURCES[name].label}: {e}")
    raise NoSourceError(f"{DATA_TYPES[dtype]}: kullanılabilir kaynak yok ({'; '.join(tried)})")


class Routed:
    """Toplayicinin kullandigi saglayici: her cagri veri turune gore yonlendirilir."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def fixtures_on(self, day):
        return call(self.conn, "fixtures", "fixtures_on", day)

    def fixtures(self, league, season):
        return call(self.conn, "fixtures", "fixtures", league, season)

    def lineups(self, fid, cache=True):
        return call(self.conn, "lineups", "lineups", fid, cache=cache)

    def player_stats(self, fid):
        return call(self.conn, "player_stats", "player_stats", fid)

    @property
    def raw_dir(self):
        return ApiFootball(self.conn).raw_dir

    def match(self, fid, cache: bool = True, bulk: bool = False, patient: bool = True):
        return call(self.conn, "player_stats", "match", fid, cache=cache, bulk=bulk, patient=patient)

    def injuries(self, fid):
        return call(self.conn, "lineups", "injuries", fid)

    def odds(self, fid):
        return call(self.conn, "odds", "odds", fid)

    def call(self, *args, **kw):
        """Kimlik taramasi API-Football'a ozgu (backfill)."""
        return ApiFootball(self.conn).call(*args, **kw)
