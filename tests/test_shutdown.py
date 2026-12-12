"""Programi kapatma yollari gercek bir surecte denenir (CI'da Windows ve Linux)."""

import subprocess
import sys
import time

import pytest

from matchsim import launcher


def _ends_within(code: str, seconds: float) -> int:
    proc = subprocess.Popen([sys.executable, "-c", code])
    try:
        return proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        proc.kill()
        pytest.fail("surec kendiliginden kapanmadi")


def test_close_button_stops_process():
    # yan menudeki "Programi kapat" dugmesi updater.shutdown cagirir
    rc = _ends_within("import time\nfrom matchsim import updater\nupdater.shutdown(0.2)\ntime.sleep(30)", 15)
    assert rc != 0


def test_closing_last_tab_stops_process():
    # hic sekme bagli degilken (oturum sayisi 0) bekleme suresi dolunca surec kapanir
    code = (
        "import time, types\n"
        "import streamlit.runtime as rt\n"
        "mgr = types.SimpleNamespace(num_active_sessions=lambda: 0)\n"
        "rt.Runtime.instance = staticmethod(lambda: types.SimpleNamespace(_session_mgr=mgr))\n"
        "from matchsim import updater\n"
        "updater.watch_tabs(idle_s=0.5, every_s=0.1)\n"
        "time.sleep(30)\n"
    )
    assert _ends_within(code, 20) != 0


def test_launcher_exits_when_interface_stops(monkeypatch, tmp_path):
    # arayuz sureci bitince baslatici da biter (toplayici artalan is parcacigi, sureci tutmaz)
    monkeypatch.setenv("MATCHSIM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(launcher, "_alive", lambda: False)
    monkeypatch.setattr(launcher, "_collector", lambda: time.sleep(60))
    real_popen = subprocess.Popen
    monkeypatch.setattr(
        launcher.subprocess,
        "Popen",
        lambda *a, **k: real_popen([sys.executable, "-c", "import sys; sys.exit(7)"]),
    )
    start = time.monotonic()
    with pytest.raises(SystemExit) as e:
        launcher.main()
    assert e.value.code == 7 and time.monotonic() - start < 10
