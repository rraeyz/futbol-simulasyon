"""Kaynak isim/ID -> ic team_id. Eslesmeyen isim asla sessizce NULL olmaz."""

import difflib
import re
import sqlite3
import unicodedata
from pathlib import Path

import yaml

CHAR_MAP = str.maketrans(
    {
        "ı": "i",
        "İ": "I",
        "ş": "s",
        "Ş": "S",
        "ğ": "g",
        "Ğ": "G",
        "ç": "c",
        "Ç": "C",
        "ö": "o",
        "Ö": "O",
        "ü": "u",
        "Ü": "U",
        "ø": "o",
        "Ø": "O",
        "ł": "l",
        "Ł": "L",
        "đ": "d",
        "Đ": "D",
        "ß": "ss",
        "æ": "ae",
        "Æ": "AE",
        "œ": "oe",
        "Œ": "OE",
    }
)
TR_MAP = CHAR_MAP
APOSTROPHE_RE = re.compile(r"(?<=[^\W_])['’`](?=[^\W_])")
# Kulup adlarinda ayirt edici olmayan ekler.
NOISE = re.compile(r"\b(1|fk|sk|jk|as|ac|fc|cf|afc|club|de|and|spor kulubu|kulubu)\b")
# Alt-dizi eslesmesinde farkli kulupleri ayiran nitelik kelimeleri.
DISTINCT_CLUB_TOKENS = frozenset(
    {
        "united",
        "utd",
        "city",
        "verdy",
        "ouchy",
        "rivadavia",
        "escaldes",
        "turku",
        "kauno",
        "1948",
        "b",
        "ii",
    }
)


class UnmatchedTeamsError(LookupError):
    def __init__(self, source: str, unmatched: dict[str, list[str]]):
        self.source, self.unmatched = source, unmatched
        lines = [f"  {k!r} -> oneri: {v or '-'}" for k, v in unmatched.items()]
        super().__init__(
            f"{source}: {len(unmatched)} takim eslesmedi. config/team_aliases.yaml'a elle ekleyin:\n"
            + "\n".join(lines)
        )


def normalize(name: str) -> str:
    s = APOSTROPHE_RE.sub("", name)
    s = unicodedata.normalize("NFKD", s.translate(CHAR_MAP)).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " ").replace(".", "")
    s = NOISE.sub(" ", s)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def add(conn: sqlite3.Connection, team_id: int, source: str, key: str) -> None:
    conn.execute(
        "INSERT INTO team_aliases (team_id, source, source_key) VALUES (?, ?, ?) "
        "ON CONFLICT (source, source_key) DO NOTHING",
        (team_id, source, str(key)),
    )


def lookup(conn: sqlite3.Connection, source: str, key: str) -> int | None:
    row = conn.execute(
        "SELECT team_id FROM team_aliases WHERE source = ? AND source_key = ?", (source, str(key))
    ).fetchone()
    return row["team_id"] if row else None


# Kaynaklar arasi bilinen yazim farklari (normalize edilmis ad -> normalize edilmis ad).
EQUIV = {
    "turkiye": "turkey",
    "usa": "united states",
    "korea republic": "south korea",
    "ir iran": "iran",
    "czechia": "czech republic",
    "cote d ivoire": "ivory coast",
    "cote divoire": "ivory coast",
    "bosnia herzegovina": "bosnia and herzegovina",
    "china pr": "china",
    "cape verde islands": "cape verde",
    "republic of ireland": "ireland",
    "chinese taipei": "taiwan",
    "congo dr": "dr congo",
}
MANUAL_NAMES = Path(__file__).resolve().parents[3] / "config" / "team_aliases.yaml"


def _key(name: str) -> str:
    n = normalize(name)
    n = EQUIV.get(n, n)
    return " ".join(w[:-4] if w.endswith("spor") and len(w) > 6 else w for w in n.split())


def _contains(a: str, b: str) -> bool:
    """Kisa adin tum kelimeleri uzun adda var mi ('karagumruk' ~ 'fatih karagumruk').

    En fazla bir kelime fark: 'lincoln' ~ 'lincoln red imps' (Ingiliz Lincoln City ile Cebelitarik'in
    Lincoln Red Imps'i) eslesmesin. Fark kelimesi ayirt edici bir kulup niteligi ise otomatik alt-dizi
    eslesmesi reddedilir.
    """
    sa, sb = set(a.split()), set(b.split())
    if len(min(a, b, key=len)) < 5 or not (sa <= sb or sb <= sa) or abs(len(sa) - len(sb)) > 1:
        return False
    return not ((sa ^ sb) & DISTINCT_CLUB_TOKENS)


def drop_loose_aliases(conn: sqlite3.Connection) -> int:
    """Eski surumun gevsek 'iceriyor' kuraliyla baglanmis oran/beyondELO adlarini ve bunlarla acilmis UEFA
    maclarini siler; bir sonraki guncellemede dogru takimla yeniden gelir."""
    bad = []
    for team_id, source, key, name in conn.execute(
        "SELECT a.team_id, a.source, a.source_key, t.name FROM team_aliases a"
        " JOIN teams t ON t.id = a.team_id WHERE a.source IN ('odds_api', 'beyondelo')"
    ).fetchall():
        sa, sb = set(_key(key).split()), set(_key(name).split())
        if (sa < sb or sb < sa) and abs(len(sa) - len(sb)) > 1 and not _manual_name(source, key):
            bad.append((team_id, source, key))
    for team_id, source, key in bad:
        conn.execute("DELETE FROM team_aliases WHERE source = ? AND source_key = ?", (source, key))
        ids = [
            r[0]
            for r in conn.execute(
                "SELECT id FROM matches WHERE source = ? AND competition IN (2, 3, 848) AND ? IN"
                " (home_team_id, away_team_id)"
                " AND id NOT IN (SELECT match_id FROM predictions WHERE locked = 1)",
                (source, team_id),
            )
        ]
        for mid in ids:  # kilitli tahmini olan mac korunur (CLAUDE.md 0.3)
            for table in (
                "lineups",
                "player_match_stats",
                "unavailable",
                "odds",
                "predictions",
                "prematch_xi",
                "forecast_history",
            ):
                conn.execute(f"DELETE FROM {table} WHERE match_id = ?", (mid,))
            conn.execute("UPDATE simulations SET match_id = NULL WHERE match_id = ?", (mid,))
            conn.execute("DELETE FROM matches WHERE id = ?", (mid,))
    return len(bad)


_MANUAL_CACHE: tuple[tuple, dict, dict[str, frozenset[str]]] | None = None


def local_aliases_path() -> Path:
    """Kullanicinin arayuzden kaydettigi kalici takim eslemeleri (veri klasorunde)."""
    from matchsim import config

    return config.DATA_DIR / "team_aliases.local.yaml"


def _file_sig(p: Path) -> tuple[str, int, int]:
    if not p.exists():
        return (str(p), 0, 0)
    st = p.stat()
    return (str(p), st.st_mtime_ns, st.st_size)


def _merge_alias_dicts(base: dict, extra: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (base or {}).items()}
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = dict(v) if isinstance(v, dict) else v
    return out


def _build_variant_groups(data: dict) -> dict[str, frozenset[str]]:
    parent: dict[str, str] = {}

    def root(k: str) -> str:
        while parent.get(k, k) != k:
            k = parent[k]
        return k

    variants = data.get("team_variants") or {}
    for k, v in variants.items():
        if not isinstance(v, str):
            continue
        ka, kb = _key(str(k)), _key(v)
        if not ka or not kb:
            continue
        ra, rb = root(ka), root(kb)
        if ra != rb:
            parent[ra] = rb
        else:
            parent.setdefault(ka, ra)
            parent.setdefault(kb, rb)

    buckets: dict[str, set[str]] = {}
    for node in set(parent) | set(parent.values()):
        buckets.setdefault(root(node), set()).add(node)
    groups: dict[str, frozenset[str]] = {}
    for members in buckets.values():
        frozen = frozenset(members)
        for node in members:
            groups[node] = frozen
    return groups


def _manual_loaded() -> tuple[dict, dict[str, frozenset[str]]]:
    global _MANUAL_CACHE
    local_p = local_aliases_path()
    sig = (_file_sig(MANUAL_NAMES), _file_sig(local_p))
    if _MANUAL_CACHE and _MANUAL_CACHE[0] == sig:
        return _MANUAL_CACHE[1], _MANUAL_CACHE[2]
    data = yaml.safe_load(MANUAL_NAMES.read_text(encoding="utf-8")) if MANUAL_NAMES.exists() else {}
    local_data = yaml.safe_load(local_p.read_text(encoding="utf-8")) if local_p.exists() else {}
    merged = _merge_alias_dicts(data or {}, local_data or {})
    groups = _build_variant_groups(merged)
    _MANUAL_CACHE = (sig, merged, groups)
    return merged, groups


def save_local_variant(source: str, source_key: str, canonical_name: str) -> None:
    """Kullanicinin arayuzde yaptigi takim eslemesini kalici yerel dosyaya kaydeder."""
    global _MANUAL_CACHE
    local_p = local_aliases_path()
    data = yaml.safe_load(local_p.read_text(encoding="utf-8")) if local_p.exists() else {}
    data = data or {}
    if source:
        data.setdefault(source, {})[str(source_key)] = str(canonical_name)
    data.setdefault("team_variants", {})[str(source_key)] = str(canonical_name)
    local_p.parent.mkdir(parents=True, exist_ok=True)
    local_p.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    _MANUAL_CACHE = None


def suggest_matches(conn: sqlite3.Connection, name: str, limit: int = 8) -> list[dict]:
    """Eslesmeyen bir kulup adi icin veritabanindaki en yakin mevcut takimlari siralar."""
    target = _key(name)
    t_tokens = set(target.split()) if target else set()
    rows = conn.execute(
        "SELECT id, name, country FROM teams WHERE national = 0 ORDER BY name COLLATE NOCASE"
    ).fetchall()
    scored = []
    for r in rows:
        rk = _key(r["name"])
        if not rk:
            continue
        r_tokens = set(rk.split())
        seq = difflib.SequenceMatcher(None, target, rk).ratio() if target else 0.0
        tok = (len(t_tokens & r_tokens) / max(1, min(len(t_tokens), len(r_tokens)))) if t_tokens else 0.0
        score = 0.6 * seq + 0.4 * tok
        if target and (target in rk or rk in target):
            score = max(score, 0.85)
        scored.append((score, r["id"], r["name"], r["country"]))
    scored.sort(key=lambda x: (-x[0], x[2].casefold()))
    return [
        {"id": tid, "name": nm, "country": ct, "score": round(sc, 2)} for sc, tid, nm, ct in scored[:limit]
    ]


def bind_unmatched(conn: sqlite3.Connection, source: str, source_key: str, team_id: int) -> str:
    """Eslesmeyen bir kaynaktaki adi mevcut team_id'ye baglar ve yerel alias dosyasina yazar."""
    row = conn.execute("SELECT name FROM teams WHERE id = ?", (team_id,)).fetchone()
    if row is None:
        raise ValueError(f"Takım bulunamadı: {team_id}")
    src_map = {
        "oranlar": "odds_api",
        "uefa_sonuclari": "odds_api",
        "espn_kadro": "espn",
        "understat_xg": "understat",
    }
    real_source = src_map.get(source, source)
    add(conn, team_id, real_source, source_key)
    conn.commit()
    save_local_variant(real_source, source_key, row["name"])
    return row["name"]


def create_unmatched(
    conn: sqlite3.Connection, source: str, source_key: str, country: str | None = None
) -> int:
    """Veritabaninda gercekten olmayan kulubu yeni takim olarak acar ve kaynaga baglar."""
    src_map = {
        "oranlar": "odds_api",
        "uefa_sonuclari": "odds_api",
        "espn_kadro": "espn",
        "understat_xg": "understat",
    }
    real_source = src_map.get(source, source)
    tid = conn.execute(
        "INSERT INTO teams (name, country, national) VALUES (?, ?, 0)",
        (source_key.strip(), country.strip() if country and country.strip() else None),
    ).lastrowid
    add(conn, tid, real_source, source_key)
    conn.commit()
    return int(tid)


def _manual_data() -> dict:
    return _manual_loaded()[0]


def _manual_name(source: str, key: str) -> str | None:
    """config/team_aliases.yaml icindeki {kaynak: {ad: kanonik ad}} ve team_variants cift yonlu eslemesi."""
    data = _manual_data()
    if not data:
        return None
    target = _key(key)
    source_map = data.get(source) or {}
    value = source_map.get(key)
    if isinstance(value, str):
        return value
    if target:
        for k, v in source_map.items():
            if isinstance(v, str) and _key(str(k)) == target:
                return v
    variants = data.get("team_variants") or {}
    value = variants.get(key)
    if isinstance(value, str):
        return value
    if target:
        for k, v in variants.items():
            if isinstance(v, str) and _key(str(k)) == target:
                return v
        for v in variants.values():
            if isinstance(v, str) and (v == key or _key(v) == target):
                return v
    return None


def _equivalent_keys(name: str, source: str | None = None) -> set[str]:
    """Bir kulup adinin team_variants ve kaynak eslemesi uzerinden tum esdeger _key() kumesi."""
    _, groups = _manual_loaded()
    base = _key(name)
    out = set(groups.get(base, (base,))) if base else set()
    if source:
        mapped = _manual_name(source, name)
        if mapped:
            mk = _key(mapped)
            if mk:
                out.update(groups.get(mk, (mk,)))
    return out


def find_or_create(
    conn: sqlite3.Connection,
    source: str,
    key: str,
    name: str,
    country: str | None,
    national: bool = False,
) -> int:
    """Kaynak anahtarini ic team_id'ye baglar; yoksa ayni ulkedeki ayni adli takima, o da yoksa yeni takima.

    Ayni kaynaktan zaten bir adi olan takima ikinci bir ad baglanmaz (iki farkli takim birlesmesin).
    Ad eslemesi: normalize edilmis tam esitlik ya da tek ve cok yakin (>= 0.88) aday.
    """
    team_id = lookup(conn, source, key)
    if team_id is not None:
        if country and not national:  # Avrupa macindan ulkesiz gelen takim yerel ligle tamamlanir
            conn.execute("UPDATE teams SET country = coalesce(country, ?) WHERE id = ?", (country, team_id))
        return team_id
    mapped = _manual_name(source, str(key))
    name = mapped or name
    target_keys = _equivalent_keys(name, source)
    where, args = "t.national = ?", [int(national)]
    if country and not national:  # UEFA macindan ulkesiz gelmis takimlar da aday
        where += " AND (t.country = ? OR t.country IS NULL)"
        args.append(country)
    rows = conn.execute(
        f"SELECT t.id, t.name FROM teams t WHERE {where} AND NOT EXISTS (SELECT 1 FROM team_aliases a"
        " WHERE a.team_id = t.id AND a.source = ?)",
        (*args, source),
    ).fetchall()
    if not country and not national:  # ulkesiz (UEFA) takim: yalnizca tek ve tam ad eslesmesi
        exact = [r["id"] for r in rows if _key(r["name"]) in target_keys]
        team_id = exact[0] if len(exact) == 1 else None
    if country or national:
        target = _key(name)
        exact = [r["id"] for r in rows if _key(r["name"]) in target_keys]
        if len(exact) == 1:
            team_id = exact[0]
        elif not exact:
            keys = {_key(r["name"]): r["id"] for r in rows}
            close = difflib.get_close_matches(target, list(keys), n=2, cutoff=0.88)
            if len(close) != 1:
                close = [k for k in keys if _contains(target, k)]
            if len(close) == 1:
                team_id = keys[close[0]]
    if team_id is not None and country and not national:
        conn.execute("UPDATE teams SET country = coalesce(country, ?) WHERE id = ?", (country, team_id))
    if team_id is None:
        team_id = conn.execute(
            "INSERT INTO teams (name, country, national) VALUES (?, ?, ?)",
            (name, name if national else country, int(national)),
        ).lastrowid
    add(conn, team_id, source, key)
    return team_id


def ensure_api_football_team(
    conn: sqlite3.Connection, api_id: int, name: str, country: str | None, national: bool = False
) -> int:
    return find_or_create(conn, "api_football", api_id, name, country, national)


def load_manual(conn: sqlite3.Connection, path: Path) -> None:
    """config/team_aliases.yaml: {kaynak: {kaynak_adi: api_football_takim_id}}."""
    if not path.exists():
        return
    for source, mapping in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).items():
        for key, api_id in (mapping or {}).items():
            if not isinstance(api_id, int):  # metin deger: kanonik ad (find_or_create kullanir)
                continue
            team_id = lookup(conn, "api_football", api_id)
            if team_id is None:
                raise LookupError(f"team_aliases.yaml: api_football takim {api_id} veritabaninda yok")
            add(conn, team_id, source, key)


def resolve(conn: sqlite3.Connection, source: str, names: list[str], country: str | None = None) -> dict:
    """Isimleri team_id'ye baglar: once kayitli alias, sonra normalize edilmis tam esleme.

    Tek bir eslesmeyen bile varsa hicbir sey dondurmez, UnmatchedTeamsError verir.
    """
    q = "SELECT id, name FROM teams" + (" WHERE country = ?" if country else "")
    teams = conn.execute(q, (country,) if country else ()).fetchall()
    by_norm: dict[str, list[int]] = {}
    for t in teams:
        by_norm.setdefault(normalize(t["name"]), []).append(t["id"])
    out, unmatched = {}, {}
    for name in names:
        team_id = lookup(conn, source, name)
        if team_id is None:
            ids = by_norm.get(normalize(name), [])
            if len(ids) == 1:
                team_id = ids[0]
                add(conn, team_id, source, name)
        if team_id is None:
            hints = difflib.get_close_matches(normalize(name), list(by_norm), n=3, cutoff=0.6)
            unmatched[name] = hints
        else:
            out[name] = team_id
    if unmatched:
        conn.rollback()
        raise UnmatchedTeamsError(source, unmatched)
    conn.commit()
    return out


def merge(conn: sqlite3.Connection, keep: int, drop: int) -> None:
    """Yanlislikla iki kez olusmus takimi birlestirir (tum baglantilar keep'e tasinir)."""
    if keep == drop:
        raise ValueError("ayni takim")
    for table, cols in {
        "matches": ("home_team_id", "away_team_id"),
        "team_aliases": ("team_id",),
        "players": ("team_id",),
        "lineups": ("team_id",),
        "prematch_xi": ("team_id",),
        "elo": ("team_id",),
        "simulations": ("home_team_id", "away_team_id"),
        "standings_base": ("team_id",),
        "player_match_stats": ("team_id",),
        "unavailable": ("team_id",),
    }.items():
        for col in cols:
            conn.execute(f"UPDATE OR IGNORE {table} SET {col} = ? WHERE {col} = ?", (keep, drop))
    conn.execute(
        "UPDATE teams SET country = coalesce(country, (SELECT country FROM teams WHERE id = ?)),"
        " logo_url = coalesce(logo_url, (SELECT logo_url FROM teams WHERE id = ?)) WHERE id = ?",
        (drop, drop, keep),
    )
    for table in ("team_aliases", "standings_base", "elo", "lineups", "player_match_stats", "unavailable"):
        conn.execute(f"DELETE FROM {table} WHERE team_id = ?", (drop,))
    conn.execute("DELETE FROM teams WHERE id = ?", (drop,))
    conn.commit()


_COUNTRY_CANON = {
    "DEU": "Germany",
    "GER": "Germany",
    "ITA": "Italy",
    "ESP": "Spain",
    "FRA": "France",
    "ENG": "England",
    "SCO": "Scotland",
    "TUR": "Turkey",
    "CZE": "Czech Republic",
    "AND": "Andorra",
    "FIN": "Finland",
    "JPN": "Japan",
    "ARG": "Argentina",
    "ROU": "Romania",
    "SUI": "Switzerland",
    "LTU": "Lithuania",
    "NED": "Netherlands",
    "BEL": "Belgium",
    "POR": "Portugal",
    "AUT": "Austria",
    "GRE": "Greece",
    "DEN": "Denmark",
    "NOR": "Norway",
    "SWE": "Sweden",
    "POL": "Poland",
    "CRO": "Croatia",
    "SRB": "Serbia",
    "UKR": "Ukraine",
    "ISR": "Israel",
    "CYP": "Cyprus",
    "BIH": "Bosnia and Herzegovina",
    "GEO": "Georgia",
}


def _norm_country(country: str | None) -> str | None:
    if not country:
        return None
    cleaned = country.strip().replace("-", " ")
    return _COUNTRY_CANON.get(cleaned, cleaned)


def _ensure_team(conn: sqlite3.Connection, name: str, country: str) -> int:
    """Kanonik takimi bulur (yoksa olusturur) ve ulke bilgisini tamamlar."""
    keys = _equivalent_keys(name)
    norm_c = _norm_country(country)
    rows = conn.execute("SELECT id, name, country FROM teams WHERE national = 0 ORDER BY id").fetchall()
    matches = [r for r in rows if _key(r["name"]) in keys and (_norm_country(r["country"]) in (norm_c, None))]
    if matches:
        chosen = sorted(matches, key=lambda r: (r["country"] is None, r["id"]))[0]
        if chosen["country"] is None:
            conn.execute("UPDATE teams SET country = ? WHERE id = ?", (norm_c, chosen["id"]))
        return chosen["id"]
    return conn.execute(
        "INSERT INTO teams (name, country, national) VALUES (?, ?, 0)",
        (name, norm_c),
    ).lastrowid


def _move_alias(conn: sqlite3.Connection, source: str, source_key: str, target_team_id: int) -> None:
    conn.execute(
        "UPDATE team_aliases SET team_id = ? WHERE source = ? AND source_key = ?",
        (target_team_id, source, source_key),
    )


def _move_comp_matches(conn: sqlite3.Connection, competition: int, from_team_id: int, to_team_id: int) -> int:
    """Belirli turnuvadaki yanlis takima baglanmis maclari dogru takima tasir."""
    if from_team_id == to_team_id:
        return 0
    rows = conn.execute(
        "SELECT id, home_team_id, away_team_id FROM matches"
        " WHERE competition = ? AND (home_team_id = ? OR away_team_id = ?)",
        (competition, from_team_id, from_team_id),
    ).fetchall()
    if not rows:
        return 0
    for r in rows:
        mid = r["id"]
        if r["home_team_id"] == from_team_id:
            conn.execute("UPDATE matches SET home_team_id = ? WHERE id = ?", (to_team_id, mid))
        if r["away_team_id"] == from_team_id:
            conn.execute("UPDATE matches SET away_team_id = ? WHERE id = ?", (to_team_id, mid))
        for table in ("lineups", "player_match_stats", "unavailable"):
            conn.execute(
                f"UPDATE OR IGNORE {table} SET team_id = ? WHERE match_id = ? AND team_id = ?",
                (to_team_id, mid, from_team_id),
            )
            conn.execute(f"DELETE FROM {table} WHERE match_id = ? AND team_id = ?", (mid, from_team_id))
        conn.execute(
            "UPDATE simulations SET home_team_id = ? WHERE match_id = ? AND home_team_id = ?",
            (to_team_id, mid, from_team_id),
        )
        conn.execute(
            "UPDATE simulations SET away_team_id = ? WHERE match_id = ? AND away_team_id = ?",
            (to_team_id, mid, from_team_id),
        )
    _dedupe_matches(conn, to_team_id)
    return len(rows)


def repair_corrupted_merges(conn: sqlite3.Connection, ensure_sparta: bool | None = None) -> dict[str, int]:
    """Eski gevsek esleme nedeniyle bozulmus takim takma adlarini ve UEFA maclarini onarir."""
    stats = {"moved_aliases": 0, "moved_matches": 0, "created_teams": 0}
    teams_before = conn.execute("SELECT count(*) FROM teams").fetchone()[0]

    # 1. Italyan Inter uzerine yanlis gomulmus Inter Escaldes (Andorra) ve Inter Turku (Finlandiya)
    inter_rows = conn.execute(
        "SELECT id, name, country FROM teams WHERE national = 0"
        " AND lower(name) IN ('inter', 'internazionale', 'inter milan')"
    ).fetchall()
    for inter in inter_rows:
        if _norm_country(inter["country"]) not in ("Italy", None):
            continue
        inter_id = inter["id"]
        alias_rows = conn.execute(
            "SELECT source, source_key FROM team_aliases WHERE team_id = ?", (inter_id,)
        ).fetchall()
        for a in alias_rows:
            k = _key(a["source_key"])
            if "escaldes" in k or "descaldes" in k:
                esc_id = _ensure_team(conn, "Inter Escaldes", "Andorra")
                _move_alias(conn, a["source"], a["source_key"], esc_id)
                stats["moved_aliases"] += 1
            elif "turku" in k:
                turku_id = _ensure_team(conn, "Inter Turku", "Finland")
                _move_alias(conn, a["source"], a["source_key"], turku_id)
                stats["moved_aliases"] += 1
        has_uecl = conn.execute(
            "SELECT 1 FROM matches WHERE competition = 848 AND ? IN (home_team_id, away_team_id) LIMIT 1",
            (inter_id,),
        ).fetchone()
        if has_uecl:
            esc_id = _ensure_team(conn, "Inter Escaldes", "Andorra")
            stats["moved_matches"] += _move_comp_matches(conn, 848, inter_id, esc_id)

    # 2. Bilinen capraz / yanlis kulup aliaslari
    split_rules: list[tuple[set[str], set[str], str, str, int | None]] = [
        ({"dundee"}, {"dundee utd", "dundee united"}, "Dundee Utd", "Scotland", None),
        ({"dundee utd", "dundee united"}, {"dundee"}, "Dundee", "Scotland", None),
        ({"tokyo verdy"}, {"tokyo"}, "FC Tokyo", "Japan", None),
        ({"independiente"}, {"independiente rivadavia"}, "Independiente Rivadavia", "Argentina", None),
        (
            {"u craiova 1948", "craiova 1948"},
            {"u craiova", "univ craiova", "universitatea craiova"},
            "Univ. Craiova",
            "Romania",
            848,
        ),
        (
            {"lausanne", "lausanne sport"},
            {"lausanne ouchy", "stade lausanne ouchy"},
            "Lausanne Ouchy",
            "Switzerland",
            None,
        ),
        ({"kauno zalgiris"}, {"zalgiris", "zalgiris vilnius"}, "Žalgiris", "Lithuania", None),
    ]
    all_teams = conn.execute("SELECT id, name, country FROM teams WHERE national = 0").fetchall()
    for host_keys, bad_alias_keys, target_name, target_country, comp_to_move in split_rules:
        hosts = [t for t in all_teams if _key(t["name"]) in host_keys]
        for host in hosts:
            host_id = host["id"]
            moved_any = False
            for a in conn.execute(
                "SELECT source, source_key FROM team_aliases WHERE team_id = ?", (host_id,)
            ).fetchall():
                if _key(a["source_key"]) in bad_alias_keys:
                    target_id = _ensure_team(conn, target_name, target_country)
                    if target_id != host_id:
                        _move_alias(conn, a["source"], a["source_key"], target_id)
                        stats["moved_aliases"] += 1
                        moved_any = True
            if comp_to_move is not None:
                has_comp = conn.execute(
                    "SELECT 1 FROM matches WHERE competition = ?"
                    " AND ? IN (home_team_id, away_team_id) LIMIT 1",
                    (comp_to_move, host_id),
                ).fetchone()
                if has_comp or moved_any:
                    target_id = _ensure_team(conn, target_name, target_country)
                    if target_id != host_id:
                        stats["moved_matches"] += _move_comp_matches(conn, comp_to_move, host_id, target_id)

    # 3. Sparta Praha (Cekya) ana kaydini guvenceye al (UEFA veya Cekya verisi varsa)
    if ensure_sparta is None:
        ensure_sparta = bool(
            conn.execute("SELECT 1 FROM matches WHERE competition IN (2, 3, 848) LIMIT 1").fetchone()
            or conn.execute(
                "SELECT 1 FROM teams WHERE country IN ('Czech Republic', 'CZE') LIMIT 1"
            ).fetchone()
        )
    if ensure_sparta:
        _ensure_team(conn, "Sparta Praha", "Czech Republic")

    teams_after = conn.execute("SELECT count(*) FROM teams").fetchone()[0]
    stats["created_teams"] = max(0, teams_after - teams_before)
    conn.commit()
    return stats


_POS_MAP = {
    "GK": "GK",
    "G": "GK",
    "GOALKEEPER": "GK",
    "KALECI": "GK",
    "KL": "GK",
    "DF": "DF",
    "D": "DF",
    "DEF": "DF",
    "DEFENDER": "DF",
    "DEFANS": "DF",
    "CB": "DF",
    "LB": "DF",
    "RB": "DF",
    "WB": "DF",
    "LWB": "DF",
    "RWB": "DF",
    "DC": "DF",
    "DL": "DF",
    "DR": "DF",
    "MF": "MF",
    "M": "MF",
    "MID": "MF",
    "MIDFIELDER": "MF",
    "ORTA SAHA": "MF",
    "OS": "MF",
    "CM": "MF",
    "CDM": "MF",
    "CAM": "MF",
    "DM": "MF",
    "AM": "MF",
    "LM": "MF",
    "RM": "MF",
    "MC": "MF",
    "ML": "MF",
    "MR": "MF",
    "AMC": "MF",
    "DMC": "MF",
    "FW": "FW",
    "F": "FW",
    "FWD": "FW",
    "FORWARD": "FW",
    "ATT": "FW",
    "ATTACKER": "FW",
    "STRIKER": "FW",
    "FORVET": "FW",
    "FV": "FW",
    "ST": "FW",
    "CF": "FW",
    "LW": "FW",
    "RW": "FW",
    "SS": "FW",
    "AML": "FW",
    "AMR": "FW",
}


def _norm_pos(pos: str | None) -> str | None:
    if not pos:
        return None
    token = str(pos).strip().upper()
    if token in _POS_MAP:
        return _POS_MAP[token]
    first = token.split(",")[0].split("/")[0].split("-")[0].strip()
    return _POS_MAP.get(first)


def player_initial_key(name: str) -> tuple[str, str] | None:
    """Turkce/aksan sadelestirmeli (ilk harf, soyadi) anahtari; or. 'A. Bardakci' -> ('a', 'bardakci')."""
    toks = normalize(name).split()
    if len(toks) < 2 or len(toks[-1]) < 3:
        return None
    return (toks[0][0], toks[-1])


def _is_initial_abbrev(name: str) -> bool:
    """'A. Bardakci' / 'M. Greenwood' gibi tek harfli on-ad kisaltmasi mi."""
    toks = normalize(name).split()
    return len(toks) >= 2 and len(toks[0]) == 1


def _best_display_name(members: list[sqlite3.Row]) -> str:
    """Birlestirilen kayitlar arasindan kisaltmasiz ve en acik oyuncu adini secer."""
    return max(
        (m["name"] for m in members if m["name"]),
        key=lambda n: (not _is_initial_abbrev(n), len(normalize(n)), len(n)),
    )


def _merge_player_group(conn: sqlite3.Connection, members: list[sqlite3.Row], pms_cols: list[str]) -> int:
    if len(members) < 2:
        return 0
    group_ids = [r["id"] for r in members]
    if conn.execute(
        "SELECT provider FROM external_players WHERE player_id IN ("
        + ",".join("?" * len(group_ids))
        + ") GROUP BY provider HAVING count(DISTINCT external_id)>1",
        group_ids,
    ).fetchone():
        return 0
    members_sorted = sorted(
        members,
        key=lambda r: (
            r["api_id"] is not None,
            r["position"] is not None,
            r["stat_n"],
            r["lineup_n"],
            -r["id"],
        ),
        reverse=True,
    )
    keep = members_sorted[0]
    keep_id = keep["id"]
    keep_api = keep["api_id"]
    keep_pos = keep["position"]
    keep_photo = keep["photo_url"] if "photo_url" in keep.keys() else None
    keep_sm = keep["sportmonks_id"] if "sportmonks_id" in keep.keys() else None
    best_name = _best_display_name(members_sorted)
    if best_name and best_name != keep["name"]:
        conn.execute("UPDATE players SET name = ? WHERE id = ?", (best_name, keep_id))

    merged = 0
    for drop in members_sorted[1:]:
        drop_id = drop["id"]
        if keep_api is None and drop["api_id"] is not None:
            conn.execute("UPDATE players SET api_id = NULL WHERE id = ?", (drop_id,))
            conn.execute("UPDATE players SET api_id = ? WHERE id = ?", (drop["api_id"], keep_id))
            keep_api = drop["api_id"]
        if keep_pos is None and drop["position"] is not None:
            conn.execute("UPDATE players SET position = ? WHERE id = ?", (drop["position"], keep_id))
            keep_pos = drop["position"]
        d_photo = drop["photo_url"] if "photo_url" in drop.keys() else None
        if keep_photo is None and d_photo is not None:
            conn.execute("UPDATE players SET photo_url = ? WHERE id = ?", (d_photo, keep_id))
            keep_photo = d_photo
        d_sm = drop["sportmonks_id"] if "sportmonks_id" in drop.keys() else None
        if keep_sm is None and d_sm is not None:
            conn.execute("UPDATE players SET sportmonks_id = ? WHERE id = ?", (d_sm, keep_id))
            keep_sm = d_sm

        # Cakisan (match_id, keep_id) satirlarinda eksik istatistik sutunlarini drop'tan tamamla
        overlap = conn.execute(
            "SELECT a.match_id FROM player_match_stats a"
            " JOIN player_match_stats b ON b.match_id = a.match_id"
            " WHERE a.player_id = ? AND b.player_id = ?",
            (keep_id, drop_id),
        ).fetchall()
        for (mid,) in overlap:
            k_row = conn.execute(
                "SELECT * FROM player_match_stats WHERE match_id = ? AND player_id = ?", (mid, keep_id)
            ).fetchone()
            d_row = conn.execute(
                "SELECT * FROM player_match_stats WHERE match_id = ? AND player_id = ?", (mid, drop_id)
            ).fetchone()
            updates = {c: d_row[c] for c in pms_cols if k_row[c] is None and d_row[c] is not None}
            if updates:
                sets = ", ".join(f"{c} = ?" for c in updates)
                conn.execute(
                    f"UPDATE player_match_stats SET {sets} WHERE match_id = ? AND player_id = ?",
                    (*updates.values(), mid, keep_id),
                )
        for table in ("player_match_stats", "lineups", "unavailable"):
            conn.execute(
                f"UPDATE OR IGNORE {table} SET player_id = ? WHERE player_id = ?", (keep_id, drop_id)
            )
            conn.execute(f"DELETE FROM {table} WHERE player_id = ?", (drop_id,))
        conn.execute(
            "UPDATE OR IGNORE external_players SET player_id=? WHERE player_id=?", (keep_id, drop_id)
        )
        conn.execute("DELETE FROM players WHERE id = ?", (drop_id,))
        merged += 1
    return merged


def _load_team_players(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    cols = {c[1] for c in conn.execute("PRAGMA table_info(players)")}
    extra = ""
    if "photo_url" in cols:
        extra += ", p.photo_url"
    if "sportmonks_id" in cols:
        extra += ", p.sportmonks_id"
    return conn.execute(
        f"SELECT p.id, p.api_id, p.team_id, p.name, p.position{extra},"
        " coalesce(s.n, 0) AS stat_n, coalesce(l.n, 0) AS lineup_n"
        " FROM players p"
        " LEFT JOIN (SELECT player_id, count(*) AS n FROM player_match_stats GROUP BY player_id) s"
        "   ON s.player_id = p.id"
        " LEFT JOIN (SELECT player_id, count(*) AS n FROM lineups GROUP BY player_id) l"
        "   ON l.player_id = p.id"
        " WHERE p.team_id IS NOT NULL"
    ).fetchall()


def repair_corrupted_opponent_lineups(conn: sqlite3.Connection) -> dict[str, int]:
    """Rakip ilk 11'inin position=NULL olarak diger takima kopyalandigi bozuk maclari temizler."""
    rows = conn.execute(
        "SELECT l1.match_id, l1.team_id AS t1, l2.team_id AS t2, count(*) AS overlap,"
        " sum(CASE WHEN p1.position IS NULL THEN 1 ELSE 0 END) AS n1_null,"
        " sum(CASE WHEN p2.position IS NULL THEN 1 ELSE 0 END) AS n2_null"
        " FROM lineups l1"
        " JOIN players p1 ON p1.id = l1.player_id"
        " JOIN lineups l2 ON l2.match_id = l1.match_id AND l2.team_id > l1.team_id AND l2.is_starter = 1"
        " JOIN players p2 ON p2.id = l2.player_id AND lower(p1.name) = lower(p2.name)"
        " WHERE l1.is_starter = 1"
        " GROUP BY l1.match_id, l1.team_id, l2.team_id"
        " HAVING overlap >= 5"
    ).fetchall()
    cleaned_matches = 0
    deleted_lineups = 0
    for r in rows:
        mid = r["match_id"]
        bad_tid = r["t1"] if r["n1_null"] > r["n2_null"] else r["t2"] if r["n2_null"] > r["n1_null"] else None
        if bad_tid is None:
            continue
        good_tid = r["t2"] if bad_tid == r["t1"] else r["t1"]
        good_names = {
            row[0]
            for row in conn.execute(
                "SELECT lower(p.name) FROM lineups l JOIN players p ON p.id = l.player_id"
                " WHERE l.match_id = ? AND l.team_id = ? AND l.is_starter = 1",
                (mid, good_tid),
            )
        }
        bad_pids = [
            row[0]
            for row in conn.execute(
                "SELECT l.player_id FROM lineups l JOIN players p ON p.id = l.player_id"
                " WHERE l.match_id = ? AND l.team_id = ? AND lower(p.name) IN ("
                + ",".join("?" * len(good_names))
                + ")",
                (mid, bad_tid, *sorted(good_names)),
            )
        ]
        if bad_pids:
            ph = ",".join("?" * len(bad_pids))
            deleted_lineups += conn.execute(
                f"DELETE FROM lineups WHERE match_id = ? AND team_id = ? AND player_id IN ({ph})",
                (mid, bad_tid, *bad_pids),
            ).rowcount
            conn.execute(
                f"DELETE FROM player_match_stats WHERE match_id = ? AND team_id = ? AND player_id IN ({ph})",
                (mid, bad_tid, *bad_pids),
            )
            cleaned_matches += 1

    # Hic maci/kadrosu kalmamis position=NULL yetim oyuncu kayitlarini temizle
    orphans = conn.execute(
        "DELETE FROM players WHERE position IS NULL AND api_id IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM lineups l WHERE l.player_id = players.id)"
        " AND NOT EXISTS (SELECT 1 FROM player_match_stats s WHERE s.player_id = players.id)"
        " AND NOT EXISTS (SELECT 1 FROM unavailable u WHERE u.player_id = players.id)"
    ).rowcount
    conn.commit()
    return {
        "cleaned_matches": cleaned_matches,
        "deleted_lineups": deleted_lineups,
        "deleted_orphans": orphans,
    }


def repair_transferred_players(conn: sqlite3.Connection) -> dict[str, int]:
    """Transferli ayni oyuncunun farkli takim kayitlarini guvenle tek player_id'de birlestirir.

    Tarihsel maclardaki player_match_stats.team_id ve lineups.team_id korunur; players.team_id en guncel
    kulupte kalir. Iki guvenli kural:
    1) Ayni sportmonks_id (kesin ayni kisi).
    2) Farkli kuluplerde ayni tam ad veya (ilk_harf, >=5 harfli soyadi) + ayni mevki + cakismayan tarihler
       (eski kulubun son maci < yeni kulubun ilk maci; ayni donemde oynayan kisiler birlesmez).
    """
    pms_cols = [
        c[1]
        for c in conn.execute("PRAGMA table_info(player_match_stats)")
        if c[1] not in ("match_id", "player_id")
    ]
    p_cols = {c[1] for c in conn.execute("PRAGMA table_info(players)")}
    merged = 0

    def _date_spans() -> dict[int, tuple[str | None, str | None, int | None]]:
        spans: dict[int, tuple[str | None, str | None, int | None]] = {}
        for r in conn.execute(
            "SELECT s.player_id, min(m.kickoff_utc) AS mn, max(m.kickoff_utc) AS mx"
            " FROM player_match_stats s JOIN matches m ON m.id = s.match_id"
            " GROUP BY s.player_id"
        ):
            spans[int(r[0])] = (r[1], r[2], None)
        # En son macin team_id'sini bul
        for r in conn.execute(
            "SELECT s.player_id, s.team_id FROM player_match_stats s"
            " JOIN matches m ON m.id = s.match_id"
            " WHERE (s.player_id, m.kickoff_utc) IN ("
            "   SELECT s2.player_id, max(m2.kickoff_utc) FROM player_match_stats s2"
            "   JOIN matches m2 ON m2.id = s2.match_id GROUP BY s2.player_id"
            " )"
        ):
            pid = int(r[0])
            if pid in spans:
                mn, mx, _ = spans[pid]
                spans[pid] = (mn, mx, int(r[1]) if r[1] is not None else None)
        return spans

    def _non_overlapping(members: list[sqlite3.Row], spans: dict) -> bool:
        dated = []
        for m in members:
            sp = spans.get(int(m["id"]))
            if not sp or not sp[0] or not sp[1]:
                return False
            dated.append((sp[0], sp[1], m["team_id"]))
        dated.sort(key=lambda x: x[0])
        for i in range(len(dated) - 1):
            # Ayni donemde iki farkli takimda oynadiysa ayni kisi degildir
            if dated[i][1] >= dated[i + 1][0]:
                return False
        return True

    def _merge_keeping_latest_team(members: list[sqlite3.Row], spans: dict) -> int:
        # En son macina gore guncel team_id'yi belirle
        latest_tid = None
        latest_dt = ""
        for m in members:
            sp = spans.get(int(m["id"]))
            if sp and sp[1] and sp[1] > latest_dt:
                latest_dt = sp[1]
                latest_tid = sp[2] or m["team_id"]
        keep = sorted(
            members,
            key=lambda r: (
                r["api_id"] is not None,
                r["position"] is not None,
                r["stat_n"],
                r["lineup_n"],
                -r["id"],
            ),
            reverse=True,
        )[0]
        cnt = _merge_player_group(conn, members, pms_cols)
        if cnt and latest_tid is not None:
            conn.execute("UPDATE players SET team_id = ? WHERE id = ?", (latest_tid, keep["id"]))
        return cnt

    # Asama 1: ayni sportmonks_id (kesin eslesme)
    if "sportmonks_id" in p_cols:
        spans = _date_spans()
        by_sm: dict[int, list[sqlite3.Row]] = {}
        for r in _load_team_players(conn):
            sm_id = r["sportmonks_id"]
            if sm_id is not None:
                by_sm.setdefault(int(sm_id), []).append(r)
        for members in by_sm.values():
            if len(members) >= 2:
                merged += _merge_keeping_latest_team(members, spans)

    # Asama 2: farkli kuluplerde ayni (ilk_harf, >=5 harfli soyadi) + (kaleci/saha uyumu) + cakismayan tarih
    spans = _date_spans()
    by_ik: dict[tuple[str, str, bool], list[sqlite3.Row]] = {}
    for r in _load_team_players(conn):
        if r["stat_n"] <= 0 or not r["position"]:
            continue
        ik = player_initial_key(r["name"])
        if not ik or len(ik[1]) < 5:
            continue
        by_ik.setdefault((ik[0], ik[1], r["position"] == "GK"), []).append(r)

    for members in by_ik.values():
        if len(members) < 2 or len({m["team_id"] for m in members}) < 2:
            continue
        full_names = {normalize(m["name"]) for m in members if not _is_initial_abbrev(m["name"])}
        # Birden fazla farkli tam ad varsa (or. 'Marcus Rashford' vs 'Michael Rashford') dokunma
        if len(full_names) > 1:
            continue
        # Yalnizca iki kisaltma (tam ad yok) ise dokunma
        if len(full_names) == 0:
            continue
        # Cok yaygin soyad/cok fazla parca varsa dokunma (en fazla 4 kulup gecisi)
        if len(members) > 4:
            continue
        if _non_overlapping(members, spans):
            merged += _merge_keeping_latest_team(members, spans)

    conn.commit()
    return {"merged_transferred": merged}


def repair_duplicate_players(conn: sqlite3.Connection) -> dict[str, int]:
    """Ayni takimdaki mukerrer oyunculari birlestirir ve bos position alanlarini doldurur.

    Iki asamali calisir:
    1) Turkce/aksan sadelestirmeli tam ad eslesmesi ('Arda Güler' == 'Arda Guler').
    2) Takim ici tekil on-ad kisaltmasi <-> tam ad eslesmesi ('A. Bardakci' <-> 'Abdülkerim Bardakcı');
       ayni takimda ayni (ilk harf, soyadi) tasiyan birden fazla tam ad varsa birlestirme yapilmaz.
    """
    pms_cols = [
        c[1]
        for c in conn.execute("PRAGMA table_info(player_match_stats)")
        if c[1] not in ("match_id", "player_id")
    ]
    merged = 0

    # Asama 1: birebir normalize ad
    exact_groups: dict[tuple[int, str], list[sqlite3.Row]] = {}
    for r in _load_team_players(conn):
        nk = normalize(r["name"])
        if nk:
            exact_groups.setdefault((r["team_id"], nk), []).append(r)
    for members in exact_groups.values():
        merged += _merge_player_group(conn, members, pms_cols)

    # Asama 2: ayni takimda kisaltilmis on-ad ('A. Bardakci') <-> tekil tam ad ('Abdülkerim Bardakcı')
    init_groups: dict[tuple[int, str, str], list[sqlite3.Row]] = {}
    for r in _load_team_players(conn):
        ik = player_initial_key(r["name"])
        if ik:
            init_groups.setdefault((r["team_id"], ik[0], ik[1]), []).append(r)
    for members in init_groups.values():
        if len(members) < 2:
            continue
        full_members = [m for m in members if not _is_initial_abbrev(m["name"])]
        abbrev_members = [m for m in members if _is_initial_abbrev(m["name"])]
        if len(full_members) == 1 and abbrev_members:
            merged += _merge_player_group(conn, full_members + abbrev_members, pms_cols)

    # Bos players.position alanlarini lineups.position ve player_match_stats.position uzerinden tamamla
    filled_pos = 0
    missing = conn.execute("SELECT id FROM players WHERE position IS NULL").fetchall()
    for (pid,) in missing:
        counts: dict[str, int] = {}
        for (raw_pos,) in conn.execute(
            "SELECT position FROM lineups WHERE player_id = ? AND position IS NOT NULL"
            " UNION ALL SELECT position FROM player_match_stats WHERE player_id = ? AND position IS NOT NULL",
            (pid, pid),
        ):
            np_val = _norm_pos(raw_pos)
            if np_val:
                counts[np_val] = counts.get(np_val, 0) + 1
        if counts:
            best = max(counts.items(), key=lambda kv: kv[1])[0]
            conn.execute("UPDATE players SET position = ? WHERE id = ?", (best, pid))
            filled_pos += 1

    conn.commit()
    return {"merged_players": merged, "filled_positions": filled_pos}


def _manual_pairs() -> list[tuple[str, str]]:
    """config/team_aliases.yaml'daki butun ad -> kanonik ad eslemeleri (kaynak fark etmez)."""
    data = _manual_data()
    return [(k, v) for m in data.values() for k, v in (m or {}).items() if isinstance(v, str)]


def _opponents(conn, a, b):
    return (
        conn.execute(
            "SELECT 1 FROM matches WHERE (home_team_id=? AND away_team_id=?)"
            " OR (home_team_id=? AND away_team_id=?) LIMIT 1",
            (a, b, b, a),
        ).fetchone()
        is not None
    )


def merge_duplicates(conn: sqlite3.Connection) -> int:
    """Ayni kulubun iki kaydini birlestirir; birlestirilen sayisini dondurur.

    Ayni kulup: normalize adi ayni ya da elle eslemede esit sayilan ('Sparta Prague' ~ 'Sparta Praha') ve
    ulkesi ayni. Ulkesiz (UEFA macindan acilmis) kayit, ancak o adda tek ulke varsa ona katilir. Ayni mac
    iki kez kaydedilmisse tek kayda indirilir. Iki kayit varken kaynaklar takimi bulamiyordu (iki aday).
    """
    parent: dict[str, str] = {}

    def root(k: str) -> str:
        while parent.get(k, k) != k:
            k = parent[k]
        return k

    for a, b in _manual_pairs():
        ra, rb = root(_key(a)), root(_key(b))
        if ra != rb:
            parent[ra] = rb
    groups: dict[str, list] = {}
    for r in conn.execute(
        "SELECT t.id, t.name, t.country, coalesce(c.n, 0) AS n FROM teams t LEFT JOIN (SELECT team_id,"
        " count(*) AS n FROM (SELECT home_team_id AS team_id FROM matches UNION ALL SELECT away_team_id"
        " FROM matches) GROUP BY team_id) c ON c.team_id = t.id WHERE t.national = 0"
    ):
        groups.setdefault(root(_key(r["name"])), []).append(r)
    merged = 0
    for rows in groups.values():
        countries = {_norm_country(r["country"]) for r in rows if r["country"]}
        for c in countries:
            same = [
                r
                for r in rows
                if _norm_country(r["country"]) == c or (r["country"] is None and len(countries) == 1)
            ]
            if len(same) < 2:
                continue
            keep = max(same, key=lambda r: (r["n"], -r["id"]))["id"]
            for r in same:
                if r["id"] != keep and not _opponents(conn, keep, r["id"]):
                    merge(conn, keep, r["id"])
                    merged += 1
            _dedupe_matches(conn, keep)
    # Milli takimlarda da ayni ulkenin iki kaydini (or. 'DR Congo' <-> 'Congo DR') birlestir
    nat_groups: dict[str, list] = {}
    for r in conn.execute(
        "SELECT t.id, t.name, t.country, coalesce(c.n, 0) AS n FROM teams t LEFT JOIN (SELECT team_id,"
        " count(*) AS n FROM (SELECT home_team_id AS team_id FROM matches UNION ALL SELECT away_team_id"
        " FROM matches) GROUP BY team_id) c ON c.team_id = t.id WHERE t.national = 1"
    ):
        nat_groups.setdefault(root(_key(r["name"])), []).append(r)
    for rows in nat_groups.values():
        if len(rows) < 2:
            continue
        keep = max(rows, key=lambda r: (r["n"], -r["id"]))["id"]
        for r in rows:
            if r["id"] != keep and not _opponents(conn, keep, r["id"]):
                merge(conn, keep, r["id"])
                merged += 1
        _dedupe_matches(conn, keep)
    conn.commit()
    return merged


def _dedupe_matches(conn: sqlite3.Connection, team_id: int) -> None:
    """Takimin ayni macini (ayni eslesme, +-1 gun) tek kayitta toplar; kilitli tahminli kayit korunur."""
    pairs = conn.execute(
        "SELECT a.id, b.id FROM matches a JOIN matches b ON b.home_team_id = a.home_team_id"
        " AND b.away_team_id = a.away_team_id AND b.id > a.id"
        " AND abs(julianday(a.kickoff_utc) - julianday(b.kickoff_utc)) <= 1.1"
        " WHERE ? IN (a.home_team_id, a.away_team_id)",
        (team_id,),
    ).fetchall()
    gone: set[int] = set()
    for a, b in pairs:
        if a in gone or b in gone:
            continue
        locked = {
            m
            for (m,) in conn.execute(
                "SELECT DISTINCT match_id FROM predictions WHERE locked = 1 AND match_id IN (?, ?)", (a, b)
            )
        }
        if len(locked) == 2:  # dondurulmus tahmin silinemez (CLAUDE.md 0.3); iki kayit kalir
            continue
        keep, drop = (b, a) if b in locked else (a, b)
        _merge_match(conn, keep, drop)
        gone.add(drop)


def _merge_match(conn: sqlite3.Connection, keep: int, drop: int) -> None:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(matches)")]
    k, d = (conn.execute("SELECT * FROM matches WHERE id = ?", (i,)).fetchone() for i in (keep, drop))
    conn.execute("UPDATE matches SET api_id = NULL WHERE id = ?", (drop,))  # UNIQUE: keep'e tasinabilsin
    if k["home_goals"] is None and d["home_goals"] is not None:  # sonuc ve durumu birlikte al
        conn.execute(
            "UPDATE matches SET home_goals = ?, away_goals = ?, status = ? WHERE id = ?",
            (d["home_goals"], d["away_goals"], d["status"], keep),
        )
    if k["home_xg"] is None and d["home_xg"] is not None:
        conn.execute(
            "UPDATE matches SET home_xg = ?, away_xg = ?, xg_source = ? WHERE id = ?",
            (d["home_xg"], d["away_xg"], d["xg_source"], keep),
        )
    skip = {"id", "home_team_id", "away_team_id", "kickoff_utc", "home_goals", "away_goals", "status"}
    skip |= {"home_xg", "away_xg", "xg_source"}
    for c in cols:
        if c not in skip and k[c] is None and d[c] is not None:
            conn.execute(f"UPDATE matches SET {c} = ? WHERE id = ?", (d[c], keep))
    for table in (
        "lineups",
        "player_match_stats",
        "unavailable",
        "odds",
        "predictions",
        "prematch_xi",
        "forecast_history",
    ):
        conn.execute(f"UPDATE OR IGNORE {table} SET match_id = ? WHERE match_id = ?", (keep, drop))
        conn.execute(f"DELETE FROM {table} WHERE match_id = ?", (drop,))
    conn.execute("UPDATE simulations SET match_id = ? WHERE match_id = ?", (keep, drop))
    conn.execute("DELETE FROM matches WHERE id = ?", (drop,))
