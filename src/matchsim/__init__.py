"""Futbol maç simülasyon motoru."""

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

_project = Path(__file__).resolve().parents[2] / "pyproject.toml"
if (
    _project.is_file()
    and _project.parent.joinpath("src/matchsim").resolve() == Path(__file__).parent.resolve()
):
    __version__ = tomllib.loads(_project.read_text(encoding="utf-8"))["project"]["version"]
else:
    try:
        __version__ = version("matchsim")
    except PackageNotFoundError:
        __version__ = "0.0.0"
