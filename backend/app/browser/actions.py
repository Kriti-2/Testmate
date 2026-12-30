"""Reusable, auto-waiting asynchronous browser actions built on Playwright."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Literal, TypeVar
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
from app.browser.navigation import is_url_allowed, validate_navigation_url
from app.browser.observer import BrowserObserver, ElementRef
from app.browser.sessions import BrowserSession
from app.core.config import BrowserSettings, load_settings
from app.core.logging_config import log_browser_event
from app.core.privacy import sanitise_text, sanitise_url

logger = logging.getLogger(__name__)

T = TypeVar("T")
Target = str | Locator | ElementRef
WaitUntilState = Literal["commit", "domcontentloaded", "load", "networkidle"]
ElementWaitState = Literal["attached", "detached", "hidden", "visible"]

_SAFE_LOGGED_KEYS = {
    "Tab",
    "Enter",
    "Escape",
    "ArrowUp",
    "ArrowDown",
    "ArrowLeft",
    "ArrowRight",
    "Backspace",
    "Delete",
    "Home",
    "End",
    "PageUp",
    "PageDown",
    "Space",
}


class BrowserActions:
    """High-level Playwright actions bound to one BrowserSession.

    Prefer passing Playwright locators (such as `page.get_by_role(...)`),
    accessible Playwright selectors (such as `role=button[name="Login"]`), or
    versioned `ElementRef` objects returned by `BrowserObserver.observe()`.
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
        """Resolve a selector string, Locator, or versioned ElementRef."""
        if isinstance(target, int):
            raise StaleElementError(
                "Unversioned integer element IDs are no longer accepted. "
                "Use a versioned ElementRef from BrowserObserver.observe()."
            )

        if isinstance(target, ElementRef):
            if self._observer is None:
                raise ValueError(
                    "Cannot resolve an ElementRef without attaching a "
                    "BrowserObserver to BrowserActions."
                )
            return self._observer.get_locator(target), True

        if isinstance(target, str):
            return self._session.page.locator(target), False

        return target, False

    def _describe_target(self, target: Target) -> str:
        if isinstance(target, ElementRef):
            return (
                f"ref:v{target.observation_id}#{target.element_id}"
            )
        if isinstance(target, str):
            return sanitise_text(target)
        return repr(target)

    async def _raise_timeout_error(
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
                error_cls: type[Exception] = StaleElementError
            else:
                err_msg = (
                    f"Element not found for target {target_desc!r} "
                    f"within {timeout_ms}ms."
                )
                error_cls = ElementNotFoundError
        else:
            err_msg = (
                f"Action {action!r} on target {target_desc!r} timed out "
                f"after {timeout_ms}ms."
            )
            error_cls = BrowserActionTimeoutError

        log_browser_event(
            logger,
            logging.ERROR,
            session_id=self._session.session_id,
            action=action,
            status="failure",
            error=err_msg,
            details={"target": target_desc},
        )
        raise error_cls(err_msg) from exc

    async def _run_locator_action(
        self,
        action: str,
        target: Target,
        operation: Callable[[Locator, int], Awaitable[T]],
        *,
        timeout: int | None = None,
        extra_details: dict[str, Any] | None = None,
    ) -> T:
        """Centralised session check, locator resolution, error mapping, and logging."""
        self._session.ensure_open()
        locator, from_obs = self._resolve_locator(target)
        target_desc = self._describe_target(target)
        timeout_ms = self._effective_timeout(timeout)

        try:
            result = await operation(locator, timeout_ms)
        except PlaywrightTimeoutError as exc:
            await self._raise_timeout_error(
                action=action,
                locator=locator,
                from_observation=from_obs,
                target_desc=target_desc,
                timeout_ms=timeout_ms,
                exc=exc,
            )
            raise AssertionError("unreachable") from exc

        details: dict[str, Any] = {"target": target_desc}
        if extra_details:
            details.update(extra_details)

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action=action,
            status="success",
            details=details,
        )
        return result

    async def _run_navigation_step(
        self,
        action: str,
        operation: Callable[[int], Awaitable[Any]],
        *,
        timeout: int | None = None,
        details: dict[str, Any] | None = None,
        target_url: str | None = None,
    ) -> None:
        """Shared navigation error mapping, observer invalidation, and logging."""
        self._session.ensure_open()
        timeout_ms = (
            timeout
            if timeout is not None
            else self._settings.navigation_timeout
        )
        safe_target = sanitise_url(target_url) if target_url else None
        label = f" to {safe_target!r}" if safe_target else ""

        try:
            await operation(timeout_ms)
        except PlaywrightTimeoutError as exc:
            err_msg = f"Navigation ({action}){label} timed out after {timeout_ms}ms."
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action=action,
                status="failure",
                error=err_msg,
            )
            raise BrowserActionTimeoutError(err_msg) from exc
        except PlaywrightError as exc:
            blocked_url = self._session.last_blocked_url
            if blocked_url is not None or "ERR_BLOCKED_BY_CLIENT" in str(exc):
                blocked = blocked_url or safe_target or "<disallowed-url>"
                raise DisallowedOriginError(
                    f"Navigation blocked by origin policy: {blocked!r}."
                ) from exc
            err_msg = f"Navigation ({action}){label} failed: {sanitise_text(str(exc))}"
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action=action,
                status="failure",
                error=err_msg,
            )
            raise BrowserNavigationError(err_msg) from exc

        if self._session.last_blocked_url is not None:
            raise DisallowedOriginError(
                "Navigation blocked by origin policy: "
                f"{self._session.last_blocked_url!r}."
            )

        if self._observer is not None:
            self._observer.invalidate()

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action=action,
            status="success",
            details=details,
        )

    async def navigate(
        self,
        url: str,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Navigate the session page to an explicitly approved URL."""
        self._session.ensure_open()
        self._session.last_blocked_url = None
        validate_navigation_url(
            url,
            self._settings.allowed_test_origins,
            session_id=self._session.session_id,
        )
        safe_url = sanitise_url(url)

        await self._run_navigation_step(
            "navigate",
            lambda t: self._session.page.goto(
                url, wait_until=wait_until, timeout=t
            ),
            timeout=timeout,
            details={"url": safe_url},
            target_url=safe_url,
        )

        # Defence-in-depth check in case a client-side redirect changed origin.
        final_url = self._session.page.url
        if not is_url_allowed(final_url, self._settings.allowed_test_origins):
            safe_final = sanitise_url(final_url)
            raise DisallowedOriginError(
                f"Navigation ended on disallowed URL {safe_final!r}."
            )

    async def click(self, target: Target, timeout: int | None = None) -> None:
        """Click an element using Playwright auto-waiting."""
        await self._run_locator_action(
            "click",
            target,
            lambda loc, t: loc.click(timeout=t),
            timeout=timeout,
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
        await self._run_locator_action(
            "fill",
            target,
            lambda loc, t: loc.fill(value, timeout=t),
            timeout=timeout,
            extra_details={
                "sensitive": sensitive,
                "value_length": len(value),
            },
        )

    async def clear(self, target: Target, timeout: int | None = None) -> None:
        """Clear an input or textarea field."""
        await self._run_locator_action(
            "clear",
            target,
            lambda loc, t: loc.clear(timeout=t),
            timeout=timeout,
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
        if sum(item is not None for item in (value, label, index)) != 1:
            raise ValueError(
                "Provide exactly one of 'value', 'label', or 'index'."
            )

        selected = await self._run_locator_action(
            "select_option",
            target,
            lambda loc, t: loc.select_option(
                value=value, label=label, index=index, timeout=t
            ),
            timeout=timeout,
        )
        return selected

    async def check(self, target: Target, timeout: int | None = None) -> None:
        """Check a checkbox or radio input."""
        await self._run_locator_action(
            "check",
            target,
            lambda loc, t: loc.check(timeout=t),
            timeout=timeout,
        )

    async def uncheck(self, target: Target, timeout: int | None = None) -> None:
        """Uncheck a checkbox input."""
        await self._run_locator_action(
            "uncheck",
            target,
            lambda loc, t: loc.uncheck(timeout=t),
            timeout=timeout,
        )

    async def press_key(
        self,
        key: str,
        target: Target | None = None,
        *,
        sensitive: bool = False,
        timeout: int | None = None,
    ) -> None:
        """Press a keyboard key while redacting potentially sensitive keystrokes."""
        logged_key = (
            key if (not sensitive and key in _SAFE_LOGGED_KEYS) else "<redacted>"
        )

        if target is None:
            self._session.ensure_open()
            await self._session.page.keyboard.press(key)
            log_browser_event(
                logger,
                logging.INFO,
                session_id=self._session.session_id,
                action="press_key",
                status="success",
                details={"key_name": logged_key},
            )
            return

        await self._run_locator_action(
            "press_key",
            target,
            lambda loc, t: loc.press(key, timeout=t),
            timeout=timeout,
            extra_details={"key_name": logged_key},
        )

    async def scroll(
        self,
        delta_x: int = 0,
        delta_y: int = 500,
        target: Target | None = None,
        timeout: int | None = None,
    ) -> None:
        """Scroll either to an element or by a mouse-wheel offset."""
        if target is not None:
            await self._run_locator_action(
                "scroll",
                target,
                lambda loc, t: loc.scroll_into_view_if_needed(timeout=t),
                timeout=timeout,
            )
            return

        self._session.ensure_open()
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
        await self._run_locator_action(
            "hover",
            target,
            lambda loc, t: loc.hover(timeout=t),
            timeout=timeout,
        )

    async def get_text(self, target: Target, timeout: int | None = None) -> str:
        """Read the visible text content of an element."""
        return await self._run_locator_action(
            "get_text",
            target,
            lambda loc, t: loc.inner_text(timeout=t),
            timeout=timeout,
        )

    async def get_url(self) -> str:
        """Return the sanitised current page URL (query/fragment stripped)."""
        self._session.ensure_open()
        return sanitise_url(self._session.page.url)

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
        await self._run_locator_action(
            "wait_for_element",
            target,
            lambda loc, t: loc.wait_for(state=state, timeout=t),
            timeout=timeout,
            extra_details={"state": state},
        )

    async def is_visible(
        self, target: Target, timeout: int | None = None
    ) -> bool:
        """Return True if the target element is currently visible."""
        self._session.ensure_open()
        locator, _ = self._resolve_locator(target)
        return await locator.is_visible(timeout=self._effective_timeout(timeout))

    async def take_screenshot(
        self, filename: str | None = None, full_page: bool = False
    ) -> Path:
        """Save a PNG screenshot inside the configured screenshot directory.

        Note: screenshots capture rendered pixels, so avoid capturing screens
        containing real credentials or personal data.
        """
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
                f"Screenshot path escapes configured directory: {safe_name!r}"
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
            details={"filename": safe_name},
        )
        return output_path

    async def reload(
        self,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Reload the current page."""
        self._session.last_blocked_url = None
        await self._run_navigation_step(
            "reload",
            lambda t: self._session.page.reload(
                wait_until=wait_until, timeout=t
            ),
            timeout=timeout,
        )

    async def go_back(
        self,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Navigate backwards in the session history stack."""
        self._session.last_blocked_url = None
        await self._run_navigation_step(
            "go_back",
            lambda t: self._session.page.go_back(
                wait_until=wait_until, timeout=t
            ),
            timeout=timeout,
        )

    async def go_forward(
        self,
        wait_until: WaitUntilState = "domcontentloaded",
        timeout: int | None = None,
    ) -> None:
        """Navigate forwards in the session history stack."""
        self._session.last_blocked_url = None
        await self._run_navigation_step(
            "go_forward",
            lambda t: self._session.page.go_forward(
                wait_until=wait_until, timeout=t
            ),
            timeout=timeout,
        )
