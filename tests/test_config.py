import stat

import pytest

from benchlab import config
from benchlab.config import BackendConfig, Settings, load_settings, save_settings


@pytest.fixture(autouse=True)
def own_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "benchlab.toml")
    return tmp_path / "benchlab.toml"


def test_round_trip(own_file):
    server = BackendConfig("my server", "openai", "http://pc:1", 'k"e\\y', hardware={"gpu": "2 × “9”", "ram_gb": 8})
    s = Settings(backends=[server], effort={"low": 512}, limits={"speed": [200, 100, 50], "time": {"light": [1, 2.5]}},
                 hardware={"gpu": "RTX “9”", "ram_gb": 64},
                 profiles={"mine": {"label": "Mi\nne", "needle_sizes": [1, 2], "counts": {"arc": 3, "bbh": "all"}}})
    save_settings(s)
    own_file.chmod(0o644)       # as after copying the example by hand
    back = load_settings()
    assert (back.backends, back.limits, back.effort, back.hardware, back.profiles) == \
        (s.backends, s.limits, s.effort, s.hardware, s.profiles)
    assert stat.S_IMODE(own_file.stat().st_mode) == 0o600


def test_values_from_the_environment_are_never_saved(own_file, monkeypatch):
    save_settings(Settings(backends=[BackendConfig("studio", "unsloth", "http://a:1")]))
    monkeypatch.setenv("BENCHLAB_STUDIO_API_KEY", "secret")
    monkeypatch.setenv("BENCHLAB_STUDIO_URL", "http://b:2")
    s = load_settings()
    assert (s.backends[0].api_key, s.backends[0].base_url) == ("secret", "http://b:2")
    s.backends[0].load_timeout = 5
    save_settings(s)
    assert "secret" not in own_file.read_text() and "http://a:1" in own_file.read_text()


def test_a_key_without_a_server_name_stays_on_this_computer(own_file, monkeypatch):
    monkeypatch.setenv("UNSLOTH_API_KEY", "secret")
    save_settings(Settings(backends=[BackendConfig("here", "unsloth", "http://127.0.0.1:8888"),
                                     BackendConfig("there", "unsloth", "http://studio.example:8888")]))
    assert [b.api_key for b in load_settings().backends] == ["secret", ""]


def test_hand_written_general_settings_survive(own_file):
    own_file.write_text('[general]\ndb_path = "/tmp/lb-test/x.sqlite"\nport = 9000\nallowed_hosts = ["pc.lan"]\n')
    save_settings(load_settings())
    s = load_settings()
    assert (str(s.db_path), s.port, s.allowed_hosts) == ("/tmp/lb-test/x.sqlite", 9000, ["pc.lan"])


def test_a_failed_save_keeps_the_old_file(own_file, monkeypatch):
    save_settings(Settings())
    before = own_file.read_text()
    monkeypatch.setattr(config.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        save_settings(Settings(port=1))
    assert own_file.read_text() == before
    assert [p.name for p in own_file.parent.iterdir()] == ["benchlab.toml"]


def test_files_from_when_it_was_called_localbench_are_used(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(config, "HOME", home)
    monkeypatch.setattr(config, "CONFIG_PATH", home / "benchlab.toml")
    (home / "results").mkdir(parents=True)
    (home / "localbench.toml").write_text('[general]\nport = 9999\n')
    (home / "results" / "localbench.sqlite").write_text("the old results")
    assert load_settings().port == 9999
    assert sorted(p.name for p in home.rglob("*.*")) == ["benchlab.sqlite", "benchlab.toml"]
    (home / "localbench.toml").write_text('[general]\nport = 1\n')     # never over the ones in use
    assert load_settings().port == 9999
