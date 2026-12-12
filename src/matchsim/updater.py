"""Surum denetimi, uygulama icinden guncelleme ve programi kapatma.

Guncelleme yalnizca kurulu surumde (baslatici MATCHSIM_DATA_DIR'i ayarlar) calisir: Linux'ta kurulum
betigi, Windows'ta kurulum dosyasi sessiz modda indirilip calistirilir; program kapanir, yeni surum
kurulunca kendiliginden yeniden acilir. Veriler ve anahtarlar program klasorunun disinda durur.
"""

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import requests

from matchsim import __version__

REPO = "rraeyz/futbol-simulasyon"
DOWNLOAD = f"https://github.com/{REPO}/releases/latest/download"


def parse(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.lstrip("v").split(".") if x.isdigit())


def latest() -> str | None:
    """GitHub'daki son yayinin surumu; ag hatasinda None."""
    try:
        r = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=5)
        r.raise_for_status()
        return r.json()["tag_name"].lstrip("v")
    except (requests.RequestException, KeyError, ValueError):
        return None


def newer(remote: str | None, local: str = __version__) -> bool:
    return bool(remote) and parse(remote) > parse(local)


def installed() -> bool:
    """Kurulum paketiyle mi calisiyor (gelistirici kopyasi git ile guncellenir)."""
    return "MATCHSIM_DATA_DIR" in os.environ


def _autostart_file() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/FutbolSim.vbs"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart/futbolsim.desktop"


def autostart_enabled() -> bool:
    return _autostart_file().exists()


def set_autostart(on: bool) -> None:
    """Bilgisayar acilinca program tarayici acmadan (--background) baslar ve veri toplar."""
    path = _autostart_file()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    bindir = Path(sys.executable).parent  # programin sanal ortami (.venv/bin ya da .venv\Scripts)
    if sys.platform == "win32":
        exe = bindir / "futbolsim-gui.exe"
        path.write_text(f'CreateObject("WScript.Shell").Run """{exe}"" --background", 0, False\n', "utf-8")
    else:
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=Futbol Maç Simülasyonu (arka plan)\n"
            f"Exec={bindir / 'futbolsim'} --background\nTerminal=false\nX-GNOME-Autostart-enabled=true\n",
            "utf-8",
        )


def shutdown(delay: float = 1.5) -> None:
    """Arayuz sunucusunu kapatir; baslatici da onunla biter (toplayici dahil)."""
    threading.Timer(delay, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()


def start_update() -> None:
    """Kurulumu ayri bir surecte baslatir; bu surec kapandiktan sonra dosyalari degistirir."""
    log = Path(os.environ.get("MATCHSIM_DATA_DIR", tempfile.gettempdir())) / "guncelleme.log"
    out = open(log, "w", encoding="utf-8")  # noqa: SIM115 - ayri surec yazar
    if sys.platform == "win32":
        exe = Path(tempfile.gettempdir()) / "FutbolSim-Kurulum.exe"
        with requests.get(f"{DOWNLOAD}/FutbolSim-Kurulum.exe", stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(exe, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        # program kapansin diye ~3 sn bekle, sonra sessiz kur; /START kurulumdan sonra programi acar
        cmd = f'ping -n 4 127.0.0.1 >nul & "{exe}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /START=1'
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        subprocess.Popen(["cmd", "/c", cmd], creationflags=flags, stdout=out, stderr=out, cwd=Path.home())
    else:
        cmd = f"sleep 3; curl -fsSL {DOWNLOAD}/install.sh | sh -s -- --start"
        # cwd: kurulum program klasorunu silip yeniden kurar; o klasorde baslayan surec yarida kalirdi
        subprocess.Popen(["sh", "-c", cmd], start_new_session=True, stdout=out, stderr=out, cwd=Path.home())
    shutdown()


def watch_tabs(idle_s: float = 60, every_s: float = 10) -> None:
    """Hic tarayici sekmesi bagli degilse idle_s sonra programi kapatir (Ayarlar'dan kapatilabilir).

    Sayfa yenileme ya da kisa kopma kapatmaz; yalnizca kurulu surumde calisir.
    """
    from streamlit.runtime import Runtime

    from matchsim import config

    def loop() -> None:
        empty_since = None
        while True:
            time.sleep(every_s)
            if not config.settings().get("app", {}).get("close_with_tab", False):
                empty_since = None
                continue
            # shortcut: Streamlit'in ic oturum yoneticisi (1.68); surum degisirse testi kirilir
            if Runtime.instance()._session_mgr.num_active_sessions():
                empty_since = None
            elif empty_since is None:
                empty_since = time.monotonic()
            elif time.monotonic() - empty_since >= idle_s:
                os.kill(os.getpid(), signal.SIGTERM)
                return

    threading.Thread(target=loop, daemon=True, name="sekme-izleyici").start()
