"""Oran + kadro toplayici (APScheduler, Windows ve Linux'ta ayni).

- Gunluk is: dunun ve bugunun maclari (2 istek). Bugunun maclari icin baslamadan N dakika once
  tek seferlik is kurulur. Dunun biten Super Lig maclarinin oyuncu istatistikleri cekilir.
- Mac oncesi is: oranlar + resmi 11 (2 istek).
Bilgisayar kapaliyken kacan mac 'odds' tablosunda missing=1 olarak isaretlenir.
"""

import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler

from matchsim import config
from matchsim.db import repo
from matchsim.ingest import backfill, backup, control, espn, free_sources, router, soccerdata_adapter
from matchsim.ingest import fixtures as store
from matchsim.ingest.providers.api_football import ApiFootball
from matchsim.ingest.providers.base import ProviderError, QuotaExceededError

LAST_FREE_JOB = config.DATA_DIR / "son_ucretsiz_guncelleme.json"
LOCK_FILE = config.DATA_DIR / "guncelleme.lock"
log = logging.getLogger("matchsim.collector")
FINISHED = store.FINISHED
_free_job_lock = threading.Lock()
_free_job_state = {
    "running": False,
    "stopping": False,
    "step": "",
    "step_index": 0,
    "step_total": 14,
    "report": None,
    "error": None,
}


@contextmanager
def _process_lock(path: Path | None = None, stale_seconds: int = 1800):
    """Toplayici sureci ile arayuz guncellemesinin SQLite'a ayni anda yazmasini onler."""
    p = path or (config.DATA_DIR / "guncelleme.lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    acquired = False
    for _ in range(2):
        try:
            fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"{os.getpid()}:{int(time.time())}")
            acquired = True
            break
        except FileExistsError:
            try:
                if time.time() - p.stat().st_mtime > stale_seconds:
                    p.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            break
    try:
        yield acquired
    finally:
        if acquired:
            p.unlink(missing_ok=True)


def prematch_job(conn: sqlite3.Connection, api: ApiFootball, fixture_api_id: int) -> None:
    m = conn.execute("SELECT id, kickoff_utc FROM matches WHERE api_id = ?", (fixture_api_id,)).fetchone()
    try:
        n_odds = store.store_odds(conn, m["id"], m["kickoff_utc"], api.odds(fixture_api_id))
        n_xi = store.store_lineups(conn, m["id"], api.lineups(fixture_api_id, cache=False))
        n_out = store.store_unavailable(conn, m["id"], api.injuries(fixture_api_id))
        log.info("mac %s: %s oran, %s oyuncu, %s eksik kaydedildi", fixture_api_id, n_odds, n_xi, n_out)
    except (ProviderError, QuotaExceededError) as e:
        log.warning("mac %s: kayit basarisiz: %s", fixture_api_id, e)


def mark_missed(conn: sqlite3.Connection, match_id: int, kickoff_utc: str) -> None:
    if not conn.execute("SELECT 1 FROM odds WHERE match_id = ?", (match_id,)).fetchone():
        store.store_odds(conn, match_id, kickoff_utc, [])


def daily_job(conn: sqlite3.Connection, api: ApiFootball, scheduler=None) -> dict:
    cfg = config.settings()["collector"]
    comps, stats_comps = set(cfg["competitions"]), set(cfg["stats_competitions"])
    tracked = comps | set(cfg.get("fixture_competitions", []))
    lead = timedelta(minutes=cfg["minutes_before_kickoff"])
    now = datetime.now(UTC)
    report = {"matches": 0, "scheduled": 0, "stats": 0, "missed": 0}
    report["onbellek"] = backfill.from_cache(conn, api, tracked | stats_comps)  # kotasiz
    for day in (now.date() - timedelta(days=1), now.date()):
        try:
            day_fixtures = api.fixtures_on(day.isoformat())
        except (ProviderError, QuotaExceededError) as e:
            log.warning("fikstur alinamadi (%s): %s", day, e)
            continue
        for fx in day_fixtures:
            if fx["league"]["id"] not in tracked:
                continue
            match_id = store.upsert_fixture(conn, fx)
            report["matches"] += 1
            fid, status = fx["fixture"]["id"], fx["fixture"]["status"]["short"]
            kickoff = datetime.fromisoformat(fx["fixture"]["date"]).astimezone(UTC)
            if status in FINISHED:
                mark_missed(conn, match_id, kickoff.isoformat())
                has_stats = conn.execute(
                    "SELECT 1 FROM player_match_stats WHERE match_id = ?"
                    f" AND coalesce(source, '') NOT IN {backup.SQL}",
                    (match_id,),
                ).fetchone()
                if fx["league"]["id"] in stats_comps and not has_stats:
                    try:  # tek istek: ilk 11 + oyuncu istatistigi; toplu indirmeden once gelir (oncelikli)
                        full = api.match(fid)
                        if full:
                            store.store_full(conn, full)
                            report["stats"] += 1
                    except (ProviderError, QuotaExceededError) as e:
                        log.warning("oyuncu istatistigi atlandi: %s", e)
            elif status == "NS" and kickoff > now and fx["league"]["id"] in comps:
                run_at = max(kickoff - lead, now + timedelta(seconds=5))
                if scheduler is not None:
                    scheduler.add_job(
                        prematch_job,
                        "date",
                        run_date=run_at,
                        args=[conn, api, fid],
                        id=f"prematch-{fid}",
                        replace_existing=True,
                        misfire_grace_time=600,
                    )
                report["scheduled"] += 1
            elif kickoff <= now and fx["league"]["id"] in comps:
                mark_missed(conn, match_id, kickoff.isoformat())
                report["missed"] += 1
    for league in cfg.get("backfill_competitions", []):  # kalan kotayla sezonu tamamla
        season = conn.execute("SELECT max(season) FROM matches WHERE competition = ?", (league,)).fetchone()[
            0
        ]
        if season is not None:
            try:
                report[f"backfill_{league}"] = backfill.load_season(conn, api, league, season)["matches"]
            except ProviderError as e:
                log.warning("doldurma %s: %s", league, e)
    for league, season in cfg.get("player_backfill", []):  # kadro katmani icin gecmis oyuncu verisi
        try:
            r = backfill.load_player_stats(conn, api, league, season)
        except (ProviderError, QuotaExceededError) as e:
            log.info("oyuncu verisi doldurma durdu: %s", e)
            break
        if r["matches"]:
            report[f"oyuncu_{league}_{season}"] = r["matches"]
        if not r["complete"]:
            log.info("gunluk is: %s", report)
            return report
    have = {(r[0], r[1]) for r in conn.execute("SELECT DISTINCT competition, season FROM matches")}
    for league in cfg.get("history_leagues", []):  # gecmis sezonlar: kalan toplu kotayla, sirayla
        for season in cfg.get("history_seasons", []):
            if (league, season) in have:
                continue
            try:
                report["history"] = (
                    report.get("history", 0) + backfill.load_season(conn, api, league, season)["matches"]
                )
            except (ProviderError, QuotaExceededError) as e:
                log.info("gecmis doldurma durdu: %s", e)
                log.info("gunluk is: %s", report)
                return report
    log.info("gunluk is: %s", report)
    return report


def precompute_job(conn: sqlite3.Connection) -> dict:
    """Gece: sizintisiz oz-ogrenme (kalibrasyon, kadro, baglam, parametreler) + on hesaplama."""
    from matchsim import service
    from matchsim.eval import self_learn

    try:
        log.info("oz-ogrenme: %s", self_learn.run_all(conn))
        rep = service.precompute(conn)
    except Exception as e:  # toplayiciyi durdurmasin
        log.warning("on hesaplama yapilamadi: %s", e)
        return {}
    log.info("on hesaplama: %s", rep)
    return rep


def _api_football_step(conn: sqlite3.Connection) -> dict:
    """API-Football aciksa ve anahtari varsa dunku/bugunku fikstur, skor ve kadrolari ceker."""
    if not (router.api_football_enabled() and config.env("API_FOOTBALL_KEY")):
        return {}
    return daily_job(conn, router.Routed(conn))


def free_job(conn: sqlite3.Connection) -> dict:
    """Acik kaynaklardan veri guncellemesi: kulup, milli, fikstur, UEFA, API-Football, ESPN, soccerdata."""
    if not _free_job_state["running"]:
        control.reset_stop()
    with _process_lock() as acquired:
        if not acquired:
            return {"stopped": "Başka bir veri güncellemesi zaten çalışıyor; tamamlanması bekleniyor."}
        soccerdata_adapter.reset_browser_batch()
        report = {}
        steps = (
            ("kulup", "Kulüp sonuçları (football-data.co.uk)", free_sources.load_football_data_uk),
            ("milli", "Milli maçlar", free_sources.load_international),
            ("fikstur", "Haftalık fikstür", free_sources.load_fixtures),
            ("api_football", "API-Football (skor, fikstür, kadro)", _api_football_step),
            ("sampiyonlar_ligi", "Şampiyonlar Ligi", free_sources.load_football_data_org),
            ("oranlar", "Oranlar ve fikstür", free_sources.load_odds_api),
            ("uefa_sonuclari", "UEFA sonuçları", free_sources.load_odds_scores),
            ("beyondelo", "beyondELO", free_sources.load_beyondelo),
            ("understat_xg", "Understat xG", soccerdata_adapter.load_understat_xg),
            ("whoscored", "WhoScored kadroları", soccerdata_adapter.load_whoscored),
            ("whoscored_eksik", "WhoScored sakat/cezalı", soccerdata_adapter.load_whoscored_missing),
            ("fbref", "FBref kadroları", soccerdata_adapter.load_fbref),
            ("espn_kadro", "ESPN kadroları", espn.load_lineups),
            ("sofascore", "Sofascore skorları", soccerdata_adapter.load_sofascore),
        )
        for idx, (name, label, fn) in enumerate(steps, 1):
            if control.should_stop():
                report["stopped"] = "Durdurma isteği alındı; tamamlanan adımlar kaydedildi."
                break
            with _free_job_lock:
                _free_job_state.update(step=label, step_index=idx, step_total=len(steps))
            try:
                report[name] = fn(conn)
            except InterruptedError:
                report["stopped"] = f"'{label}' adımında durduruldu; tamamlanan kayıtlar kaydedildi."
                break
            except Exception as e:  # ag hatasi toplayiciyi durdurmasin; bir sonraki gun yeniden denenir
                log.warning("%s sonuclari alinamadi: %s", name, e)
                # requests hatalari adresi (bazi kaynaklarda anahtar) icerir: ekrana yalnizca turu yazilir
                report[name] = "HATA: " + (str(e) if isinstance(e, RuntimeError) else type(e).__name__)
        if not control.should_stop():
            try:
                from matchsim.eval import lineup_calibration

                lc = lineup_calibration.status(conn, run_if_missing=True)
                if lc.get("ready_leagues"):
                    report["kadro_ablasyon"] = {
                        "hazir_lig": len(lc["ready_leagues"]),
                        "etkin": lc["enabled"],
                        "yontem": lc["method"],
                    }
            except Exception as e:
                log.warning("kadro ablasyon kontrolu basarisiz: %s", e)
        LAST_FREE_JOB.parent.mkdir(parents=True, exist_ok=True)
        LAST_FREE_JOB.write_text(
            json.dumps(
                {
                    "utc": datetime.now(UTC).isoformat(timespec="seconds"),
                    "report": report,
                    "eslesmeyen_takimlar": unmatched_teams(report),
                },
                default=str,
            ),
            encoding="utf-8",
        )
        return report


def start_free_job() -> bool:
    """Arka planda ücretsiz kaynak güncellemesini başlat; zaten çalışıyorsa False döndür."""
    with _free_job_lock:
        if _free_job_state["running"]:
            return False
        control.reset_stop()
        _free_job_state.update(
            running=True, stopping=False, step="Başlatılıyor…", step_index=0, report=None, error=None
        )

    def worker() -> None:
        conn = repo.connect()
        try:
            _free_job_state["report"] = free_job(conn)
        except Exception as e:
            _free_job_state["error"] = f"{type(e).__name__}: {e}"
        finally:
            try:
                conn.commit()
            finally:
                conn.close()
                with _free_job_lock:
                    _free_job_state.update(running=False, stopping=False, step="")

    threading.Thread(target=worker, name="manual-free-update", daemon=True).start()
    return True


def stop_free_job() -> None:
    control.request_stop()
    with _free_job_lock:
        if _free_job_state["running"]:
            _free_job_state["stopping"] = True


def free_job_status() -> dict:
    with _free_job_lock:
        return dict(_free_job_state)


def last_report() -> dict | None:
    """Son gunluk ucretsiz guncellemenin raporu: {'utc', 'report'}; hic calismadiysa None."""
    if not LAST_FREE_JOB.exists():
        return None
    try:
        return json.loads(LAST_FREE_JOB.read_text(encoding="utf-8"))
    except ValueError:
        return None


def unmatched_teams(report: dict) -> list[dict[str, str]]:
    """Tum kaynak adimlarindaki eslesmeyen takim adlarini eksiksiz ve tekrarsiz dondurur."""
    seen: set[tuple[str, str]] = set()
    rows: list[dict[str, str]] = []
    for step, r in (report or {}).items():
        if not isinstance(r, dict):
            continue
        for key in ("eslesmeyen_takim", "eslesmeyen"):
            for name in r.get(key) or []:
                pair = (str(step), str(name))
                if pair not in seen:
                    seen.add(pair)
                    rows.append({"kaynak": pair[0], "takim_adi": pair[1]})
    rows.sort(key=lambda x: (x["kaynak"], x["takim_adi"].lower()))
    return rows


def problems(report: dict) -> tuple[list[str], list[str]]:
    """(hatalar, uyarilar): sessiz hata olmasin diye her adimin sorunlari ekranda gosterilir."""
    errors, warnings = [], []
    labels = {
        "eslesmeyen_takim": "eşleşmeyen takım",
        "eslesmeyen": "eşleşmeyen takım",
        "eslesmeyen_oyuncu": "eşleşmeyen oyuncu",
    }
    for step, r in (report or {}).items():
        if isinstance(r, str) and r.startswith("HATA"):
            errors.append(f"{step}: {r.removeprefix('HATA: ')}")
        if not isinstance(r, dict):
            continue
        errors += [f"{step}: {h}" for h in r.get("hatalar") or []]
        if isinstance(r.get("durum"), str):
            errors.append(f"{step}: {r['durum']}")
        for key, label in labels.items():
            names = r.get(key) or []
            if names:
                more = "…" if len(names) > 5 else ""
                warnings.append(f"{step}: {len(names)} {label} ({', '.join(map(str, names[:5]))}{more})")
        warnings += [f"{step}: {n}" for n in r.get("notlar") or []]
    return errors, warnings


def predictions_job(conn: sqlite3.Connection) -> None:
    """Her saat: yaklasan maclarin tahmini guncellenir, baslayanlar kilitlenir (tahmin gunlugu)."""
    from matchsim import service

    try:
        log.info("tahminler: %s", service.refresh_predictions(conn))
    except Exception as e:  # tek bir macin hatasi toplayiciyi durdurmasin
        log.warning("tahmin guncelleme hatasi: %s", e)


def dismiss_unmatched(source: str, team_name: str) -> None:
    """Cozulen eslesmeyen takimi son guncelleme raporundan aninda kaldirir."""
    if not LAST_FREE_JOB.exists():
        return
    try:
        info = json.loads(LAST_FREE_JOB.read_text(encoding="utf-8"))
    except ValueError:
        return
    rem = [
        row
        for row in (info.get("eslesmeyen_takimlar") or [])
        if not (row.get("kaynak") == source and row.get("takim_adi") == team_name)
    ]
    info["eslesmeyen_takimlar"] = rem
    rep = info.get("report") or {}
    step_rep = rep.get(source)
    if isinstance(step_rep, dict):
        for k in ("eslesmeyen", "eslesmeyen_takim"):
            if isinstance(step_rep.get(k), list):
                step_rep[k] = [x for x in step_rep[k] if str(x) != team_name]
    LAST_FREE_JOB.write_text(json.dumps(info, default=str), encoding="utf-8")


def maybe_auto_update() -> bool:
    """Program acikken kullanicinin belirledigi saat araligi dolduysa otomatik veri guncellemesi baslatir."""
    col = config.settings().get("collector") or {}
    if not col.get("auto_update_enabled", True):
        return False
    hours = max(1, int(col.get("auto_update_hours", 6)))
    if free_job_status()["running"]:
        return False
    last = last_report()
    if last and last.get("utc"):
        try:
            dt = datetime.fromisoformat(str(last["utc"]).replace("Z", "+00:00"))
            if datetime.now(UTC) - dt < timedelta(hours=hours):
                return False
        except ValueError:
            pass
    return start_free_job()


def catch_up(conn: sqlite3.Connection, api, sched, state: dict) -> None:
    """Gunluk is bugun API-Football anahtariyla calismadiysa calistirir (anahtar sonradan girildiyse)."""
    today = datetime.now(UTC).date()
    if router.api_football_enabled() and config.env("API_FOOTBALL_KEY") and state.get("day") != today:
        state["day"] = today
        daily_job(conn, api, sched)


def run(conn: sqlite3.Connection) -> None:
    api = router.Routed(conn)  # kota dolarsa / hata olursa siradaki kaynak
    sched = BlockingScheduler(timezone=UTC, executors={"default": ThreadPoolExecutor(1)})
    col = config.settings()["collector"]
    hour = col["daily_fixture_hour_utc"]
    state: dict = {}
    sched.add_job(
        catch_up, "cron", hour=hour, args=[conn, api, sched, state], id="daily", misfire_grace_time=3600
    )
    sched.add_job(catch_up, "cron", minute=20, args=[conn, api, sched, state], id="catch_up")
    if col.get("auto_update_enabled", True):
        every_h = max(1, int(col.get("auto_update_hours", 6)))
        sched.add_job(
            free_job, "interval", hours=every_h, args=[conn], id="free", misfire_grace_time=3600
        )
    sched.add_job(predictions_job, "cron", minute=5, args=[conn], id="predictions", misfire_grace_time=1800)
    sched.add_job(
        precompute_job,
        "cron",
        hour=(hour + 2) % 24,
        args=[conn],
        id="precompute",
        misfire_grace_time=6 * 3600,
    )
    free_job(conn)
    predictions_job(conn)
    if router.api_football_enabled() and config.env("API_FOOTBALL_KEY"):
        catch_up(conn, api, sched, state)  # acilista bugunu hemen kur
    elif router.api_football_enabled():
        daily_job(conn, api, sched)  # anahtarsiz: ucretsiz fikstur kaynaklari
    log.info("toplayici calisiyor (Ctrl+C ile durdur)")
    sched.start()
