"""Tests for environment configuration and approved-origin validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.browser import is_url_allowed
from app.core import ConfigurationError, load_settings


def test_load_settings_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for var in (
        "HEADLESS",
        "BROWSER_TIMEOUT",
        "NAVIGATION_TIMEOUT",
        "VIEWPORT_WIDTH",
        "VIEWPORT_HEIGHT",
        "SCREENSHOT_DIRECTORY",
        "ALLOWED_TEST_ORIGINS",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = load_settings(env_file=tmp_path / "missing.env")

    assert settings.headless is True
    assert settings.browser_timeout == 10_000
    assert settings.navigation_timeout == 30_000
    assert settings.viewport_width == 1280
    assert settings.viewport_height == 720
    assert settings.allowed_test_origins == ("http://127.0.0.1", "http://localhost")
    assert settings.log_level == "INFO"


def test_load_settings_reads_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for var in (
        "HEADLESS",
        "BROWSER_TIMEOUT",
        "NAVIGATION_TIMEOUT",
        "VIEWPORT_WIDTH",
        "VIEWPORT_HEIGHT",
        "SCREENSHOT_DIRECTORY",
        "ALLOWED_TEST_ORIGINS",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(var, raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "HEADLESS=false",
                "BROWSER_TIMEOUT=4500",
                "NAVIGATION_TIMEOUT=15000",
                "VIEWPORT_WIDTH=1024",
                "VIEWPORT_HEIGHT=600",
                "SCREENSHOT_DIRECTORY=custom_shots",
                "ALLOWED_TEST_ORIGINS=http://127.0.0.1:8000,http://localhost:3000",
                "LOG_LEVEL=debug",
            ]
        ),
        encoding="utf-8",
    )

    settings = load_settings(env_file=env_file)

    assert settings.headless is False
    assert settings.browser_timeout == 4500
    assert settings.navigation_timeout == 15000
    assert settings.viewport_width == 1024
    assert settings.viewport_height == 600
    assert settings.screenshot_directory.name == "custom_shots"
    assert settings.allowed_test_origins == (
        "http://127.0.0.1:8000",
        "http://localhost:3000",
    )
    assert settings.log_level == "DEBUG"


def test_load_settings_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HEADLESS", "maybe")
    with pytest.raises(ConfigurationError, match="HEADLESS"):
        load_settings(env_file=tmp_path / "missing.env")

    monkeypatch.setenv("HEADLESS", "true")
    monkeypatch.setenv("BROWSER_TIMEOUT", "-10")
    with pytest.raises(ConfigurationError, match="BROWSER_TIMEOUT"):
        load_settings(env_file=tmp_path / "missing.env")

    monkeypatch.setenv("BROWSER_TIMEOUT", "5000")
    monkeypatch.setenv("ALLOWED_TEST_ORIGINS", "ftp://example.com")
    with pytest.raises(ConfigurationError, match="ALLOWED_TEST_ORIGINS"):
        load_settings(env_file=tmp_path / "missing.env")


def test_is_url_allowed_enforces_local_origins() -> None:
    origins = ("http://127.0.0.1", "http://localhost:3000")

    assert is_url_allowed("http://127.0.0.1:54321/index.html", origins) is True
    assert is_url_allowed("http://localhost:3000/login", origins) is True
    assert is_url_allowed("http://localhost:4000/login", origins) is False
    assert is_url_allowed("https://example.com", origins) is False
    assert is_url_allowed("file:///C:/secret.txt", origins) is False
    assert is_url_allowed("javascript:alert(1)", origins) is False
    assert is_url_allowed("data:text/html,<p>hi</p>", origins) is False
