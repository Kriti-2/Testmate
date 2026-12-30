"""Structured, privacy-safe DOM observer with version-aware element references."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any

from playwright.async_api import Locator

from app.browser.exceptions import StaleElementError
from app.browser.sessions import BrowserSession
from app.core.logging_config import log_browser_event
from app.core.privacy import sanitise_text, sanitise_url

logger = logging.getLogger(__name__)

OBS_ATTR = "data-testmate-obs-id"
_SCRIPT_PATH = Path(__file__).with_name("observe_dom.js")
_DOM_SNAPSHOT_SCRIPT = _SCRIPT_PATH.read_text(encoding="utf-8")


@dataclass(frozen=True)
class ElementRef:
    """Version-aware reference tying an observed element to one session snapshot."""

    session_id: str
    observation_id: int
    element_id: int

    def to_dict(self) -> dict[str, str | int]:
        """Return a JSON-serialisable representation of this reference."""
        return {
            "session_id": self.session_id,
            "observation_id": self.observation_id,
            "element_id": self.element_id,
        }


class BrowserObserver:
    """Extracts sanitised webpage observations and maps ElementRefs to locators."""

    def __init__(self, session: BrowserSession) -> None:
        """Bind this observer to a single isolated browser session."""
        self._session = session
        self._version: int = 0
        self._observed_url: str | None = None
        self._locators: dict[int, Locator] = {}
        self._elements: dict[int, dict[str, Any]] = {}

    @property
    def session_id(self) -> str:
        """Return the ID of the session bound to this observer."""
        return self._session.session_id

    @property
    def observation_version(self) -> int:
        """Return the monotonically increasing observation snapshot counter."""
        return self._version

    def invalidate(self) -> None:
        """Clear cached observation mappings so stale references are rejected."""
        self._locators.clear()
        self._elements.clear()
        self._observed_url = None

    def ref_for(self, element_id: int) -> ElementRef:
        """Build a versioned ElementRef for the current observation snapshot."""
        if self._version == 0 or element_id not in self._locators:
            raise StaleElementError(
                f"Element ID {element_id} is not present in the active observation."
            )
        return ElementRef(
            session_id=self._session.session_id,
            observation_id=self._version,
            element_id=element_id,
        )

    def _sanitise_headings(
        self, raw_headings: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        return [
            {"level": int(h["level"]), "text": sanitise_text(str(h["text"]))}
            for h in raw_headings
        ]

    def _sanitise_element(
        self, raw: dict[str, Any], observation_id: int
    ) -> dict[str, Any]:
        element_id = int(raw["id"])
        ref = ElementRef(
            session_id=self._session.session_id,
            observation_id=observation_id,
            element_id=element_id,
        )
        entry: dict[str, Any] = {
            "id": element_id,
            "ref": ref.to_dict(),
            "tag": str(raw["tag"]),
            "role": str(raw["role"]),
            "name": sanitise_text(str(raw["name"])),
            "text": sanitise_text(str(raw["text"])),
            "placeholder": sanitise_text(str(raw["placeholder"])),
            "type": str(raw["type"]),
            "visible": bool(raw["visible"]),
            "enabled": bool(raw["enabled"]),
        }
        if "checked" in raw:
            entry["checked"] = bool(raw["checked"])
        return entry

    async def observe(self) -> dict[str, Any]:
        """Inspect the current visible page and return sanitised JSON data."""
        self._session.ensure_open()
        next_version = self._version + 1

        try:
            snapshot: dict[str, Any] = await self._session.page.evaluate(
                _DOM_SNAPSHOT_SCRIPT, next_version
            )
        except Exception as exc:
            log_browser_event(
                logger,
                logging.ERROR,
                session_id=self._session.session_id,
                action="observe",
                status="failure",
                error=str(exc),
            )
            raise

        self._version = next_version
        # Keep the exact URL internally for staleness detection, but only
        # expose the sanitised URL in observations and logs.
        self._observed_url = str(snapshot["url"])
        safe_url = sanitise_url(self._observed_url)
        self._locators = {}
        self._elements = {}

        elements: list[dict[str, Any]] = []
        for raw_element in snapshot["elements"]:
            clean_element = self._sanitise_element(raw_element, self._version)
            element_id = int(clean_element["id"])
            selector = f'[{OBS_ATTR}="{self._version}-{element_id}"]'
            self._locators[element_id] = self._session.page.locator(selector)
            self._elements[element_id] = dict(clean_element)
            elements.append(clean_element)

        observation: dict[str, Any] = {
            "session_id": self._session.session_id,
            "observation_id": self._version,
            "title": sanitise_text(str(snapshot["title"])),
            "url": safe_url,
            "headings": self._sanitise_headings(snapshot["headings"]),
            "elements": elements,
        }

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="observe",
            status="success",
            details={
                "observation_id": self._version,
                "element_count": len(elements),
                "url": safe_url,
            },
        )
        return observation

    def get_locator(self, ref: ElementRef) -> Locator:
        """Resolve a version-aware ElementRef to its Playwright Locator."""
        self._session.ensure_open()

        if not isinstance(ref, ElementRef):
            raise StaleElementError(
                "Unversioned element references are not allowed. "
                "Pass an ElementRef from the current observation."
            )

        if ref.session_id != self._session.session_id:
            raise StaleElementError(
                f"ElementRef belongs to session {ref.session_id!r}, "
                f"not {self._session.session_id!r}."
            )

        if self._version == 0 or not self._locators:
            raise StaleElementError(
                "No active observation exists. Call 'await observer.observe()' first."
            )

        if ref.observation_id != self._version:
            raise StaleElementError(
                f"Stale observation reference (version {ref.observation_id}); "
                f"current observation is {self._version}. Call observe() again."
            )

        if self._observed_url is None or self._session.page.url != self._observed_url:
            self.invalidate()
            raise StaleElementError(
                "The page URL changed since the last observation. "
                "Call 'await observer.observe()' to refresh element references."
            )

        locator = self._locators.get(ref.element_id)
        if locator is None:
            raise StaleElementError(
                f"Element ID {ref.element_id} does not exist in "
                f"observation {self._version}."
            )

        return locator

    def get_element_metadata(self, ref: ElementRef) -> dict[str, Any]:
        """Return a copy of the observed metadata for a validated ElementRef."""
        self.get_locator(ref)
        return dict(self._elements[ref.element_id])
