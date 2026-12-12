from matchsim.features import lineup_editor as le

SQUAD = [
    {"player_id": 1, "name": "F. Muslera", "position": "GK"},
    {"player_id": 2, "name": "Günay Güvenç", "position": "GK"},
    {"player_id": 3, "name": "D. Sánchez", "position": "DF"},
    {"player_id": 4, "name": "A. Bardakcı", "position": "DF"},
    {"player_id": 5, "name": "M. Icardi", "position": "FW"},
    {"player_id": 6, "name": "V. Osimhen", "position": "FW"},
    {"player_id": 7, "name": "Barış Alper Yılmaz", "position": "FW"},
    {"player_id": 8, "name": "Kerem Aktürkoğlu", "position": "FW"},
    {"player_id": 9, "name": "Kerem Demirbay", "position": "MF"},
]


def test_slots_follow_formation():
    s = le.slots("4-2-3-1")
    assert len(s) == 11 and [x["position"] for x in s].count("GK") == 1
    assert [x["position"] for x in s].count("DF") == 4 and [x["position"] for x in s].count("FW") == 1
    assert all(len(le.slots(f)) == 11 for f in le.FORMATIONS)


def test_check_rules():
    eleven = [SQUAD[0]] + [{"player_id": 100 + i, "name": f"p{i}", "position": "MF"} for i in range(10)]
    assert le.check(eleven) == ([], [])
    errs, _ = le.check([SQUAD[0], SQUAD[1]] + eleven[2:])
    assert any("kaleci" in e for e in errs)
    errs, _ = le.check(eleven[:10] + [eleven[1]])
    assert any("iki kez" in e for e in errs)
    errs, _ = le.check(eleven[:10] + [None])
    assert any("11 oyuncu" in e for e in errs)
    _, warns = le.check(eleven, {101: "Sakatlık"})
    assert warns and "Sakatlık" in warns[0]


def test_match_text_turkish_and_ambiguity():
    rows = le.match_text("1. Muslera\nSanchez, Bardakci\nIcardi\nBarış Alper\nKerem\nZidane", SQUAD)
    got = {r["input"]: (r["status"], r["player"] and r["player"]["player_id"]) for r in rows}
    assert got["Muslera"] == ("ok", 1)
    assert got["Sanchez"] == ("ok", 3) and got["Bardakci"] == ("ok", 4) and got["Icardi"] == ("ok", 5)
    assert got["Barış Alper"] == ("ok", 7)
    assert got["Kerem"][0] in ("belirsiz", "yok")  # iki Kerem: tahminle doldurulmaz
    assert got["Zidane"] == ("yok", None)
