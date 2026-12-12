"""Futbol mac simulasyon motoru."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("matchsim")  # pyproject.toml'daki surum; kurulumda uv sync yazar
except PackageNotFoundError:
    __version__ = "0.0.0"
