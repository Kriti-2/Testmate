"""Isolated browser session representation and lifecycle helper."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging

from playwright.async_api import BrowserContext, Page

from app.browser.exceptions import SessionClosedError
from app.core.logging_config import log_browser_event

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class BrowserSession:
    """One isolated Playwright BrowserContext and its active Page.

    Each session owns independent cookies, localStorage, sessionStorage, and
    cleanup lifecycle while sharing the engine's Chromium process.
    """

    session_id: str
    context: BrowserContext
    page: Page
    created_at: str = field(default_factory=_utc_now_iso)
    closed: bool = False
    last_blocked_url: str | None = None
    _on_close: Callable[[BrowserSession], None] | None = field(
        default=None, repr=False
    )

    def __post_init__(self) -> None:
        """Detect unexpected external page closures cleanly."""
        self.page.on("close", self._handle_unexpected_page_close)

    def _handle_unexpected_page_close(self) -> None:
        if self.closed:
            return
        self.closed = True
        log_browser_event(
            logger,
            logging.WARNING,
            session_id=self.session_id,
            action="page_closed_unexpectedly",
            status="closed",
        )
        if self._on_close is not None:
            self._on_close(self)

    def record_blocked_url(self, safe_url: str) -> None:
        """Store the most recent sanitised URL blocked by the origin guard."""
        self.last_blocked_url = safe_url

    def ensure_open(self) -> None:
        """Raise SessionClosedError if this session or its page is closed."""
        if self.closed or self.page.is_closed():
            raise SessionClosedError(
                f"Browser session {self.session_id!r} is already closed."
            )

    async def close(self) -> None:
        """Close the underlying browser context idempotently."""
        if self.closed:
            return

        self.closed = True
        try:
            await self.context.close()
            log_browser_event(
                logger,
                logging.INFO,
                session_id=self.session_id,
                action="close_session",
                status="success",
            )
        except Exception as exc:
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self.session_id,
                action="close_session",
                status="failure",
                error=str(exc),
            )
            raise
        finally:
            if self._on_close is not None:
                self._on_close(self)

    async def __aenter__(self) -> BrowserSession:
        self.ensure_open()
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.close()
