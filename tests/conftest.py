"""Never read or modify the user's saved API settings in tests."""

import pytest

from paperflow import providers


@pytest.fixture(autouse=True)
def isolated_api_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "CONFIG", tmp_path / "private" / "api.json")
    for field in ("BASE", "KEY", "MODEL"):
        monkeypatch.delenv("PAPERFLOW_API_" + field, raising=False)
