"""Asynchronous Playwright Chromium engine with concurrency-safe sessions."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import logging
import uuid

from playwright.async_api import Browser, BrowserContext, Playwright, async_playwright

from app.browser.exceptions import (
    BrowserEngineError,
    BrowserLaunchError,
    InvalidSessionError,
    SessionClosedError,
)
from app.browser.navigation import install_navigation_guard
from app.browser.sessions import BrowserSession
from app.core.config import BrowserSettings, load_settings
from app.core.logging_config import configure_logging, log_browser_event

logger = logging.getLogger(__name__)


class BrowserEngine:
    """Manages one Playwright Chromium process and isolated browser sessions.

    All mutable state lives on the instance (`self`), protected by an
    `asyncio.Lock` for atomic session ID reservation and safe lifecycle changes.
    """

    def __init__(
        self,
        settings: BrowserSettings | None = None,
        *,
        max_closed_history: int = 1000,
    ) -> None:
        """Initialise engine configuration without launching Chromium yet."""
        if max_closed_history <= 0:
            raise ValueError("max_closed_history must be a positive integer.")

        self.settings = settings if settings is not None else load_settings()
        configure_logging(self.settings.log_level)

        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._sessions: dict[str, BrowserSession] = {}
        self._reserved_ids: set[str] = set()
        self._closed_session_ids: OrderedDict[str, None] = OrderedDict()
        self._max_closed_history = max_closed_history
        self._started: bool = False
        self._lock = asyncio.Lock()

    @property
    def is_started(self) -> bool:
        """Return True when Playwright and Chromium are running."""
        return (
            self._started
            and self._browser is not None
            and self._browser.is_connected()
        )

    def _handle_browser_disconnected(self) -> None:
        """Mark the engine stopped if Chromium crashes or closes externally."""
        if not self._started:
            return
        self._started = False
        log_browser_event(
            logger,
            logging.WARNING,
            session_id=None,
            action="browser_disconnected",
            status="closed",
        )

    async def start(self) -> None:
        """Start Playwright and launch Chromium (idempotent and lock-protected)."""
        async with self._lock:
            if self.is_started:
                return

            playwright: Playwright | None = None
            try:
                playwright = await async_playwright().start()
                browser = await playwright.chromium.launch(
                    headless=self.settings.headless
                )
                browser.on("disconnected", self._handle_browser_disconnected)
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
            except BaseException as exc:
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
                if isinstance(exc, asyncio.CancelledError):
                    raise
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

    def _record_closed_session_id(self, session_id: str) -> None:
        self._closed_session_ids[session_id] = None
        self._closed_session_ids.move_to_end(session_id)
        while len(self._closed_session_ids) > self._max_closed_history:
            self._closed_session_ids.popitem(last=False)

    def _mark_session_closed(self, session: BrowserSession) -> None:
        # Remove only if the registry still points to this exact session object,
        # preventing a stale session from evicting a newer one with the same ID.
        if self._sessions.get(session.session_id) is session:
            self._sessions.pop(session.session_id, None)
        self._record_closed_session_id(session.session_id)

    async def _safe_close_context(self, context: BrowserContext) -> None:
        try:
            await context.close()
        except Exception:
            logger.warning("Failed to close orphaned browser context cleanly.")

    async def create_session(
        self, session_id: str | None = None
    ) -> BrowserSession:
        """Create one isolated BrowserContext and Page with atomic ID reservation.

        Independent session IDs still initialise concurrently outside the lock.
        """
        async with self._lock:
            browser = self._ensure_started()
            resolved_id = session_id or f"sess-{uuid.uuid4().hex[:12]}"

            if (
                resolved_id in self._sessions
                or resolved_id in self._reserved_ids
            ):
                raise ValueError(
                    f"Session ID {resolved_id!r} is already active or reserved."
                )

            self._reserved_ids.add(resolved_id)

        context: BrowserContext | None = None
        session: BrowserSession | None = None
        try:
            context = await browser.new_context(
                viewport={
                    "width": self.settings.viewport_width,
                    "height": self.settings.viewport_height,
                }
            )
            context.set_default_timeout(self.settings.browser_timeout)
            context.set_default_navigation_timeout(
                self.settings.navigation_timeout
            )
            page = await context.new_page()
            session = BrowserSession(
                session_id=resolved_id,
                context=context,
                page=page,
                _on_close=self._mark_session_closed,
            )
            await install_navigation_guard(
                context,
                self.settings.allowed_test_origins,
                session_id=resolved_id,
                on_blocked=session.record_blocked_url,
            )
        except BaseException as exc:
            if context is not None:
                await self._safe_close_context(context)
            async with self._lock:
                self._reserved_ids.discard(resolved_id)
            if isinstance(exc, asyncio.CancelledError):
                raise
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

        # Register the session atomically only if the engine is still running.
        must_abort = False
        async with self._lock:
            self._reserved_ids.discard(resolved_id)
            if not self.is_started:
                must_abort = True
            else:
                self._closed_session_ids.pop(resolved_id, None)
                self._sessions[resolved_id] = session

        if must_abort:
            await self._safe_close_context(context)
            raise BrowserEngineError(
                "BrowserEngine shut down while creating session "
                f"{resolved_id!r}."
            )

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
        async with self._lock:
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
        async with self._lock:
            sessions_to_close = list(self._sessions.values())
            browser = self._browser
            playwright = self._playwright
            self._browser = None
            self._playwright = None
            self._started = False

            if not sessions_to_close and browser is None and playwright is None:
                log_browser_event(
                    logger,
                    logging.INFO,
                    session_id=None,
                    action="shutdown_engine",
                    status="skipped",
                    details={"reason": "already_stopped"},
                )
                return

        errors: list[Exception] = []
        for session in sessions_to_close:
            try:
                await session.close()
            except Exception as exc:
                errors.append(exc)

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
