import tempfile

import pytest


@pytest.fixture(autouse=True)
def no_sentry_dsn(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "")


@pytest.fixture
def temp_dir(tmp_path, monkeypatch):
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder
