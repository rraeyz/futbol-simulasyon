from matchsim import config


def test_local_settings_override_and_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOCAL_SETTINGS_PATH", tmp_path / "s.yaml")
    base = config.settings()["simulation"]["n_match"]
    config.save_local("simulation.n_match", 1234)
    s = config.settings()
    assert s["simulation"]["n_match"] == 1234 and s["simulation"]["seed"]  # diger anahtarlar korunur
    config.reset_local("simulation.n_match")
    assert config.settings()["simulation"]["n_match"] == base
