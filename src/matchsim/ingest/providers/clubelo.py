"""ClubElo CSV API (api.clubelo.com). Ucretsiz; robots.txt otomatik cekmeye izin veriyor.

Bicim (clubelo.com/API): Rank,Club,Country,Level,Elo,From,To
"""

import csv
import io
import sqlite3
from datetime import date

from matchsim.db import aliases
from matchsim.ingest.providers.base import Provider

BASE = "http://api.clubelo.com"  # sunucu yalnizca HTTP sunuyor


def parse(body: bytes) -> list[dict]:
    rows = []
    for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig"))):
        if not r.get("Club"):
            continue
        rows.append(
            {
                "club": r["Club"],
                "country": r["Country"],
                "level": int(r["Level"]) if r["Level"] else None,
                "elo": float(r["Elo"]),
                "from": r["From"],
                "to": r["To"],
            }
        )
    return rows


class ClubElo(Provider):
    source = "clubelo"
    timeout = 60

    def elo(self, on: date | None = None) -> list[dict]:
        """Verilen gundeki tum kulupler (tek istek). Gecmis gunler degismez, onbellege alinir."""
        on = on or date.today()
        body, _ = self.get(f"{BASE}/{on.isoformat()}", cache=on < date.today())
        return parse(body)

    def history(self, club: str) -> list[dict]:
        body, _ = self.get(f"{BASE}/{club.replace(' ', '')}", cache=False)
        return parse(body)


def store_elo(conn: sqlite3.Connection, rows: list[dict], on: date, team_ids: dict[str, int]) -> int:
    """team_ids: aliases.resolve(...) sonucu; eslesmeyen kulup bu noktaya gelemez."""
    conn.executemany(
        "INSERT OR REPLACE INTO elo (team_id, date, elo, source) VALUES (?, ?, ?, 'clubelo')",
        [(team_ids[r["club"]], on.isoformat(), r["elo"]) for r in rows if r["club"] in team_ids],
    )
    conn.commit()
    return len(team_ids)


def coverage(rows: list[dict], wanted: list[str]) -> dict:
    """wanted (takim adlari) ClubElo listesinde var mi? Normalize edilmis tam eslesme."""
    names = {aliases.normalize(r["club"]): r for r in rows}
    found = {w: names[aliases.normalize(w)] for w in wanted if aliases.normalize(w) in names}
    return {"found": found, "missing": [w for w in wanted if w not in found]}
