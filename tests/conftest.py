"""Every test gets its own empty database."""

import pytest


@pytest.fixture(autouse=True)
def isolated_database(monkeypatch, tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "test.db"
    monkeypatch.setenv("CBIQ_DB_PATH", str(path))
    return path
