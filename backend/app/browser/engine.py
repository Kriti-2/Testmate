"""Asynchronous Playwright Chromium engine with isolated session management."""

from __future__ import annotations

import logging
import uuid

from playwright.async_api import Browser, Playwright, async_playwright

from app.browser.exceptions import (
    BrowserEngineError,
    BrowserLaunchError,
    InvalidSessionError,
    SessionClosedError,
)
from app.browser.sessions import BrowserSession
from app.core.config import BrowserSettings, load_settings
from app.core.logging_config import configure_logging, log_browser_event

logger = logging.getLogger(__name__)


class BrowserEngine:
    """Manages a single Playwright Chromium process and isolated sessions.

    No global mutable browser state is stored; each BrowserEngine instance
    owns its own Playwright driver, Browser handle, and session registry.
    """

    def __init__(self, settings: BrowserSettings | None = None) -> None:
        """Initialise engine configuration without launching Chromium yet."""
        self.settings = settings if settings is not None else load_settings()
        configure_logging(self.settings.log_level)

        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._sessions: dict[str, BrowserSession] = {}
        self._closed_session_ids: set[str] = set()
        self._started: bool = False

    @property
    def is_started(self) -> bool:
        """Return True when Playwright and Chromium are running."""
        return (
            self._started
            and self._browser is not None
            and self._browser.is_connected()
        )

    async def start(self) -> None:
        """Start Playwright and launch Chromium (idempotent if already running)."""
        if self.is_started:
            return

        playwright: Playwright | None = None
        try:
            playwright = await async_playwright().start()
            browser = await playwright.chromium.launch(
                headless=self.settings.headless
            )
            self._playwright = playwright
            self._browser = browser
            self._started = True
            log_browser_event(
                logger,
                logging.INFO,
                session_id=None,
                action="start_engine",
                status="success",
                details={
                    "headless": self.settings.headless,
                    "viewport": (
                        f"{self.settings.viewport_width}"
                        f"x{self.settings.viewport_height}"
                    ),
                },
            )
        except Exception as exc:
            if playwright is not None:
                try:
                    await playwright.stop()
                except Exception:
                    logger.warning(
                        "Failed to stop Playwright after launch failure."
                    )
            self._playwright = None
            self._browser = None
            self._started = False
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=None,
                action="start_engine",
                status="failure",
                error=str(exc),
            )
            raise BrowserLaunchError(
                f"Failed to start Playwright Chromium browser: {exc}"
            ) from exc

    def _ensure_started(self) -> Browser:
        if not self.is_started or self._browser is None:
            raise BrowserEngineError(
                "BrowserEngine is not started. Call 'await engine.start()' "
                "or use 'async with BrowserEngine() as engine:'."
            )
        return self._browser

    def _mark_session_closed(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)
        self._closed_session_ids.add(session_id)

    async def create_session(
        self, session_id: str | None = None
    ) -> BrowserSession:
        """Create a new isolated BrowserContext and Page inside Chromium."""
        browser = self._ensure_started()
        resolved_id = session_id or f"sess-{uuid.uuid4().hex[:12]}"

        if resolved_id in self._sessions:
            raise ValueError(
                f"An active session with ID {resolved_id!r} already exists."
            )

        context = await browser.new_context(
            viewport={
                "width": self.settings.viewport_width,
                "height": self.settings.viewport_height,
            }
        )
        try:
            context.set_default_timeout(self.settings.browser_timeout)
            context.set_default_navigation_timeout(
                self.settings.navigation_timeout
            )
            page = await context.new_page()
        except Exception as exc:
            await context.close()
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=resolved_id,
                action="create_session",
                status="failure",
                error=str(exc),
            )
            raise BrowserEngineError(
                f"Failed to create browser session {resolved_id!r}: {exc}"
            ) from exc

        session = BrowserSession(
            session_id=resolved_id,
            context=context,
            page=page,
            _on_close=self._mark_session_closed,
        )
        self._closed_session_ids.discard(resolved_id)
        self._sessions[resolved_id] = session

        log_browser_event(
            logger,
            logging.INFO,
            session_id=resolved_id,
            action="create_session",
            status="success",
        )
        return session

    def get_session(self, session_id: str) -> BrowserSession:
        """Return an active session or raise InvalidSessionError/SessionClosedError."""
        if session_id in self._closed_session_ids:
            raise SessionClosedError(
                f"Browser session {session_id!r} has already been closed."
            )
        session = self._sessions.get(session_id)
        if session is None:
            raise InvalidSessionError(
                f"Unknown browser session ID: {session_id!r}."
            )
        session.ensure_open()
        return session

    def list_sessions(self) -> list[str]:
        """Return the IDs of all currently active browser sessions."""
        return list(self._sessions.keys())

    async def close_session(self, session_id: str) -> None:
        """Close one browser session without affecting any other session."""
        if session_id in self._closed_session_ids:
            log_browser_event(
                logger,
                logging.INFO,
                session_id=session_id,
                action="close_session",
                status="skipped",
                details={"reason": "already_closed"},
            )
            return

        session = self._sessions.get(session_id)
        if session is None:
            raise InvalidSessionError(
                f"Cannot close unknown browser session ID: {session_id!r}."
            )

        await session.close()

    async def shutdown(self) -> None:
        """Close all sessions, shut down Chromium, and stop Playwright safely."""
        errors: list[Exception] = []

        for session in list(self._sessions.values()):
            try:
                await session.close()
            except Exception as exc:
                errors.append(exc)

        browser = self._browser
        playwright = self._playwright
        self._browser = None
        self._playwright = None
        self._started = False

        if browser is not None:
            try:
                await browser.close()
            except Exception as exc:
                errors.append(exc)

        if playwright is not None:
            try:
                await playwright.stop()
            except Exception as exc:
                errors.append(exc)

        if errors:
            error_summary = "; ".join(str(err) for err in errors)
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=None,
                action="shutdown_engine",
                status="failure",
                error=error_summary,
            )
            raise BrowserEngineError(
                f"Errors occurred during browser shutdown: {error_summary}"
            ) from errors[0]

        log_browser_event(
            logger,
            logging.INFO,
            session_id=None,
            action="shutdown_engine",
            status="success",
        )

    async def __aenter__(self) -> BrowserEngine:
        await self.start()
        return self

    async def __aexit__(
        self, exc_type: object, exc: object, tb: object
    ) -> None:
        await self.shutdown()
