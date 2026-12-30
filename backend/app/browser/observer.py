"""Structured, secret-safe DOM observer for future AI agent integration."""

from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Locator

from app.browser.exceptions import StaleElementError
from app.browser.sessions import BrowserSession
from app.core.logging_config import log_browser_event

logger = logging.getLogger(__name__)

OBS_ATTR = "data-testmate-obs-id"

# Static, read-only DOM inspection script (never model-generated).
# It collects structural metadata only and explicitly avoids reading input
# values, password values, cookies, localStorage, or sessionStorage.
_DOM_SNAPSHOT_SCRIPT = """
(version) => {
  const obsAttr = "data-testmate-obs-id";
  document.querySelectorAll(`[${obsAttr}]`).forEach((el) => {
    el.removeAttribute(obsAttr);
  });

  const interactiveSelector = [
    "button",
    "a[href]",
    "input:not([type='hidden'])",
    "select",
    "textarea",
    "[role='button']",
    "[role='link']",
    "[role='textbox']",
    "[role='searchbox']",
    "[role='combobox']",
    "[role='checkbox']",
    "[role='radio']",
    "[role='tab']",
    "[role='menuitem']"
  ].join(",");

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (
      style.display === "none" ||
      style.visibility === "hidden" ||
      parseFloat(style.opacity || "1") === 0
    ) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  const isHiddenByAncestor = (el) => {
    let current = el;
    while (current && current.nodeType === Node.ELEMENT_NODE) {
      if (current.hasAttribute("hidden")) {
        return true;
      }
      const style = window.getComputedStyle(current);
      if (style.display === "none" || style.visibility === "hidden") {
        return true;
      }
      current = current.parentElement;
    }
    return false;
  };

  const cleanText = (value, maxLength = 120) => {
    if (!value) {
      return "";
    }
    const collapsed = String(value).replace(/\\s+/g, " ").trim();
    return collapsed.length > maxLength
      ? collapsed.slice(0, maxLength) + "..."
      : collapsed;
  };

  const inferRole = (el) => {
    const explicit = el.getAttribute("role");
    if (explicit) {
      return explicit.trim().toLowerCase();
    }
    const tag = el.tagName.toLowerCase();
    if (tag === "button") return "button";
    if (tag === "a" && el.hasAttribute("href")) return "link";
    if (tag === "select") return "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "input") {
      const inputType = (el.getAttribute("type") || "text").toLowerCase();
      if (inputType === "checkbox") return "checkbox";
      if (inputType === "radio") return "radio";
      if (inputType === "search") return "searchbox";
      if (inputType === "number") return "spinbutton";
      if (["submit", "button", "reset"].includes(inputType)) return "button";
      return "textbox";
    }
    return tag;
  };

  const getLabelText = (el) => {
    const ariaLabel = el.getAttribute("aria-label");
    if (ariaLabel) {
      return cleanText(ariaLabel);
    }

    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      const parts = labelledBy
        .split(/\\s+/)
        .map((id) => document.getElementById(id))
        .filter(Boolean)
        .map((node) => cleanText(node.innerText || node.textContent));
      if (parts.length > 0) {
        return cleanText(parts.join(" "));
      }
    }

    if (el.id) {
      const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label) {
        return cleanText(label.innerText || label.textContent);
      }
    }

    const wrappingLabel = el.closest("label");
    if (wrappingLabel) {
      return cleanText(wrappingLabel.innerText || wrappingLabel.textContent);
    }

    const titleAttr = el.getAttribute("title");
    if (titleAttr) {
      return cleanText(titleAttr);
    }

    return "";
  };

  const headings = [];
  document.querySelectorAll("h1, h2, h3, h4, h5, h6").forEach((el) => {
    if (!isVisible(el) || isHiddenByAncestor(el)) {
      return;
    }
    const text = cleanText(el.innerText || el.textContent);
    if (text) {
      headings.push({
        level: Number(el.tagName.slice(1)),
        text
      });
    }
  });

  const seen = new Set();
  const elements = [];
  let nextId = 1;

  document.querySelectorAll(interactiveSelector).forEach((el) => {
    if (seen.has(el)) {
      return;
    }
    seen.add(el);

    if (!isVisible(el) || isHiddenByAncestor(el)) {
      return;
    }

    const tag = el.tagName.toLowerCase();
    const inputType = tag === "input"
      ? (el.getAttribute("type") || "text").toLowerCase()
      : "";
    const role = inferRole(el);

    // Never read `.value` of text/password/email/search/textarea inputs so
    // secrets and typed data never enter observations.
    let visibleText = "";
    if (tag === "input" && ["button", "submit", "reset"].includes(inputType)) {
      visibleText = cleanText(el.getAttribute("value") || "");
    } else if (!["input", "textarea", "select"].includes(tag)) {
      visibleText = cleanText(el.innerText || el.textContent);
    }

    const placeholder = cleanText(el.getAttribute("placeholder") || "");
    let name = getLabelText(el);
    if (!name && visibleText) {
      name = visibleText;
    }
    if (!name && placeholder) {
      name = placeholder;
    }

    const enabled = !(
      el.disabled === true ||
      el.getAttribute("aria-disabled") === "true"
    );

    const id = nextId++;
    el.setAttribute(obsAttr, `${version}-${id}`);

    const entry = {
      id,
      tag,
      role,
      name,
      text: visibleText,
      placeholder,
      type: inputType,
      visible: true,
      enabled
    };

    if (tag === "input" && (inputType === "checkbox" || inputType === "radio")) {
      entry.checked = Boolean(el.checked);
    }

    elements.push(entry);
  });

  return {
    title: document.title || "",
    url: window.location.href,
    headings,
    elements
  };
}
"""


class BrowserObserver:
    """Extracts structured webpage observations and maps IDs to locators."""

    def __init__(self, session: BrowserSession) -> None:
        """Bind this observer to a single isolated browser session."""
        self._session = session
        self._version: int = 0
        self._observed_url: str | None = None
        self._locators: dict[int, Locator] = {}
        self._elements: dict[int, dict[str, Any]] = {}

    @property
    def observation_version(self) -> int:
        """Return the monotonically increasing observation snapshot counter."""
        return self._version

    def invalidate(self) -> None:
        """Clear cached observation IDs so stale references are rejected."""
        self._locators.clear()
        self._elements.clear()
        self._observed_url = None

    async def observe(self) -> dict[str, Any]:
        """Inspect the current visible page and return JSON-serialisable data."""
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
        self._observed_url = str(snapshot["url"])
        self._locators = {}
        self._elements = {}

        for element in snapshot["elements"]:
            element_id = int(element["id"])
            selector = f'[{OBS_ATTR}="{self._version}-{element_id}"]'
            self._locators[element_id] = self._session.page.locator(selector)
            self._elements[element_id] = dict(element)

        observation = {
            "observation_id": self._version,
            "title": str(snapshot["title"]),
            "url": self._observed_url,
            "headings": snapshot["headings"],
            "elements": snapshot["elements"],
        }

        log_browser_event(
            logger,
            logging.INFO,
            session_id=self._session.session_id,
            action="observe",
            status="success",
            details={
                "observation_id": self._version,
                "element_count": len(snapshot["elements"]),
                "url": self._observed_url,
            },
        )
        return observation

    def get_locator(self, element_id: int) -> Locator:
        """Resolve an observation element ID to its Playwright Locator."""
        self._session.ensure_open()

        if self._version == 0 or not self._locators:
            raise StaleElementError(
                "No active observation exists. Call 'await observer.observe()' first."
            )

        current_url = self._session.page.url
        if self._observed_url is None or current_url != self._observed_url:
            self.invalidate()
            raise StaleElementError(
                "The page URL changed since the last observation. "
                "Call 'await observer.observe()' to refresh element IDs."
            )

        locator = self._locators.get(element_id)
        if locator is None:
            raise StaleElementError(
                f"Observation element ID {element_id} does not exist in "
                f"observation {self._version}."
            )

        return locator

    def get_element_metadata(self, element_id: int) -> dict[str, Any]:
        """Return a copy of the observed metadata for a given element ID."""
        # Reuse get_locator so stale/URL-mismatch validation is consistent.
        self.get_locator(element_id)
        return dict(self._elements[element_id])
