"""Regression tests for Phase 2.5 reliability, concurrency, and privacy fixes."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
from pathlib import Path
import threading

import pytest

from app.browser import (
    BrowserActions,
    BrowserEngine,
    BrowserObserver,
    DisallowedOriginError,
    ElementRef,
    StaleElementError,
)
from app.core import (
    BrowserSettings,
    ConfigurationError,
    load_settings,
    sanitise_details,
    sanitise_text,
    sanitise_url,
)


@contextmanager
def _run_secondary_local_server() -> Iterator[tuple[str, str]]:
    """Run a local HTTP fixture server on a separate port for origin tests."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/blocked"):
                body = (
                    b"<html><title>Blocked Local Origin</title>"
                    b"<body>BLOCKED_BODY</body></html>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{port}"
        yield origin, f"{origin}/blocked"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def test_stale_bare_and_old_version_refs_cannot_target_new_element(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    """Old observation refs must never resolve to elements in a newer snapshot."""
    session = await browser_engine.create_session()
    observer = BrowserObserver(session)
    actions = BrowserActions(session, browser_settings, observer=observer)

    await actions.navigate(f"{demo_server_url}/index.html")
    obs_login = await observer.observe()
    first_login_id = int(obs_login["elements"][0]["id"])
    old_ref = ElementRef(**obs_login["elements"][0]["ref"])

    await actions.fill('[data-testid="email-input"]', "tester@example.com")
    await actions.fill(
        '[data-testid="password-input"]', "demo-pass-123", sensitive=True
    )
    await actions.click('[data-testid="login-button"]')
    await actions.wait_for_element('[data-testid="welcome-text"]')

    obs_dashboard = await observer.observe()
    assert obs_dashboard["observation_id"] > obs_login["observation_id"]

    # Both bare integer IDs and outdated ElementRefs must raise StaleElementError.
    with pytest.raises(StaleElementError):
        observer.get_locator(first_login_id)  # type: ignore[arg-type]

    with pytest.raises(StaleElementError):
        await actions.click(old_ref)


async def test_concurrent_duplicate_session_ids_only_one_succeeds(
    browser_engine: BrowserEngine,
) -> None:
    """Only one concurrent create_session call may win a duplicate explicit ID."""
    results = await asyncio.gather(
        browser_engine.create_session("dup-session"),
        browser_engine.create_session("dup-session"),
        return_exceptions=True,
    )

    successes = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, BaseException)]

    assert len(successes) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], ValueError)
    assert browser_engine.list_sessions() == ["dup-session"]


async def test_url_query_and_fragment_are_redacted_from_observation_and_logs(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Query parameters, fragments, and tokens must never appear in logs/observations."""
    session = await browser_engine.create_session()
    observer = BrowserObserver(session)
    actions = BrowserActions(session, browser_settings, observer=observer)
    caplog.set_level(logging.INFO)

    sensitive_url = (
        f"{demo_server_url}/index.html"
        "?token=synthetic-query-token&user=alice@example.com#secret-fragment"
    )
    await actions.navigate(sensitive_url)
    observation = await observer.observe()
    exposed_url = await actions.get_url()
    await actions.press_key("a", sensitive=True)
    await actions.press_key("p")

    for leaked in (
        "synthetic-query-token",
        "alice@example.com",
        "secret-fragment",
        "key_name='a'",
        "key_name='p'",
    ):
        assert leaked not in observation["url"]
        assert leaked not in exposed_url
        assert leaked not in caplog.text


async def test_origin_policy_blocks_unapproved_link_redirect_form_and_popup(
    tmp_path: Path,
) -> None:
    """Unapproved local origins must be blocked beyond initial actions.navigate."""
    with _run_secondary_local_server() as (blocked_origin, blocked_url):

        class PolicyHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", blocked_url)
                    self.end_headers()
                    return
                html = (
                    "<html><title>Policy</title><body>"
                    f'<a id="bad-link" href="{blocked_url}">Bad Link</a>'
                    f'<form id="bad-form" action="{blocked_url}" method="GET">'
                    '<button id="bad-submit" type="submit">Submit</button></form>'
                    f'<button id="bad-popup" type="button" '
                    f'onclick="window.open(\'{blocked_url}\')">Popup</button>'
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)

        policy_server = ThreadingHTTPServer(("127.0.0.1", 0), PolicyHandler)
        policy_origin = f"http://127.0.0.1:{policy_server.server_address[1]}"
        t = threading.Thread(target=policy_server.serve_forever, daemon=True)
        t.start()
        try:
            strict_settings = BrowserSettings(
                headless=True,
                browser_timeout=3_000,
                navigation_timeout=5_000,
                screenshot_directory=tmp_path / "shots",
                allowed_test_origins=(policy_origin,),
            )
            async with BrowserEngine(strict_settings) as engine:
                session = await engine.create_session()
                actions = BrowserActions(session, strict_settings)

                # Redirect to unapproved origin must be blocked.
                with pytest.raises(DisallowedOriginError):
                    await actions.navigate(f"{policy_origin}/redirect")

                # Link click to unapproved origin must be blocked.
                await actions.navigate(f"{policy_origin}/")
                await session.page.click("#bad-link")
                await session.page.wait_for_timeout(200)
                assert "BLOCKED_BODY" not in await session.page.content()
                assert blocked_origin not in session.page.url

                # Form submission to unapproved origin must be blocked.
                await actions.navigate(f"{policy_origin}/")
                await session.page.click("#bad-submit")
                await session.page.wait_for_timeout(200)
                assert "BLOCKED_BODY" not in await session.page.content()
                assert blocked_origin not in session.page.url

                # Popup to unapproved origin must not load blocked content.
                await actions.navigate(f"{policy_origin}/")
                await session.page.click("#bad-popup")
                await session.page.wait_for_timeout(300)
                for open_page in session.context.pages:
                    if not open_page.is_closed():
                        assert blocked_origin not in open_page.url
        finally:
            policy_server.shutdown()
            policy_server.server_close()
            t.join(timeout=5)


def test_config_rejects_origins_with_userinfo_path_query_or_bad_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ALLOWED_TEST_ORIGINS must accept only clean scheme://host[:port] origins."""
    bad_origins = [
        "http://user:pass@127.0.0.1",
        "http://127.0.0.1/some-path",
        "http://127.0.0.1?token=abc",
        "http://127.0.0.1#frag",
        "http://127.0.0.1:99999",
    ]
    for bad in bad_origins:
        monkeypatch.setenv("ALLOWED_TEST_ORIGINS", bad)
        with pytest.raises(ConfigurationError):
            load_settings(env_file=tmp_path / "missing.env")


def test_privacy_helpers_redact_urls_tokens_and_emails() -> None:
    """Verify centralised privacy sanitisation keeps structure while redacting."""
    assert (
        sanitise_url("http://user:pass@127.0.0.1:8080/login?token=abc#hash")
        == "http://127.0.0.1:8080/login"
    )
    assert sanitise_url("javascript:alert(1)") == "<javascript-url>"
    assert sanitise_url("about:blank") == "about:blank"

    raw = (
        "Failed calling https://example.local/cb?code=123 with "
        "Authorization: Bearer abc.def.ghi and email user@example.com "
        "password=hunter2"
    )
    cleaned = sanitise_text(raw)
    assert "code=123" not in cleaned
    assert "abc.def.ghi" not in cleaned
    assert "user@example.com" not in cleaned
    assert "hunter2" not in cleaned

    safe_details = sanitise_details(
        {
            "url": "http://127.0.0.1:3000/home?session=xyz",
            "password": "secret-value",
            "value_length": 12,
        }
    )
    assert safe_details["url"] == "http://127.0.0.1:3000/home"
    assert safe_details["password"] == "<redacted>"
    assert safe_details["value_length"] == 12
