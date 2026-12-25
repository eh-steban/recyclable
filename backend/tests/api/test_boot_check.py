"""Tests for the lifespan boot check (_check_boot_config).

The function reads the environment itself, not the settings object, so the
tests set and unset the variables there.
"""

import pytest

from src.main import _check_boot_config


@pytest.mark.parametrize("value", [None, ""])
def test_boot_check_raises_on_missing_database_url(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", value)

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        _check_boot_config()


def test_the_service_starts_without_an_anthropic_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pw@host/db")

    _check_boot_config()
