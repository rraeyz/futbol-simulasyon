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


def _tab_watcher_code(close_with_tab: bool, sleep_s: float) -> str:
    return (
        "import time, types\n"
        "import streamlit.runtime as rt\n"
        "mgr = types.SimpleNamespace(num_active_sessions=lambda: 0)\n"
        "rt.Runtime.instance = staticmethod(lambda: types.SimpleNamespace(_session_mgr=mgr))\n"
        "from matchsim import config, updater\n"
        f"config.settings = lambda: {{'app': {{'close_with_tab': {close_with_tab}}}}}\n"
        "updater.watch_tabs(idle_s=0.5, every_s=0.1)\n"
        f"time.sleep({sleep_s})\n"
    )


def test_closing_last_tab_stops_process():
    # ayar aciksa: hic sekme bagli degilken (oturum sayisi 0) bekleme suresi dolunca surec kapanir
    assert _ends_within(_tab_watcher_code(True, 30), 20) != 0


def test_default_keeps_collecting_after_last_tab():
    # varsayilan: sekme kapaninca program arka planda veri toplamaya devam eder
    from matchsim import config

    assert config.settings()["app"]["close_with_tab"] is False
    assert _ends_within(_tab_watcher_code(False, 3), 20) == 0  # uyku bitene kadar yasadi, kendisi cikti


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


def test_autostart_file_written_and_removed(monkeypatch, tmp_path):
    from matchsim import updater

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert not updater.autostart_enabled()
    updater.set_autostart(True)
    assert updater.autostart_enabled() and "--background" in updater._autostart_file().read_text("utf-8")
    updater.set_autostart(False)
    assert not updater.autostart_enabled()


def test_background_start_does_not_open_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(launcher, "_alive", lambda: True)  # program zaten acik
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    monkeypatch.setattr(launcher.sys, "argv", ["futbolsim", "--background"])
    launcher.main()
    monkeypatch.setattr(launcher.sys, "argv", ["futbolsim"])
    launcher.main()
    assert opened == [launcher.URL]
