import os

import pytest

os.environ.setdefault("RADAR_TODAY", "2026-11-27")
# Tests use only the shared seeds/profile.yaml, never your private profile.local.yaml.
os.environ["RADAR_PROFILE_LOCAL"] = os.devnull
os.environ.pop("RADAR_PROFILE_YAML", None)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_TODAY", "2026-11-27")
    from radar import db, seed

    c = db.connect(tmp_path / "test.db")
    seed.load(c)
    yield c
    c.close()
