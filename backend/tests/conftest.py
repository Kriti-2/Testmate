"""Shared pytest fixtures for TestMate Phase 2 browser tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from app.browser import BrowserEngine
from app.core import BrowserSettings
from tests.fixtures.demo_server import run_demo_server


@pytest.fixture(scope="session")
def demo_server_url() -> Iterator[str]:
    """Serve the local synthetic demo application for the test session."""
    with run_demo_server() as base_url:
        yield base_url


@pytest.fixture
def browser_settings(tmp_path: Path) -> BrowserSettings:
    """Provide fast, deterministic headless settings isolated per test."""
    return BrowserSettings(
        headless=True,
        browser_timeout=3_000,
        navigation_timeout=10_000,
        viewport_width=1280,
        viewport_height=720,
        screenshot_directory=tmp_path / "screenshots",
        allowed_test_origins=("http://127.0.0.1", "http://localhost"),
        log_level="INFO",
    )


@pytest.fixture
async def browser_engine(
    browser_settings: BrowserSettings,
) -> AsyncIterator[BrowserEngine]:
    """Start a headless BrowserEngine and guarantee shutdown after each test."""
    async with BrowserEngine(browser_settings) as engine:
        yield engine
