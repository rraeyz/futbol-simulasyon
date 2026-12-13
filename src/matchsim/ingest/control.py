"""Kullanıcı tarafından başlatılan veri güncellemesinin iptal sinyali."""

from threading import Event

_stop = Event()


def reset_stop() -> None:
    _stop.clear()


def request_stop() -> None:
    _stop.set()


def should_stop() -> bool:
    return _stop.is_set()
