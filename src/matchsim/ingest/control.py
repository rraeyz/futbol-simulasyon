"""Kullanıcı tarafından başlatılan veri güncellemesinin iptal sinyali."""

from threading import Event

_stop = Event()


def reset_stop() -> None:
    _stop.clear()


def request_stop() -> None:
    _stop.set()


def should_stop() -> bool:
    return _stop.is_set()


def wait_stop(seconds: float) -> bool:
    """`seconds` kadar bekler; bekleme sirasinda durdurma sinyali gelirse aninda True doner."""
    return _stop.wait(timeout=max(0.0, float(seconds)))
