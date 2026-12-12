"""Masaustu kisayolunun calistirdigi baslatici.

Arayuz zaten aciksa sadece tarayicida sekme acar; degilse Streamlit'i ve arka plan veri toplayicisini
baslatir, arayuz hazir olunca varsayilan tarayiciyi acar. Kurulu surumde veriler kullanicinin klasorunde
durur (Windows: %LOCALAPPDATA%\\FutbolSim, Linux: ~/.local/share/futbolsim).
"""

import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

PORT = int(os.environ.get("MATCHSIM_PORT", "8501"))
URL = f"http://localhost:{PORT}"


def user_data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FutbolSim"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "futbolsim"


def _alive() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/_stcore/health", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def _collector() -> None:
    from matchsim.db import repo
    from matchsim.ingest import scheduler

    try:
        scheduler.run(repo.connect())
    except Exception as e:  # toplayici hatasi arayuzu kapatmasin
        print(f"toplayici durdu: {e}", file=sys.stderr)


def main() -> None:
    background = "--background" in sys.argv[1:]  # bilgisayar acilinca: tarayici acilmaz, veri toplanir
    if _alive():
        if not background:
            webbrowser.open(URL)
        return
    os.environ.setdefault("MATCHSIM_DATA_DIR", str(user_data_dir() / "data"))
    Path(os.environ["MATCHSIM_DATA_DIR"]).mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(root / "app" / "streamlit_app.py"),
            "--server.port",
            str(PORT),
            "--server.headless",
            "true",
        ],
        cwd=root,
    )
    threading.Thread(target=_collector, daemon=True).start()
    for _ in range(120):
        if _alive():
            if not background:
                webbrowser.open(URL)
            break
        if proc.poll() is not None:
            sys.exit(proc.returncode)
        time.sleep(0.5)
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()


if __name__ == "__main__":
    main()
