"""Ortak saglayici arayuzu: onbellekli GET, kota sayaci, anahtar kontrolu."""

import hashlib
import json
import logging
import sqlite3
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from matchsim import config
from matchsim.db import repo

log = logging.getLogger("matchsim.provider")


class ProviderError(RuntimeError):
    """Kaynak hata dondu (HTTP veya govdedeki hata alani)."""


class MissingKeyError(ProviderError):
    """Saglayicinin anahtari .env'de yok."""


class QuotaExceededError(ProviderError):
    """Gunluk kota siniri doldu."""


class Provider:
    """Her kaynak bu sinifi genisletir. Desteklemedigi veri turunde NotImplementedError verir."""

    source: str = ""
    key_env: str | None = None
    timeout = 30
    _last_request: dict[str, float] = {}  # kaynak -> son istek zamani (dakikalik sinir icin)
    _lock = threading.Lock()

    def __init__(self, conn: sqlite3.Connection, raw_dir: Path | None = None):
        self.conn = conn
        self.raw_dir = (raw_dir or config.RAW_DIR) / self.source

    # --- ortak veri turleri -------------------------------------------------
    def fixtures(self, **kw):
        raise NotImplementedError

    def lineups(self, fixture_id):
        raise NotImplementedError

    def player_stats(self, fixture_id):
        raise NotImplementedError

    def odds(self, fixture_id):
        raise NotImplementedError

    def elo(self, **kw):
        raise NotImplementedError

    # --- yardimcilar --------------------------------------------------------
    @property
    def key(self) -> str | None:
        return config.env(self.key_env) if self.key_env else None

    def has_key(self) -> bool:
        return self.key_env is None or self.key is not None

    def quota(self) -> dict:
        q = dict(config.settings()["quota"].get(self.source, {}))
        if q.get("limit_env") and config.env(q["limit_env"]):
            q["daily_limit"] = int(config.env(q["limit_env"]))
        return q

    def used_today(self) -> int:
        return repo.usage_today(self.conn, self.source)

    def _check_quota(self, bulk: bool) -> None:
        q, used = self.quota(), self.used_today()
        limit = q.get("daily_limit")
        if limit is not None and used >= limit:
            raise QuotaExceededError(f"{self.source}: gunluk sinir doldu ({used}/{limit})")
        stop = q.get("bulk_stop_at")
        if bulk and stop is not None and used >= stop:
            raise QuotaExceededError(f"{self.source}: toplu indirme durdu ({used}/{stop})")

    def _throttle(self) -> None:
        per_minute = self.quota().get("per_minute")
        if not per_minute:
            return
        with Provider._lock:
            wait = Provider._last_request.get(self.source, 0) + 60 / per_minute - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            Provider._last_request[self.source] = time.monotonic()

    def _cache_path(self, url: str, params: dict | None) -> Path:
        ident = url + "?" + json.dumps(params or {}, sort_keys=True)
        return self.raw_dir / f"{hashlib.sha256(ident.encode()).hexdigest()[:24]}.json"

    def _key_error(self, content: bytes) -> str | None:
        """Kaynak anahtar hatasini HTTP 200 govdesinde donduruyorsa aciklamasi (alt sinif doldurur)."""
        return None

    def get(
        self,
        url: str,
        params: dict | None = None,
        headers: dict | None = None,
        cache: bool = True,
        bulk: bool = False,
        key_header: str | None = None,
    ) -> tuple[bytes, bool]:
        """(govde, onbellekten_mi) dondurur. cache=False: degisken veri (oran, gunun fikstur).

        key_header verilirse anahtar havuzu sirayla denenir: 401/403/429, govdedeki anahtar hatasi ya da
        baglanti hatasinda siradaki anahtara gecilir (keypool).
        """
        from matchsim.ingest import keypool

        path = self._cache_path(url, params)
        if cache and path.exists():
            return path.read_bytes(), True
        if not self.has_key():
            raise MissingKeyError(f"{self.source}: {self.key_env} tanimli degil")
        if self.key_env and key_header:
            q = self.quota()
            keys = keypool.usable(
                self.conn,
                self.source,
                self.key_env,
                q.get("daily_limit"),
                q.get("bulk_stop_at") if bulk else None,
            )
            if not keys:
                raise QuotaExceededError(f"{self.source}: kullanılabilir anahtar kalmadı (sınır/hata)")
        else:
            self._check_quota(bulk)
            keys = [None]
        errors = []
        for key in keys:
            self.conn.commit()  # yazma kilidi hiz siniri ve ag beklenirken tutulmasin
            self._throttle()
            h = {**(headers or {}), **({key_header: key} if key else {})}
            try:
                resp = requests.get(url, params=params, headers=h, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                if key is None:
                    raise
                log.warning("%s: baglanti hatasi (%s), siradaki anahtar", self.source, type(e).__name__)
                errors.append(type(e).__name__)
                continue
            repo.add_usage(self.conn, self.source)
            if key:
                repo.add_usage(self.conn, keypool.counter(self.source, key))
            bad = keypool.HTTP_FAIL.get(resp.status_code) or (
                self._key_error(resp.content) if resp.status_code == 200 else None
            )
            if key and bad:
                keypool.mark(self.conn, self.source, key, bad)
                errors.append(bad)
                continue
            if resp.status_code != 200:
                raise ProviderError(f"{self.source}: HTTP {resp.status_code} {url}")
            self.raw_dir.mkdir(parents=True, exist_ok=True)
            if cache:
                path.write_bytes(resp.content)
            else:  # anlik goruntuyu zaman damgasiyla sakla, yeniden kullanma
                stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
                path.with_name(f"{path.stem}_{stamp}.json").write_bytes(resp.content)
            return resp.content, False
        raise ProviderError(f"{self.source}: bütün anahtarlar başarısız ({'; '.join(errors)})")
