# Phase 2: Browser Automation Engine (with Phase 2.5 Reliability Updates)

Phase 2 builds the reusable, asynchronous browser automation layer for TestMate using Python and Playwright. Phase 2.5 hardens observation references, session concurrency, privacy sanitisation, origin enforcement, resource cleanup, and code reuse. No AI model, FastAPI server, or database is included yet.

## Architecture

```mermaid
flowchart TD
    Config["core/config.py\nBrowserSettings (.env)"] --> Engine["browser/engine.py\nBrowserEngine (asyncio.Lock)"]
    Privacy["core/privacy.py\nsanitise_url / sanitise_text"] --> Logging["core/logging_config.py\nStructured safe logs"]
    Privacy --> Observer["browser/observer.py\nBrowserObserver + ElementRef"]
    Privacy --> Actions["browser/actions.py\nBrowserActions"]
    NavGuard["browser/navigation.py\nOrigin guard (routes, redirects, popups)"] --> Engine
    NavGuard --> Actions

    Engine --> SessionA["BrowserSession A\n(BrowserContext + Page)"]
    Engine --> SessionB["BrowserSession B\n(BrowserContext + Page)"]

    Actions --> SessionA
    Observer --> SessionA
    Observer -- "Versioned ElementRef -> Locator" --> Actions
    JSAsset["browser/observe_dom.js\nStatic read-only snapshot"] -.-> Observer

    SessionA --> Chromium["Single Chromium Process"]
    SessionB --> Chromium

    DemoServer["tests/fixtures/demo_server.py\nLocal synthetic HTTP app"] -. "http://127.0.0.1:<port>" .-> Chromium
    FutureLLM["Future Phase:\nAI Agent / Gemini Client"] -. "Sanitised JSON observation" .-> Observer
    FutureLLM -. "Allowlisted action + ElementRef" .-> Actions
```

## Core Concepts

### Browser vs. BrowserContext vs. Page

| Concept | Analogy | Isolation |
| --- | --- | --- |
| **Browser** | One running Chromium application | Shared process managed by `BrowserEngine` |
| **BrowserContext** | One separate Incognito window | Independent cookies, `localStorage`, `sessionStorage`, and cache |
| **Page** | One tab inside that window | Shares storage with its own context, separate from other contexts |

### Why Playwright and Async/Await

- Native `async`/`await` API lets multiple isolated sessions run concurrently in one Python process via `asyncio.gather`.
- Built-in **auto-waiting** waits for elements to become visible and actionable—no brittle `time.sleep()` calls.
- Strong accessible selectors (`get_by_role`, `get_by_label`, `data-testid`) keep interactions readable and resilient.

### What the DOM and Locators Are

- The **DOM (Document Object Model)** is the live tree of HTML elements kept in memory by the browser. JavaScript updates it dynamically without reloading the URL.
- A **locator** is a Playwright recipe that finds an element right when an action executes, re-evaluating automatically if the DOM updates.

---

## Phase 2.5 Engineering Concepts

### 1. Observation Versioning (`ElementRef`)

Originally, `BrowserObserver` mapped bare integer IDs (`1`, `2`, `3`) and overwrote the map on every `observe()` call. If an agent took observation `1`, the page changed in place, and observation `2` ran, the old bare ID `1` silently pointed at a *different* element!

Phase 2.5 replaces bare IDs with an immutable `ElementRef(session_id, observation_id, element_id)`:

- Every element in an observation JSON includes `"ref": {"session_id": ..., "observation_id": ..., "element_id": ...}`.
- `BrowserObserver.get_locator(ref)` verifies **session ID**, **observation version**, **exact internal URL**, and **element existence**.
- Outdated refs or bare integer IDs always raise `StaleElementError` instead of clicking the wrong button.

### 2. Race Conditions, Async Locks, and Session ID Reservation

A **race condition** happens when two concurrent tasks check the same condition before either updates it. Previously, two simultaneous `create_session("dup")` calls could both see `"dup"` missing from `self._sessions`, launch two browser contexts, and overwrite the first registry entry (orphaning a Chromium context).

Phase 2.5 fixes this with an **`asyncio.Lock`** and a **reservation set** (`self._reserved_ids`):

1. Acquire `self._lock` briefly to check `_sessions` and `_reserved_ids`, then add the requested ID to `_reserved_ids`.
2. Release `self._lock` while Playwright creates the `BrowserContext` and `Page`, so *independent* session IDs still initialise concurrently.
3. On error or `asyncio.CancelledError`, close any partially created context and remove the reservation.
4. When a session closes, `_mark_session_closed(session)` removes `self._sessions[session.session_id]` **only if it still points to that exact `BrowserSession` instance**.

### 3. URL & Privacy Sanitisation

Real URLs often carry secrets in query strings (`?token=abc`), fragments (`#reset-code`), or userinfo (`http://user:pass@host`). `app/core/privacy.py` centralises:

- `sanitise_url()` — strips userinfo, query parameters, params, and fragments, keeping `scheme://host[:port]/path`.
- `sanitise_text()` — sanitises embedded URLs and redacts `Bearer` tokens, `password=`/`token=`/`cookie=` assignments, and email addresses.
- `sanitise_details()` — automatically applied by `log_browser_event()` so logs never leak sensitive values.
- `BrowserActions.press_key()` — redacts character keys and anything flagged `sensitive=True`, logging only safe control keys like `Tab` or `Enter`.
- **Screenshot caveat:** screenshots capture rendered pixels, so avoid capturing screens containing real credentials or personal data.

### 4. Centralised Navigation Guard & Limitations

`app/browser/navigation.py` centralises origin validation and installs a `BrowserContext` route guard covering:

- Initial `actions.navigate()` calls (rejects disallowed URLs before Chromium runs).
- HTTP `3xx` redirects (fetches navigation requests with `max_redirects=0` and checks the `Location` target before following).
- Link clicks and form submissions to unapproved origins.
- Newly opened popup pages (`window.open` / `target="_blank"`).

**Limitations of application-level controls:** Playwright route interception operates inside the browser automation layer. It does not replace OS/container firewall rules or outbound proxy policies when testing untrusted applications. Non-HTTP client schemes (`javascript:`, `data:`) and subresource requests outside navigation checks still rely on browser sandboxing and network isolation in production.

### 5. Resource Lifecycle Management

- `self._closed_session_ids` now uses a bounded `collections.OrderedDict` (`max_closed_history=1000` by default) so memory never grows without limit in long-running processes.
- `page.on("close", ...)` and `browser.on("disconnected", ...)` update engine/session state if a tab or Chromium crashes externally.
- `shutdown()` is lock-protected, idempotent, closes every resource even if one raises, and preserves original exceptions via `raise ... from ...`.
- `asyncio.CancelledError` is propagated rather than swallowed after cleanup.

### 6. Regression Testing

Every confirmed Phase 2.5 bug was first reproduced by a failing test in `backend/tests/test_phase2_5_regressions.py` **before** editing production code. After applying the fixes, the regression tests and the entire original suite were re-run to confirm the bugs are genuinely fixed without weakening any assertions.

### 7. Cleaner Structure (`observe_dom.js` & Shared Helpers)

- The static, read-only DOM snapshot script now lives in `backend/app/browser/observe_dom.js`.
- `BrowserActions` uses shared `_run_locator_action()` and `_run_navigation_step()` helpers to eliminate repetitive timeout, error-mapping, and logging boilerplate.

---

## How to Run the Demo & Tests

Run from the repository root in PowerShell:

```powershell
# Visible multi-session Chromium demo
backend\.venv\Scripts\python.exe backend\examples\browser_demo.py

# Complete automated test suite
backend\.venv\Scripts\python.exe -m pytest backend\tests -v
```
