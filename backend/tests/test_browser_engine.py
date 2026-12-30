"""Tests for BrowserEngine lifecycle, session isolation, concurrency, and cleanup."""

from __future__ import annotations

import asyncio

import pytest

from app.browser import (
    BrowserActions,
    BrowserEngine,
    BrowserEngineError,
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

    # Repeated shutdown must remain safe.
    await engine.shutdown()
    assert engine.is_started is False


async def test_session_creation_and_isolation(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    app_url = f"{demo_server_url}/index.html"
    session_a, session_b = await asyncio.gather(
        browser_engine.create_session(),
        browser_engine.create_session(),
    )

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

    cookies_a = await session_a.context.cookies()
    cookies_b = await session_b.context.cookies()
    assert any(c["name"] == "testmate_demo_session" for c in cookies_a)
    assert all(c["name"] != "testmate_demo_session" for c in cookies_b)

    await actions_b.reload()
    assert await actions_b.is_visible('[data-testid="login-button"]') is True
    assert await actions_b.is_visible('[data-testid="welcome-text"]') is False

    await browser_engine.close_session(session_a.session_id)
    assert browser_engine.list_sessions() == [session_b.session_id]
    assert await actions_b.get_title() == "TestMate Demo App"


async def test_concurrent_unique_sessions_and_bounded_closed_history(
    browser_settings: BrowserSettings,
) -> None:
    async with BrowserEngine(browser_settings, max_closed_history=2) as engine:
        sessions = await asyncio.gather(
            engine.create_session("u1"),
            engine.create_session("u2"),
            engine.create_session("u3"),
        )
        assert set(engine.list_sessions()) == {"u1", "u2", "u3"}

        for sess in sessions:
            await engine.close_session(sess.session_id)

        assert len(engine._closed_session_ids) == 2
        with pytest.raises(InvalidSessionError):
            engine.get_session("u1")
        with pytest.raises(SessionClosedError):
            engine.get_session("u2")
        with pytest.raises(SessionClosedError):
            engine.get_session("u3")


async def test_create_session_failure_releases_reservation_and_cleans_context(
    browser_engine: BrowserEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert browser_engine._browser is not None
    original_new_context = browser_engine._browser.new_context
    created_contexts: list[object] = []

    async def _failing_context(*args: object, **kwargs: object) -> object:
        ctx = await original_new_context(*args, **kwargs)
        created_contexts.append(ctx)

        async def _boom() -> object:
            raise RuntimeError("simulated new_page failure")

        monkeypatch.setattr(ctx, "new_page", _boom)
        return ctx

    monkeypatch.setattr(browser_engine._browser, "new_context", _failing_context)

    with pytest.raises(BrowserEngineError, match="simulated new_page failure"):
        await browser_engine.create_session("retry-id")

    # Reservation was released and orphaned context was closed.
    assert "retry-id" not in browser_engine._reserved_ids
    assert len(created_contexts) == 1

    # Retrying with the same ID after restoring succeeds cleanly.
    monkeypatch.setattr(browser_engine._browser, "new_context", original_new_context)
    session = await browser_engine.create_session("retry-id")
    assert session.session_id == "retry-id"
    assert browser_engine.list_sessions() == ["retry-id"]


async def test_unexpected_page_close_updates_session_state(
    browser_engine: BrowserEngine,
) -> None:
    session = await browser_engine.create_session("external-close")
    await session.page.close()
    await asyncio.sleep(0.05)

    assert session.closed is True
    assert "external-close" not in browser_engine.list_sessions()
    with pytest.raises(SessionClosedError):
        browser_engine.get_session("external-close")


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
