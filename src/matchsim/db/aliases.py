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
            for table in ("lineups", "player_match_stats", "unavailable", "odds", "predictions"):
                conn.execute(f"DELETE FROM {table} WHERE match_id = ?", (mid,))
            conn.execute("UPDATE simulations SET match_id = NULL WHERE match_id = ?", (mid,))
            conn.execute("DELETE FROM matches WHERE id = ?", (mid,))
    return len(bad)


_MANUAL_CACHE: tuple[Path, int, int, dict, dict[str, frozenset[str]]] | None = None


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
    if not MANUAL_NAMES.exists():
        return {}, {}
    st = MANUAL_NAMES.stat()
    if _MANUAL_CACHE and _MANUAL_CACHE[:3] == (MANUAL_NAMES, st.st_mtime_ns, st.st_size):
        return _MANUAL_CACHE[3], _MANUAL_CACHE[4]
    data = yaml.safe_load(MANUAL_NAMES.read_text(encoding="utf-8")) or {}
    groups = _build_variant_groups(data)
    _MANUAL_CACHE = (MANUAL_NAMES, st.st_mtime_ns, st.st_size, data, groups)
    return data, groups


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
        "elo": ("team_id",),
        "simulations": ("home_team_id", "away_team_id"),
        "standings_base": ("team_id",),
        "player_match_stats": ("team_id",),
        "unavailable": ("team_id",),
    }.items():
        for col in cols:
            conn.execute(f"UPDATE OR IGNORE {table} SET {col} = ? WHERE {col} = ?", (keep, drop))
    conn.execute(
        "UPDATE teams SET country = coalesce(country, (SELECT country FROM teams WHERE id = ?)) WHERE id = ?",
        (drop, keep),
    )
    conn.execute("DELETE FROM team_aliases WHERE team_id = ?", (drop,))
    for table in ("standings_base", "elo"):  # keep'in ayni turnuva / ayni gun satiri kalir
        conn.execute(f"DELETE FROM {table} WHERE team_id = ?", (drop,))
    conn.execute("DELETE FROM teams WHERE id = ?", (drop,))
    conn.commit()


def _manual_pairs() -> list[tuple[str, str]]:
    """config/team_aliases.yaml'daki butun ad -> kanonik ad eslemeleri (kaynak fark etmez)."""
    data = _manual_data()
    return [(k, v) for m in data.values() for k, v in (m or {}).items() if isinstance(v, str)]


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
        countries = {r["country"] for r in rows if r["country"]}
        for c in countries:
            same = [r for r in rows if r["country"] == c or (r["country"] is None and len(countries) == 1)]
            if len(same) < 2:
                continue
            keep = max(same, key=lambda r: (r["n"], -r["id"]))["id"]
            for r in same:
                if r["id"] != keep:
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
    for table in ("lineups", "player_match_stats", "unavailable", "odds", "predictions"):
        conn.execute(f"UPDATE OR IGNORE {table} SET match_id = ? WHERE match_id = ?", (keep, drop))
        conn.execute(f"DELETE FROM {table} WHERE match_id = ?", (drop,))
    conn.execute("UPDATE simulations SET match_id = ? WHERE match_id = ?", (keep, drop))
    conn.execute("DELETE FROM matches WHERE id = ?", (drop,))
