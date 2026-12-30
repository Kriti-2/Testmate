"""Reusable, auto-waiting asynchronous browser actions built on Playwright."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
import uuid

from playwright.async_api import (
    Error as PlaywrightError,
    Locator,
    TimeoutError as PlaywrightTimeoutError,
)

from app.browser.exceptions import (
    BrowserActionTimeoutError,
    BrowserNavigationError,
    DisallowedOriginError,
    ElementNotFoundError,
    StaleElementError,
)
from app.browser.observer import BrowserObserver
from app.browser.sessions import BrowserSession
from app.core.config import BrowserSettings, load_settings
from app.core.logging_config import log_browser_event

logger = logging.getLogger(__name__)

Target = str | Locator | int
WaitUntilState = Literal["commit", "domcontentloaded", "load", "networkidle"]
ElementWaitState = Literal["attached", "detached", "hidden", "visible"]


def is_url_allowed(url: str, allowed_origins: tuple[str, ...]) -> bool:
    """Return True if `url` uses http(s) and matches an approved origin.

    An origin configured without an explicit port (for example
    `http://127.0.0.1`) allows any port on that scheme and host. An origin
    with an explicit port (for example `http://localhost:3000`) allows only
    that exact port.
    """
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return False

    target_scheme = parsed.scheme.lower()
    target_host = parsed.hostname.lower()
    target_port = parsed.port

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


class BrowserActions:
    """High-level Playwright actions bound to one BrowserSession.

    Prefer passing Playwright locators (such as `page.get_by_role(...)`),
    accessible Playwright selectors (such as `role=button[name="Login"]`), or
    integer element IDs returned by `BrowserObserver.observe()`.
    """

    def __init__(
        self,
        session: BrowserSession,
        settings: BrowserSettings | None = None,
        observer: BrowserObserver | None = None,
    ) -> None:
        """Create actions bound to a session, settings, and optional observer."""
        self._session = session
        self._settings = settings if settings is not None else load_settings()
        self._observer = observer

    def _effective_timeout(self, timeout: int | None) -> int:
        return (
            timeout if timeout is not None else self._settings.browser_timeout
        )

    def _resolve_locator(self, target: Target) -> tuple[Locator, bool]:
        """Resolve a selector string, Locator, or observation ID.

        Returns a `(locator, from_observation)` pair so error handling can
        report `StaleElementError` when an observed element disappears.
        """
        if isinstance(target, int):
            if self._observer is None:
                raise ValueError(
                    "Cannot resolve an integer observation ID without attaching "
                    "a BrowserObserver to BrowserActions."
                )
            return self._observer.get_locator(target), True

        if isinstance(target, str):
            return self._session.page.locator(target), False

        return target, False

    def _describe_target(self, target: Target) -> str:
        if isinstance(target, int):
            return f"obs_id:{target}"
        if isinstance(target, str):
            return target
        return repr(target)

    async def _handle_playwright_timeout(
        self,
        *,
        action: str,
        locator: Locator,
        from_observation: bool,
        target_desc: str,
        timeout_ms: int,
        exc: PlaywrightTimeoutError,
    ) -> None:
        count = 0
        try:
            count = await locator.count()
        except PlaywrightError:
            count = 0

        if count == 0:
            if from_observation:
                err_msg = (
                    f"Observed element {target_desc} is no longer present on "
                    "the page. Call observe() again."
                )
                log_browser_event(
                    logger,
                    logging.ERROR,
                    session_id=self._session.session_id,
                    action=action,
                    status="failure",
                    error=err_msg,
                    details={"target": target_desc},
                )
                raise StaleElementError(err_msg) from exc

            err_msg = (
                f"Element not found for target {target_desc!r} "
                f"within {timeout_ms}ms."
            )
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action=action,
                status="failure",
                error=err_msg,
                details={"target": target_desc},
            )
            raise ElementNotFoundError(err_msg) from exc

        err_msg = (
            f"Action {action!r} on target {target_desc!r} timed out "
            f"after {timeout_ms}ms."
        )
        log_browser_event(
            logger,
            logging.ERROR,
            session_id=self._session.session_id,
            action=action,
            status="failure",
            error=err_msg,
            details={"target": target_desc},
        )
        raise BrowserActionTimeoutError(err_msg) from exc

    async def navigate(
        self,
        url: str,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Navigate the session page to an explicitly approved URL."""
        self._session.ensure_open()

        if not is_url_allowed(url, self._settings.allowed_test_origins):
            err_msg = (
                f"Refused to navigate to disallowed URL {url!r}. "
                f"Allowed origins: {self._settings.allowed_test_origins}"
            )
            log_browser_event(
                logger,
                logging.WARNING,
                session_id=self._session.session_id,
                action="navigate",
                status="blocked",
                error=err_msg,
            )
            raise DisallowedOriginError(err_msg)

        timeout_ms = (
            timeout
            if timeout is not None
            else self._settings.navigation_timeout
        )
        try:
            await self._session.page.goto(
                url, wait_until=wait_until, timeout=timeout_ms
            )
        except PlaywrightTimeoutError as exc:
            err_msg = f"Navigation to {url!r} timed out after {timeout_ms}ms."
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action="navigate",
                status="failure",
                error=err_msg,
            )
            raise BrowserActionTimeoutError(err_msg) from exc
        except PlaywrightError as exc:
            err_msg = f"Navigation to {url!r} failed: {exc}"
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action="navigate",
                status="failure",
                error=err_msg,
            )
            raise BrowserNavigationError(err_msg) from exc

        if self._observer is not None:
            self._observer.invalidate()

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="navigate",
            status="success",
            details={"url": url},
        )

    async def click(self, target: Target, timeout: int | None = None) -> None:
        """Click an element using Playwright auto-waiting."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.click(timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="click",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="click",
            status="success",
            details={"target": target_desc},
        )

    async def fill(
        self,
        target: Target,
        value: str,
        *,
        sensitive: bool = False,
        timeout: int | None = None,
    ) -> None:
        """Fill an input or textarea without ever logging the raw value."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.fill(value, timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="fill",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="fill",
            status="success",
            details={
                "target": target_desc,
                "sensitive": sensitive,
                "value_length": len(value),
            },
        )

    async def clear(self, target: Target, timeout: int | None = None) -> None:
        """Clear an input or textarea field."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.clear(timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="clear",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="clear",
            status="success",
            details={"target": target_desc},
        )

    async def select_option(
        self,
        target: Target,
        *,
        value: str | None = None,
        label: str | None = None,
        index: int | None = None,
        timeout: int | None = None,
    ) -> list[str]:
        """Select a dropdown option by value, visible label, or index."""
        self._session.ensure_open()
        provided = sum(item is not None for item in (value, label, index))
        if provided != 1:
            raise ValueError(
                "Provide exactly one of 'value', 'label', or 'index'."
            )

        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            selected = await locator.select_option(
                value=value, label=label, index=index, timeout=timeout_ms
            )
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="select_option",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )
            return []

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="select_option",
            status="success",
            details={"target": target_desc, "selected": selected},
        )
        return selected

    async def check(self, target: Target, timeout: int | None = None) -> None:
        """Check a checkbox or radio input."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.check(timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="check",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="check",
            status="success",
            details={"target": target_desc},
        )

    async def uncheck(self, target: Target, timeout: int | None = None) -> None:
        """Uncheck a checkbox input."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.uncheck(timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="uncheck",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="uncheck",
            status="success",
            details={"target": target_desc},
        )

    async def press_key(
        self,
        key: str,
        target: Target | None = None,
        timeout: int | None = None,
    ) -> None:
        """Press a keyboard key on a specific target element or active page."""
        self._session.ensure_open()
        timeout_ms = self._effective_timeout(timeout)

        if target is None:
            await self._session.page.keyboard.press(key)
            log_browser_event(
                logger,
                logging.INFO,
                session_id=self._session.session_id,
                action="press_key",
                status="success",
                details={"key": key},
            )
            return

        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        try:
            await locator.press(key, timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="press_key",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="press_key",
            status="success",
            details={"target": target_desc, "key": key},
        )

    async def scroll(
        self,
        delta_x: int = 0,
        delta_y: int = 500,
        target: Target | None = None,
        timeout: int | None = None,
    ) -> None:
        """Scroll either to an element or by a mouse-wheel offset."""
        self._session.ensure_open()

        if target is not None:
            locator, from_obs = self._resolve_locator(target)
            target_desc = self._describe_target(target)
            timeout_ms = self._effective_timeout(timeout)
            try:
                await locator.scroll_into_view_if_needed(timeout=timeout_ms)
            except PlaywrightTimeoutError as exc:
                await self._handle_playwright_timeout(
                    action="scroll",
                    locator=locator,
                    from_observation=from_obs,
                    target_desc=target_desc,
                    timeout_ms=timeout_ms,
                    exc=exc,
                )
            log_browser_event(
                logger,
                logging.INFO,
                session_id=self._session.session_id,
                action="scroll",
                status="success",
                details={"target": target_desc},
            )
            return

        await self._session.page.mouse.wheel(delta_x, delta_y)
        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="scroll",
            status="success",
            details={"delta_x": delta_x, "delta_y": delta_y},
        )

    async def hover(self, target: Target, timeout: int | None = None) -> None:
        """Move the mouse pointer over a target element."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.hover(timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="hover",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="hover",
            status="success",
            details={"target": target_desc},
        )

    async def get_text(self, target: Target, timeout: int | None = None) -> str:
        """Read the visible text content of an element."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            text = await locator.inner_text(timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="get_text",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )
            return ""

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="get_text",
            status="success",
            details={"target": target_desc, "length": len(text)},
        )
        return text

    async def get_url(self) -> str:
        """Return the current page URL."""
        self._session.ensure_open()
        return self._session.page.url

    async def get_title(self) -> str:
        """Return the current page title."""
        self._session.ensure_open()
        return await self._session.page.title()

    async def wait_for_element(
        self,
        target: Target,
        state: ElementWaitState = "visible",
        timeout: int | None = None,
    ) -> None:
        """Wait for an element to reach a given Playwright visibility state."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            await locator.wait_for(state=state, timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._handle_playwright_timeout(
                action="wait_for_element",
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="wait_for_element",
            status="success",
            details={"target": target_desc, "state": state},
        )

    async def is_visible(
        self, target: Target, timeout: int | None = None
    ) -> bool:
        """Return True if the target element is currently visible."""
        self._session.ensure_open()
        locator, _ = self._resolve_locator(target)
        timeout_ms = self._effective_timeout(timeout)
        return await locator.is_visible(timeout=timeout_ms)

    async def take_screenshot(
        self, filename: str | None = None, full_page: bool = False
    ) -> Path:
        """Save a PNG screenshot inside the configured screenshot directory."""
        self._session.ensure_open()
        screenshot_dir = self._settings.screenshot_directory.resolve()
        screenshot_dir.mkdir(parents=True, exist_ok=True)

        if filename is None:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            safe_name = (
                f"{self._session.session_id}-{timestamp}"
                f"-{uuid.uuid4().hex[:6]}.png"
            )
        else:
            candidate = Path(filename)
            if candidate.is_absolute() or candidate.name != filename:
                raise ValueError(
                    "Screenshot filename must be a plain file name without "
                    f"directory traversal, got {filename!r}."
                )
            safe_name = (
                candidate.name
                if candidate.suffix.lower() == ".png"
                else f"{candidate.name}.png"
            )

        output_path = (screenshot_dir / safe_name).resolve()
        if screenshot_dir not in output_path.parents:
            raise ValueError(
                f"Screenshot path escapes configured directory: {output_path}"
            )

        await self._session.page.screenshot(
            path=str(output_path), full_page=full_page
        )
        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="take_screenshot",
            status="success",
            details={"path": str(output_path)},
        )
        return output_path

    async def reload(
        self,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Reload the current page."""
        self._session.ensure_open()
        timeout_ms = (
            timeout
            if timeout is not None
            else self._settings.navigation_timeout
        )
        try:
            await self._session.page.reload(
                wait_until=wait_until, timeout=timeout_ms
            )
        except PlaywrightTimeoutError as exc:
            err_msg = f"Page reload timed out after {timeout_ms}ms."
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action="reload",
                status="failure",
                error=err_msg,
            )
            raise BrowserActionTimeoutError(err_msg) from exc
        except PlaywrightError as exc:
            err_msg = f"Page reload failed: {exc}"
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action="reload",
                status="failure",
                error=err_msg,
            )
            raise BrowserNavigationError(err_msg) from exc

        if self._observer is not None:
            self._observer.invalidate()

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="reload",
            status="success",
        )

    async def go_back(
        self,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Navigate backwards in the session history stack."""
        self._session.ensure_open()
        timeout_ms = (
            timeout
            if timeout is not None
            else self._settings.navigation_timeout
        )
        try:
            await self._session.page.go_back(
                wait_until=wait_until, timeout=timeout_ms
            )
        except PlaywrightTimeoutError as exc:
            raise BrowserActionTimeoutError(
                f"Navigating back timed out after {timeout_ms}ms."
            ) from exc
        except PlaywrightError as exc:
            raise BrowserNavigationError(
                f"Navigating back failed: {exc}"
            ) from exc

        if self._observer is not None:
            self._observer.invalidate()

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="go_back",
            status="success",
        )

    async def go_forward(
        self,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Navigate forwards in the session history stack."""
        self._session.ensure_open()
        timeout_ms = (
            timeout
            if timeout is not None
            else self._settings.navigation_timeout
        )
        try:
            await self._session.page.go_forward(
                wait_until=wait_until, timeout=timeout_ms
            )
        except PlaywrightTimeoutError as exc:
            raise BrowserActionTimeoutError(
                f"Navigating forward timed out after {timeout_ms}ms."
            ) from exc
        except PlaywrightError as exc:
            raise BrowserNavigationError(
                f"Navigating forward failed: {exc}"
            ) from exc

        if self._observer is not None:
            self._observer.invalidate()

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="go_forward",
            status="success",
        )
