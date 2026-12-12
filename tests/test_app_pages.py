"""Bos veritabaniyla (yeni kurulum) sayfalar cokmemeli, kullaniciya ne yapacagini soylemeli."""

import pytest
from streamlit.testing.v1 import AppTest

from matchsim import config


@pytest.mark.parametrize("page", ["sezon", "performans", "turnuva", "veri_durumu"])
def test_pages_on_empty_database(tmp_path, monkeypatch, page):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bos.sqlite")
    monkeypatch.syspath_prepend(str(config.ROOT / "app"))  # sayfalarin ortak modulu (ui)
    at = AppTest.from_file(f"../app/views/{page}.py", default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.info, "bos veride bilgi notu gosterilmeli"
