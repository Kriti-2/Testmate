"""Centralised approved-origin validation and context navigation guards."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from urllib.parse import urljoin, urlparse

from playwright.async_api import BrowserContext, Frame, Page, Route

from app.browser.exceptions import DisallowedOriginError
from app.core.logging_config import log_browser_event
from app.core.privacy import sanitise_url

logger = logging.getLogger(__name__)

_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def is_url_allowed(url: str, allowed_origins: tuple[str, ...]) -> bool:
    """Return True if `url` uses http(s) and matches an approved origin.

    An origin configured without an explicit port (for example
    `http://127.0.0.1`) allows any port on that scheme and host. An origin
    with an explicit port (for example `http://localhost:3000`) allows only
    that exact port.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return False

    target_scheme = parsed.scheme.lower()
    if target_scheme not in {"http", "https"} or not parsed.hostname:
        return False

    if parsed.username is not None or parsed.password is not None:
        return False

    target_host = parsed.hostname.lower()
    try:
        target_port = parsed.port
    except ValueError:
        return False

    for origin in allowed_origins:
        allowed = urlparse(origin)
        if not allowed.hostname:
            continue
        if allowed.scheme.lower() != target_scheme:
            continue
        if allowed.hostname.lower() != target_host:
            continue
        if allowed.port is not None and allowed.port != target_port:
            continue
        return True

    return False


def validate_navigation_url(
    url: str,
    allowed_origins: tuple[str, ...],
    *,
    session_id: str | None = None,
) -> None:
    """Raise DisallowedOriginError if `url` is outside `allowed_origins`."""
    if is_url_allowed(url, allowed_origins):
        return

    safe_url = sanitise_url(url)
    err_msg = (
        f"Refused to navigate to disallowed URL {safe_url!r}. "
        f"Allowed origins: {allowed_origins}"
    )
    log_browser_event(
        logger,
        logging.WARNING,
        session_id=session_id,
        action="navigation_guard",
        status="blocked",
        error=err_msg,
    )
    raise DisallowedOriginError(err_msg)


async def install_navigation_guard(
    context: BrowserContext,
    allowed_origins: tuple[str, ...],
    *,
    session_id: str,
    on_blocked: Callable[[str], None] | None = None,
) -> None:
    """Enforce allowed origins across navigations, redirects, forms, and popups.

    This is an application-level guard using Playwright's BrowserContext route
    API. For stronger isolation against untrusted targets, combine it with OS
    or container network firewall rules.
    """
    background_tasks: set[asyncio.Task[None]] = set()

    def _record_blocked(action: str, raw_url: str, **details: object) -> None:
        safe_url = sanitise_url(raw_url)
        if on_blocked is not None:
            on_blocked(safe_url)
        log_browser_event(
            logger,
            logging.WARNING,
            session_id=session_id,
            action=action,
            status="blocked",
            details={"url": safe_url, **details},
        )

    async def _guard_route(route: Route) -> None:
        request = route.request
        url = request.url

        if not request.is_navigation_request():
            await route.continue_()
            return

        if not is_url_allowed(url, allowed_origins):
            _record_blocked(
                "navigation_guard", url, resource_type=request.resource_type
            )
            await route.fulfill(status=204, body=b"")
            return

        try:
            response = await route.fetch(max_redirects=0)
        except Exception:
            await route.abort("failed")
            return

        if response.status in _REDIRECT_STATUSES:
            location = response.headers.get("location")
            if location:
                target_url = urljoin(url, location)
                if not is_url_allowed(target_url, allowed_origins):
                    _record_blocked(
                        "navigation_redirect_guard",
                        target_url,
                        status_code=response.status,
                    )
                    await route.fulfill(status=204, body=b"")
                    return

        await route.fulfill(response=response)

    def _close_popup_safely(popup: Page) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _close() -> None:
            if not popup.is_closed():
                try:
                    await popup.close()
                except Exception:
                    return

        task = loop.create_task(_close())
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)

    def _guard_popup(page: Page) -> None:
        def _on_frame_navigated(frame: Frame) -> None:
            if frame != page.main_frame:
                return
            current_url = frame.url
            if current_url in {"", "about:blank"}:
                return
            if not is_url_allowed(current_url, allowed_origins):
                _record_blocked("popup_guard", current_url)
                _close_popup_safely(page)

        page.on("framenavigated", _on_frame_navigated)

    await context.route("**/*", _guard_route)
    context.on("page", _guard_popup)
