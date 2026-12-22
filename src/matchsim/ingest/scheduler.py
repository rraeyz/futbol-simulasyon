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
STATUS_FILE = config.DATA_DIR / "guncelleme_durum.json"
CHECKPOINT_FILE = config.DATA_DIR / "kaynak_durum.json"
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
    "logs": [],
}
# Yakin zamanda basariyla cekilen agir arsiv kaynaklarini tekrar okumamak icin bekleme sureleri (saniye)
_SKIP_COOLDOWN = {
    "milli": 6 * 3600,
    "kulup": 20 * 60,
    "fikstur": 20 * 60,
    "sampiyonlar_ligi": 30 * 60,
    "beyondelo": 30 * 60,
}


def _status_path() -> Path:
    return config.DATA_DIR / "guncelleme_durum.json"


def _checkpoint_path() -> Path:
    return config.DATA_DIR / "kaynak_durum.json"


def _load_checkpoints() -> dict:
    p = _checkpoint_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_checkpoints(data: dict) -> None:
    p = _checkpoint_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _source_signature(name: str) -> str:
    cfg = config.settings()
    if name in ("kulup", "fikstur"):
        return json.dumps(cfg.get("free_sources") or {}, sort_keys=True)
    if name == "espn_kadro":
        return json.dumps(cfg.get("espn") or {}, sort_keys=True)
    if name == "sportmonks":
        return json.dumps(cfg.get("sportmonks") or {}, sort_keys=True)
    if name in ("understat_xg", "whoscored", "whoscored_eksik", "fbref", "sofascore"):
        return json.dumps(cfg.get("soccerdata") or {}, sort_keys=True)
    return "default"


def _should_skip_recent(name: str, checkpoints: dict, force_full: bool) -> bool:
    if force_full or name not in _SKIP_COOLDOWN:
        return False
    rec = checkpoints.get(name)
    if not isinstance(rec, dict):
        return False
    if rec.get("sig") != _source_signature(name):
        return False
    try:
        dt = datetime.fromisoformat(str(rec.get("utc", "")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (datetime.now(UTC) - dt).total_seconds() < _SKIP_COOLDOWN[name]


def _write_shared_status(
    *,
    running: bool,
    step: str = "",
    step_index: int = 0,
    step_total: int = 14,
    stopping: bool = False,
    logs: list[str] | None = None,
) -> None:
    p = _status_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "updated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "running": bool(running),
        "stopping": bool(stopping),
        "step": step,
        "step_index": int(step_index),
        "step_total": int(step_total),
        "logs": list(logs or [])[-150:],
    }
    try:
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _append_log(line: str) -> list[str]:
    ts = datetime.now().strftime("%H:%M:%S")
    entry = f"[{ts}] {line}"
    with _free_job_lock:
        logs = list(_free_job_state.get("logs") or [])
        logs.append(entry)
        logs = logs[-150:]
        _free_job_state["logs"] = logs
        return list(logs)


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
    if not m or m["kickoff_utc"] <= datetime.now(UTC).isoformat():
        return
    tasks = {
        "kadro": lambda: store.store_lineups(conn, m["id"], api.lineups(fixture_api_id, cache=False)),
        "oran": lambda: store.store_odds(conn, m["id"], m["kickoff_utc"], api.odds(fixture_api_id)),
        "eksikler": lambda: store.store_unavailable(conn, m["id"], api.injuries(fixture_api_id)),
    }
    for label, fn in tasks.items():
        try:
            log.info("maç %s %s: %s", fixture_api_id, label, fn())
        except (ProviderError, QuotaExceededError) as exc:
            log.warning("maç %s %s alınamadı: %s", fixture_api_id, label, type(exc).__name__)
    from matchsim import service

    service.refresh_predictions(conn, match_id=m["id"])


def squad_history():
    try:
        data = json.loads((config.DATA_DIR / "kadro_kontrolleri.json").read_text(encoding="utf8"))
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def squads_enabled():
    col = config.settings()["collector"]
    return bool(col.get("auto_squads_enabled", col.get("auto_update_enabled", True)))


def poll_squads():
    """Uzun veri aktarımlarının arkasında beklemeden, ayrı bağlantıyla kontrol et."""
    from contextlib import closing

    from matchsim.eval.journal import atomic_json

    if not squads_enabled():
        return

    now = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        with closing(repo.connect()) as conn:
            result = check_squads(conn)
    except Exception as exc:
        result = {"Durum": "Kontrol hatası · " + type(exc).__name__}
        log.warning("Kadro kontrolü tamamlanamadı (%s)", type(exc).__name__)
    atomic_json(config.DATA_DIR / "kadro_kontrolleri.json", [{"UTC": now, **result}, *squad_history()[:191]])


def check_squads(conn):
    from matchsim import service
    from matchsim.ingest import sportmonks

    now = datetime.now(UTC)
    end = now + timedelta(minutes=75)
    targets = conn.execute(
        """
        SELECT id,competition,kickoff_utc,
        (SELECT count(*) FROM prematch_xi x WHERE x.match_id=m.id
         AND x.team_id IN (m.home_team_id,m.away_team_id) AND x.observed<m.kickoff_utc) ready
        FROM matches m WHERE coalesce(status,'NS')='NS' AND home_goals IS NULL
        AND home_team_id<>away_team_id AND kickoff_utc>? AND kickoff_utc<=?
        """,
        (now.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")),
    ).fetchall()
    waiting = [m for m in targets if m["ready"] < 2]
    result = {"Maç": len(targets), "Bekleyen": len(waiting)}
    if not waiting:
        return result | {"Durum": "Tamamlandı" if targets else "75 dakika içinde maç yok"}
    if not sportmonks.enabled() or not config.env("SPORTMONKS_KEY"):
        return result | {"Durum": "Sportmonks kapalı veya anahtar yok"}
    comps = {m["competition"] for m in waiting}
    leagues = [lid for lid in sportmonks.configured_leagues() if sportmonks.LEAGUES[lid][0] in comps]
    if not leagues:
        return result | {"Durum": "Seçili liglerde maç yok"}
    report = sportmonks.load(conn, leagues=leagues, start_date=now.date(), end_date=end.date()) or {}
    added = 0
    for m in waiting:
        count = conn.execute(
            "SELECT count(*) FROM prematch_xi x JOIN matches m ON m.id=x.match_id "
            "WHERE m.id=? AND x.team_id IN (m.home_team_id,m.away_team_id) AND x.observed<m.kickoff_utc",
            (m["id"],),
        ).fetchone()[0]
        if count > m["ready"]:
            added += count - m["ready"]
        if count:
            service.refresh_predictions(conn, match_id=m["id"])
    return result | {
        "Durum": "İstek hatası"
        if report.get("request_errors")
        else "Yeni kadro alındı"
        if added
        else "Yeni doğrulanmış 11 yok",
        "Lig": len(leagues),
        "İstek": report.get("istek", 0),
        "Yeni 11": added,
        "Onaylı fikstür": report.get("confirmed_fixtures", 0),
    }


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


def free_job(conn: sqlite3.Connection, force_full: bool = False) -> dict:
    """Acik kaynaklardan veri guncellemesi: kulup, milli, fikstur, UEFA, API-Football, ESPN, soccerdata."""
    if not _free_job_state["running"]:
        control.reset_stop()
    with _process_lock() as acquired:
        if not acquired:
            return {"stopped": "Başka bir veri güncellemesi zaten çalışıyor; tamamlanması bekleniyor."}
        soccerdata_adapter.reset_browser_batch()
        checkpoints = _load_checkpoints()
        report = {}
        with _free_job_lock:
            _free_job_state["logs"] = []
        logs = _append_log(
            "Veri güncellemesi başladı" + (" (tam yeniden tarama)" if force_full else " (artımlı hızlı mod)")
        )
        from matchsim.ingest import sportmonks

        sd_cfg = config.settings().get("soccerdata") or {}
        fdu_on = free_sources.football_data_uk_enabled
        all_steps = (
            ("kulup", "Kulüp sonuçları (football-data.co.uk)", free_sources.load_football_data_uk, fdu_on),
            ("milli", "Milli maçlar", free_sources.load_international, lambda: True),
            ("fikstur", "Haftalık fikstür", free_sources.load_fixtures, fdu_on),
            (
                "sportmonks",
                "Sportmonks (skor, xG, kadro)",
                sportmonks.load,
                lambda: sportmonks.enabled() and bool(config.env("SPORTMONKS_KEY")),
            ),
            (
                "api_football",
                "API-Football (skor, fikstür, kadro)",
                _api_football_step,
                lambda: router.api_football_enabled() and bool(config.env("API_FOOTBALL_KEY")),
            ),
            (
                "sampiyonlar_ligi",
                "Şampiyonlar Ligi",
                free_sources.load_football_data_org,
                lambda: bool(config.env("FOOTBALL_DATA_ORG_KEY")),
            ),
            (
                "oranlar",
                "Oranlar ve fikstür",
                free_sources.load_odds_api,
                lambda: bool(config.env("ODDS_API_KEY")),
            ),
            (
                "uefa_sonuclari",
                "UEFA sonuçları",
                free_sources.load_odds_scores,
                lambda: bool(config.env("ODDS_API_KEY")),
            ),
            (
                "beyondelo",
                "beyondELO",
                free_sources.load_beyondelo,
                lambda: bool(config.env("BEYONDELO_KEY")),
            ),
            (
                "understat_xg",
                "Understat xG",
                soccerdata_adapter.load_understat_xg,
                lambda: bool(sd_cfg.get("enabled")),
            ),
            (
                "whoscored",
                "WhoScored kadroları",
                soccerdata_adapter.load_whoscored,
                lambda: bool(sd_cfg.get("whoscored")),
            ),
            (
                "whoscored_eksik",
                "WhoScored sakat/cezalı",
                soccerdata_adapter.load_whoscored_missing,
                lambda: bool(sd_cfg.get("whoscored")),
            ),
            (
                "fbref",
                "FBref kadroları",
                soccerdata_adapter.load_fbref,
                lambda: bool(sd_cfg.get("fbref")),
            ),
            ("espn_kadro", "ESPN kadroları", espn.load_lineups, espn.enabled),
            (
                "sofascore",
                "Sofascore skorları",
                soccerdata_adapter.load_sofascore,
                lambda: bool(sd_cfg.get("sofascore")),
            ),
        )
        steps = [(name, label, fn) for name, label, fn, is_on in all_steps if is_on()]
        skipped_off = [label for _, label, _, is_on in all_steps if not is_on()]
        if skipped_off:
            tail = "…" if len(skipped_off) > 6 else ""
            logs = _append_log(
                f"ℹ️ Kapalı kaynaklar atlandı ({len(skipped_off)}): {', '.join(skipped_off[:6])}{tail}"
            )
        _write_shared_status(
            running=True, step="Başlatılıyor…", step_index=0, step_total=len(steps), logs=logs
        )
        try:
            for idx, (name, label, fn) in enumerate(steps, 1):
                if control.should_stop():
                    report["stopped"] = "Durdurma isteği alındı; tamamlanan adımlar kaydedildi."
                    logs = _append_log("⏹️ Durdurma isteğiyle işlem kesildi; tamamlananlar kaydedildi.")
                    break
                with _free_job_lock:
                    _free_job_state.update(step=label, step_index=idx, step_total=len(steps))
                if _should_skip_recent(name, checkpoints, force_full):
                    report[name] = {}
                    logs = _append_log(f"⏭️ {label}: kısa süre önce güncellendi, atlandı.")
                    _write_shared_status(
                        running=True, step=label, step_index=idx, step_total=len(steps), logs=logs
                    )
                    continue
                logs = _append_log(f"▶ ({idx}/{len(steps)}) {label}…")
                _write_shared_status(
                    running=True, step=label, step_index=idx, step_total=len(steps), logs=logs
                )
                t0 = time.monotonic()
                try:
                    res_step = fn(conn)
                    report[name] = res_step
                    dt_s = time.monotonic() - t0
                    checkpoints[name] = {
                        "utc": datetime.now(UTC).isoformat(timespec="seconds"),
                        "sig": _source_signature(name),
                    }
                    summary = (
                        ", ".join(f"{k}={v}" for k, v in res_step.items() if isinstance(v, int) and v > 0)
                        if isinstance(res_step, dict)
                        else str(res_step)
                    )
                    logs = _append_log(
                        f"✅ {label} ({dt_s:.1f} sn)" + (f": {summary}" if summary else ": yeni kayıt yok")
                    )
                except InterruptedError:
                    report["stopped"] = f"'{label}' adımında durduruldu; tamamlanan kayıtlar kaydedildi."
                    logs = _append_log(f"⏹️ '{label}' adımında durduruldu.")
                    break
                except Exception as e:  # ag hatasi toplayiciyi durdurmasin; bir sonraki gun yeniden denenir
                    log.warning("%s sonuclari alinamadi: %s", name, e)
                    # requests hatalari adresi (bazi kaynaklarda anahtar) icerir: ekrana yalnizca turu yazilir
                    err_txt = str(e) if isinstance(e, RuntimeError) else type(e).__name__
                    report[name] = "HATA: " + err_txt
                    logs = _append_log(f"⚠️ {label} hatası: {err_txt}")
                _write_shared_status(
                    running=True, step=label, step_index=idx, step_total=len(steps), logs=logs
                )
            _save_checkpoints(checkpoints)
            added_players = any(
                isinstance(v, dict) and (v.get("kadro", 0) > 0 or v.get("yeni_oyuncu", 0) > 0)
                for v in report.values()
            )
            if not control.should_stop():
                if added_players:
                    try:
                        from matchsim.db import aliases as db_aliases

                        logs = _append_log("▶ Son kontrol: oyuncu eşleştirme…")
                        _write_shared_status(
                            running=True,
                            step="Son kontrol: oyuncu eşleştirme…",
                            step_index=len(steps),
                            step_total=len(steps),
                            logs=logs,
                        )
                        rep_pl = db_aliases.repair_duplicate_players(conn)
                        if rep_pl.get("merged_players") or rep_pl.get("filled_positions"):
                            report["oyuncu_birlestirme"] = rep_pl
                            logs = _append_log(
                                f"🧩 Oyuncu eşleştirme: {rep_pl['merged_players']} ikiz birleştirildi, "
                                f"{rep_pl['filled_positions']} mevki tamamlandı."
                            )
                    except Exception as e:
                        log.warning("oyuncu birlestirme kontrolu basarisiz: %s", e)
                try:
                    from matchsim.eval import lineup_calibration

                    # Agir kalibrasyon veri guncellemesini 3-4 dk bloklamasin: yalnizca mevcut durumu oku
                    lc = lineup_calibration.status(conn, run_if_missing=False)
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
            logs = _append_log("🏁 Veri güncellemesi tamamlandı.")
            return report
        finally:
            _write_shared_status(
                running=False, step="", step_index=len(steps), step_total=len(steps), logs=logs
            )


def start_free_job(force_full: bool = False) -> bool:
    """Arka planda ücretsiz kaynak güncellemesini başlat; zaten çalışıyorsa False döndür."""
    with _free_job_lock:
        if _free_job_state["running"]:
            return False
        control.reset_stop()
        _free_job_state.update(
            running=True,
            stopping=False,
            step="Başlatılıyor…",
            step_index=0,
            report=None,
            error=None,
            logs=[],
        )

    def worker() -> None:
        conn = repo.connect()
        try:
            _free_job_state["report"] = free_job(conn, force_full=force_full)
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
        st_local = dict(_free_job_state)
    if st_local["running"]:
        return st_local
    # Baska bir surecte (ornegin arka plan toplayici) calisan guncellemeyi de gorunur kil
    p = _status_path()
    lock_p = config.DATA_DIR / "guncelleme.lock"
    if p.exists():
        try:
            shared = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            shared = {}
        if shared.get("logs") and not st_local.get("logs"):
            st_local["logs"] = list(shared["logs"])
        if shared.get("running") and lock_p.exists():
            try:
                dt = datetime.fromisoformat(str(shared.get("updated_utc", "")).replace("Z", "+00:00"))
                if (datetime.now(UTC) - dt).total_seconds() < 1800:
                    st_local.update(
                        running=True,
                        stopping=bool(shared.get("stopping")),
                        step=str(shared.get("step") or "Arka plan güncellemesi çalışıyor…"),
                        step_index=int(shared.get("step_index") or 0),
                        step_total=int(shared.get("step_total") or 14),
                        external=True,
                        logs=list(shared.get("logs") or []),
                    )
            except ValueError:
                pass
    return st_local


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


_auto_learn_lock = threading.Lock()
_auto_learn_running = False


def maybe_auto_learn(interval_hours: int = 24) -> bool:
    """Bilgisayar gece kapali kaldiysa bile gunduz acilista son oz-ogrenme 24 saatten eskiyse calistirir."""
    global _auto_learn_running
    from matchsim.eval import self_learn

    with _auto_learn_lock:
        if _auto_learn_running:
            return False
        rep = self_learn.last_report()
        if rep and rep.get("date_utc"):
            try:
                dt = datetime.fromisoformat(str(rep["date_utc"]).replace("Z", "+00:00"))
                if datetime.now(UTC) - dt < timedelta(hours=max(1, int(interval_hours))):
                    return False
            except ValueError:
                pass
        _auto_learn_running = True

    def _worker() -> None:
        global _auto_learn_running
        conn = repo.connect()
        try:
            self_learn.run_all(conn)
        except Exception as e:
            log.warning("otomatik oz-ogrenme hatasi: %s", e)
        finally:
            conn.close()
            with _auto_learn_lock:
                _auto_learn_running = False

    threading.Thread(target=_worker, name="auto-self-learn", daemon=True).start()
    return True


def catch_up(conn: sqlite3.Connection, api, sched, state: dict) -> None:
    """Gunluk is bugun API-Football anahtariyla calismadiysa calistirir (anahtar sonradan girildiyse)."""
    today = datetime.now(UTC).date()
    if router.api_football_enabled() and config.env("API_FOOTBALL_KEY") and state.get("day") != today:
        state["day"] = today
        daily_job(conn, api, sched)


def weekly_backup():
    from matchsim.db import snapshots

    if config.settings().get("app", {}).get("weekly_backup", False):
        try:
            snapshots.save(config.DB_PATH, automatic=True)
        except (OSError, sqlite3.Error) as exc:
            log.warning("Yedekleme başarısız: %s", exc)


def run(conn: sqlite3.Connection) -> None:
    api = router.Routed(conn)  # kota dolarsa / hata olursa siradaki kaynak
    sched = BlockingScheduler(
        timezone=UTC, executors={"default": ThreadPoolExecutor(1), "squads": ThreadPoolExecutor(1)}
    )
    sched.add_job(
        weekly_backup,
        "interval",
        days=1,
        id="backup",
        next_run_time=datetime.now(UTC),
        misfire_grace_time=None,
    )
    col = config.settings()["collector"]
    hour = col["daily_fixture_hour_utc"]
    state: dict = {}
    sched.add_job(
        catch_up, "cron", hour=hour, args=[conn, api, sched, state], id="daily", misfire_grace_time=3600
    )
    sched.add_job(catch_up, "cron", minute=20, args=[conn, api, sched, state], id="catch_up")
    sched.add_job(
        poll_squads,
        "interval",
        minutes=15,
        executor="squads",
        id="squads",
        next_run_time=datetime.now(UTC) + timedelta(seconds=30),
        coalesce=True,
        misfire_grace_time=300,
    )
    if col.get("auto_update_enabled", True):
        every_h = max(1, int(col.get("auto_update_hours", 6)))
        sched.add_job(free_job, "interval", hours=every_h, args=[conn], id="free", misfire_grace_time=3600)
    sched.add_job(predictions_job, "cron", minute=5, args=[conn], id="predictions", misfire_grace_time=1800)
    sched.add_job(
        precompute_job,
        "cron",
        hour=(hour + 2) % 24,
        args=[conn],
        id="precompute",
        misfire_grace_time=6 * 3600,
    )

    def startup():
        free_job(conn)
        predictions_job(conn)
        if router.api_football_enabled() and config.env("API_FOOTBALL_KEY"):
            catch_up(conn, api, sched, state)
        elif router.api_football_enabled():
            daily_job(conn, api, sched)

    sched.add_job(startup, "date", run_date=datetime.now(UTC), id="startup", misfire_grace_time=None)
    log.info("toplayici calisiyor (Ctrl+C ile durdur)")
    sched.start()
