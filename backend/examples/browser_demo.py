"""Visible Chromium demonstration for TestMate Phase 2 / 2.5.

Run from the repository root on Windows:
    backend\\.venv\\Scripts\\python.exe backend\\examples\\browser_demo.py
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sys

# Ensure `backend/` is importable whether run from the repo root or backend/.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.browser import (
    BrowserActions,
    BrowserEngine,
    BrowserObserver,
    ElementRef,
)
from app.core import configure_logging, load_settings
from tests.fixtures.demo_server import run_demo_server

DEMO_EMAIL = "tester@example.com"
DEMO_PASSWORD = "demo-pass-123"


def _find_element_ref(
    observation: dict[str, object], *, role: str, name: str
) -> ElementRef:
    elements = observation["elements"]
    assert isinstance(elements, list)
    for element in elements:
        if element.get("role") == role and element.get("name") == name:
            ref_data = element["ref"]
            assert isinstance(ref_data, dict)
            return ElementRef(
                session_id=str(ref_data["session_id"]),
                observation_id=int(ref_data["observation_id"]),
                element_id=int(ref_data["element_id"]),
            )
    raise RuntimeError(
        f"Could not find observed element with role={role!r}, name={name!r}."
    )


async def run_demo() -> None:
    """Launch visible Chromium, prove session isolation, and save screenshots."""
    base_settings = load_settings()
    settings = replace(base_settings, headless=False)
    configure_logging(settings.log_level)

    with run_demo_server() as base_url:
        app_url = f"{base_url}/index.html"
        print(f"Local demo server running at: {app_url}")

        async with BrowserEngine(settings) as engine:
            session_a = await engine.create_session("demo-session-a")
            session_b = await engine.create_session("demo-session-b")

            observer_a = BrowserObserver(session_a)
            actions_a = BrowserActions(session_a, settings, observer=observer_a)
            actions_b = BrowserActions(session_b, settings)

            # Open the local demo app concurrently in both isolated sessions.
            await asyncio.gather(
                actions_a.navigate(app_url),
                actions_b.navigate(app_url),
            )

            observation = await observer_a.observe()
            print("\n=== Structured Page Observation (Session A) ===")
            print(json.dumps(observation, indent=2))

            email_ref = _find_element_ref(
                observation, role="textbox", name="Email"
            )
            password_ref = _find_element_ref(
                observation, role="textbox", name="Password"
            )
            login_ref = _find_element_ref(
                observation, role="button", name="Login"
            )

            # Sign in inside Session A using versioned ElementRef objects.
            await actions_a.fill(email_ref, DEMO_EMAIL)
            await actions_a.fill(password_ref, DEMO_PASSWORD, sensitive=True)
            await actions_a.click(login_ref)
            await actions_a.wait_for_element('[data-testid="welcome-text"]')

            session_a_title = await actions_a.get_title()
            session_a_welcome = await actions_a.get_text(
                '[data-testid="welcome-text"]'
            )

            # Reload Session B to confirm its context remained logged out.
            await actions_b.reload()
            session_b_title = await actions_b.get_title()
            session_b_login_visible = await actions_b.is_visible(
                '[data-testid="login-button"]'
            )
            session_b_dashboard_visible = await actions_b.is_visible(
                '[data-testid="welcome-text"]'
            )

            if "Dashboard" not in session_a_title:
                raise RuntimeError(
                    f"Expected dashboard title in Session A, got {session_a_title!r}"
                )
            if not session_b_login_visible or session_b_dashboard_visible:
                raise RuntimeError(
                    "Session isolation check failed: Session B did not stay logged out."
                )

            screenshot_a = await actions_a.take_screenshot(
                "demo-session-a-dashboard.png"
            )
            screenshot_b = await actions_b.take_screenshot(
                "demo-session-b-login.png"
            )

            print("\n=== Execution Summary ===")
            print(f"Session A ({session_a.session_id}): {session_a_title}")
            print(f"  Welcome text : {session_a_welcome}")
            print(f"  Screenshot   : {screenshot_a}")
            print(f"Session B ({session_b.session_id}): {session_b_title}")
            print(f"  Login visible: {session_b_login_visible}")
            print(f"  Dashboard    : {session_b_dashboard_visible}")
            print(f"  Screenshot   : {screenshot_b}")
            print("All browser resources will now close automatically.")


if __name__ == "__main__":
    asyncio.run(run_demo())
