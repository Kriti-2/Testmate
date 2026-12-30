"""Tests for BrowserEngine lifecycle, session isolation, and cleanup."""

from __future__ import annotations

import asyncio

import pytest

from app.browser import (
    BrowserActions,
    BrowserEngine,
    InvalidSessionError,
    SessionClosedError,
)
from app.core import BrowserSettings


async def test_browser_startup_and_shutdown(
    browser_settings: BrowserSettings,
) -> None:
    engine = BrowserEngine(browser_settings)
    assert engine.is_started is False

    await engine.start()
    assert engine.is_started is True

    # Starting twice should be idempotent.
    await engine.start()
    assert engine.is_started is True

    session = await engine.create_session("startup-check")
    assert session.session_id == "startup-check"
    assert engine.list_sessions() == ["startup-check"]

    await engine.shutdown()
    assert engine.is_started is False
    assert engine.list_sessions() == []


async def test_session_creation_and_isolation(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    app_url = f"{demo_server_url}/index.html"
    session_a = await browser_engine.create_session()
    session_b = await browser_engine.create_session()

    assert session_a.session_id != session_b.session_id
    assert set(browser_engine.list_sessions()) == {
        session_a.session_id,
        session_b.session_id,
    }

    actions_a = BrowserActions(session_a, browser_settings)
    actions_b = BrowserActions(session_b, browser_settings)

    await asyncio.gather(
        actions_a.navigate(app_url),
        actions_b.navigate(app_url),
    )

    # Log in only inside session A.
    await actions_a.fill('[data-testid="email-input"]', "tester@example.com")
    await actions_a.fill(
        '[data-testid="password-input"]', "demo-pass-123", sensitive=True
    )
    await actions_a.click('[data-testid="login-button"]')
    await actions_a.wait_for_element('[data-testid="welcome-text"]')

    # Confirm cookies and storage stayed completely separate.
    cookies_a = await session_a.context.cookies()
    cookies_b = await session_b.context.cookies()
    assert any(c["name"] == "testmate_demo_session" for c in cookies_a)
    assert all(c["name"] != "testmate_demo_session" for c in cookies_b)

    await actions_b.reload()
    assert await actions_b.is_visible('[data-testid="login-button"]') is True
    assert await actions_b.is_visible('[data-testid="welcome-text"]') is False

    # Closing session A must not affect session B.
    await browser_engine.close_session(session_a.session_id)
    assert browser_engine.list_sessions() == [session_b.session_id]
    assert await actions_b.get_title() == "TestMate Demo App"


async def test_invalid_and_closed_session_handling(
    browser_engine: BrowserEngine,
) -> None:
    with pytest.raises(InvalidSessionError):
        browser_engine.get_session("does-not-exist")

    with pytest.raises(InvalidSessionError):
        await browser_engine.close_session("does-not-exist")

    session = await browser_engine.create_session("to-close")
    await browser_engine.close_session(session.session_id)

    with pytest.raises(SessionClosedError):
        browser_engine.get_session("to-close")

    # Closing an already closed session is safely skipped.
    await browser_engine.close_session("to-close")


async def test_resource_cleanup_after_error(
    browser_settings: BrowserSettings,
) -> None:
    engine = BrowserEngine(browser_settings)
    with pytest.raises(RuntimeError, match="simulated failure"):
        async with engine:
            session = await engine.create_session("cleanup-test")
            assert session.closed is False
            raise RuntimeError("simulated failure")

    assert engine.is_started is False
    assert engine.list_sessions() == []
    assert session.closed is True
