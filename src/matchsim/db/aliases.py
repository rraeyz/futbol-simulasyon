"""Kaynak isim/ID -> ic team_id. Eslesmeyen isim asla sessizce NULL olmaz."""

import difflib
import re
import sqlite3
import unicodedata
from pathlib import Path

import yaml

TR_MAP = str.maketrans("ıİşŞğĞçÇöÖüÜ", "iIsSgGcCoOuU")
# Kulup adlarinda ayirt edici olmayan ekler.
NOISE = re.compile(r"\b(fk|sk|jk|as|ac|fc|cf|afc|spor kulubu|kulubu)\b")


class UnmatchedTeamsError(LookupError):
    def __init__(self, source: str, unmatched: dict[str, list[str]]):
        self.source, self.unmatched = source, unmatched
        lines = [f"  {k!r} -> oneri: {v or '-'}" for k, v in unmatched.items()]
        super().__init__(
            f"{source}: {len(unmatched)} takim eslesmedi. config/team_aliases.yaml'a elle ekleyin:\n"
            + "\n".join(lines)
        )


def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.translate(TR_MAP)).encode("ascii", "ignore").decode()
    s = NOISE.sub(" ", s.lower().replace(".", ""))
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


def ensure_api_football_team(conn: sqlite3.Connection, api_id: int, name: str, country: str | None) -> int:
    """API-Football kimlikleri ana kimlik uzayidir: bilinmeyen takim burada olusturulur."""
    team_id = lookup(conn, "api_football", api_id)
    if team_id is not None and country:  # Avrupa macindan ulkesiz gelen takim yerel ligle tamamlanir
        conn.execute("UPDATE teams SET country = coalesce(country, ?) WHERE id = ?", (country, team_id))
    if team_id is None:
        team_id = conn.execute("INSERT INTO teams (name, country) VALUES (?, ?)", (name, country)).lastrowid
        add(conn, team_id, "api_football", api_id)
    return team_id


def load_manual(conn: sqlite3.Connection, path: Path) -> None:
    """config/team_aliases.yaml: {kaynak: {kaynak_adi: api_football_takim_id}}."""
    if not path.exists():
        return
    for source, mapping in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).items():
        for key, api_id in (mapping or {}).items():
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
