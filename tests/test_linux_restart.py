import os
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "linux", reason="Linux kurucusu")
@pytest.mark.parametrize("start", [False, True])
def test_current_release_honors_start(tmp_path, start):
    app = tmp_path / "futbolsim/app"
    bindir = app / ".venv/bin"
    bindir.mkdir(parents=True)
    (app / "pyproject.toml").write_text('version = "1.2.3"')
    for name, cmd in [("curl", """echo '{"tag_name":"v1.2.3"}'"""), ("futbolsim", 'touch "$HOME/launched"')]:
        file = bindir / name
        file.write_text("#!/bin/sh\n" + cmd + "\n")
        file.chmod(0o755)
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        XDG_DATA_HOME=str(tmp_path),
        PATH=f"{bindir}:/usr/bin:/bin",
        FUTBOLSIM_TARBALL="https://example.invalid/unused",
    )
    installer = Path(__file__).resolve().parents[1] / "packaging/linux/install.sh"
    subprocess.run(["sh", str(installer), *(["--start"] if start else [])], check=True, env=env)
    for _ in range(50 if start else 3):
        if (tmp_path / "launched").exists():
            break
        time.sleep(0.02)
    assert (tmp_path / "launched").exists() == start
