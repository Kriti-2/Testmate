"""Tests for BrowserObserver structured DOM extraction and versioned refs."""

from __future__ import annotations

import json

import pytest

from app.browser import (
    BrowserActions,
    BrowserEngine,
    BrowserObserver,
    ElementRef,
    StaleElementError,
)
from app.core import BrowserSettings


def _find_by_role_and_name(
    observation: dict[str, object], *, role: str, name: str
) -> dict[str, object]:
    elements = observation["elements"]
    assert isinstance(elements, list)
    for item in elements:
        if item["role"] == role and item["name"] == name:
            return item
    raise AssertionError(
        f"Element role={role!r}, name={name!r} not found in {elements!r}"
    )


def _to_ref(element: dict[str, object]) -> ElementRef:
    ref_data = element["ref"]
    assert isinstance(ref_data, dict)
    return ElementRef(
        session_id=str(ref_data["session_id"]),
        observation_id=int(ref_data["observation_id"]),
        element_id=int(ref_data["element_id"]),
    )


async def test_observe_returns_json_serialisable_structure_without_secrets(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session = await browser_engine.create_session()
    observer = BrowserObserver(session)
    actions = BrowserActions(session, browser_settings, observer=observer)

    await actions.navigate(f"{demo_server_url}/index.html")

    # Fill a secret value before observing; observer must never extract it.
    secret_password = "super-secret-do-not-expose"
    await actions.fill(
        '[data-testid="password-input"]', secret_password, sensitive=True
    )

    observation = await observer.observe()
    encoded = json.dumps(observation)
    decoded = json.loads(encoded)

    assert decoded["session_id"] == session.session_id
    assert decoded["title"] == "TestMate Demo App"
    assert decoded["url"].endswith("/index.html")
    assert any(h["text"] == "TestMate Local Demo" for h in decoded["headings"])

    # Secret password value and hidden CSRF token must never appear.
    assert secret_password not in encoded
    assert "synthetic-hidden-token" not in encoded

    email = _find_by_role_and_name(decoded, role="textbox", name="Email")
    password = _find_by_role_and_name(decoded, role="textbox", name="Password")
    login_btn = _find_by_role_and_name(decoded, role="button", name="Login")
    help_link = _find_by_role_and_name(decoded, role="link", name="Testing Help")

    assert email["type"] == "email"
    assert email["visible"] is True
    assert email["enabled"] is True
    assert email["ref"]["session_id"] == session.session_id
    assert email["ref"]["observation_id"] == decoded["observation_id"]
    assert password["type"] == "password"
    assert login_btn["tag"] == "button"
    assert help_link["tag"] == "a"


async def test_observer_refs_drive_actions_and_capture_dashboard_elements(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session = await browser_engine.create_session()
    observer = BrowserObserver(session)
    actions = BrowserActions(session, browser_settings, observer=observer)

    await actions.navigate(f"{demo_server_url}/index.html")
    login_obs = await observer.observe()

    email_ref = _to_ref(
        _find_by_role_and_name(login_obs, role="textbox", name="Email")
    )
    password_ref = _to_ref(
        _find_by_role_and_name(login_obs, role="textbox", name="Password")
    )
    login_ref = _to_ref(
        _find_by_role_and_name(login_obs, role="button", name="Login")
    )

    await actions.fill(email_ref, "tester@example.com")
    await actions.fill(password_ref, "demo-pass-123", sensitive=True)
    await actions.click(login_ref)
    await actions.wait_for_element('[data-testid="welcome-text"]')

    dash_obs = await observer.observe()
    assert dash_obs["title"] == "TestMate Demo Dashboard"
    assert dash_obs["observation_id"] > login_obs["observation_id"]

    # Old versioned ref from login_obs must now be rejected.
    with pytest.raises(StaleElementError, match="Stale observation"):
        await actions.click(login_ref)

    env_select = _find_by_role_and_name(
        dash_obs, role="combobox", name="Target Environment"
    )
    alerts = _find_by_role_and_name(
        dash_obs, role="checkbox", name="Enable failure alerts"
    )
    search = _find_by_role_and_name(
        dash_obs, role="searchbox", name="Search Scenarios"
    )
    notes = _find_by_role_and_name(dash_obs, role="textbox", name="Run Notes")
    disabled_btn = _find_by_role_and_name(
        dash_obs, role="button", name="Disabled Action"
    )

    assert env_select["tag"] == "select"
    assert alerts["checked"] is False
    assert search["type"] == "search"
    assert notes["tag"] == "textarea"
    assert disabled_btn["enabled"] is False


async def test_cross_session_element_ref_is_rejected(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session_a = await browser_engine.create_session("obs-a")
    session_b = await browser_engine.create_session("obs-b")
    observer_a = BrowserObserver(session_a)
    observer_b = BrowserObserver(session_b)
    actions_a = BrowserActions(session_a, browser_settings, observer=observer_a)
    actions_b = BrowserActions(session_b, browser_settings, observer=observer_b)

    await actions_a.navigate(f"{demo_server_url}/index.html")
    await actions_b.navigate(f"{demo_server_url}/index.html")

    obs_a = await observer_a.observe()
    await observer_b.observe()
    ref_from_a = _to_ref(
        _find_by_role_and_name(obs_a, role="button", name="Login")
    )

    with pytest.raises(StaleElementError, match="belongs to session"):
        observer_b.get_locator(ref_from_a)


async def test_stale_observation_raises_error_after_navigation_or_invalidate(
    browser_engine: BrowserEngine,
    browser_settings: BrowserSettings,
    demo_server_url: str,
) -> None:
    session = await browser_engine.create_session()
    observer = BrowserObserver(session)
    actions = BrowserActions(session, browser_settings, observer=observer)

    await actions.navigate(f"{demo_server_url}/index.html")
    obs = await observer.observe()
    help_ref = _to_ref(
        _find_by_role_and_name(obs, role="link", name="Testing Help")
    )

    # Navigate via direct link click (without calling actions.navigate).
    await session.page.get_by_role("link", name="Testing Help").click()
    await actions.wait_for_element('role=heading[name="Testing Help"]')

    with pytest.raises(StaleElementError, match="URL changed"):
        observer.get_locator(help_ref)

    new_obs = await observer.observe()
    back_ref = _to_ref(
        _find_by_role_and_name(new_obs, role="link", name="Back to Demo App")
    )
    observer.invalidate()

    with pytest.raises(StaleElementError):
        observer.get_locator(back_ref)
