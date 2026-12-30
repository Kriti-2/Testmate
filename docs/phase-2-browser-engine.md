# Phase 2: Browser Automation Engine

Phase 2 builds the reusable, asynchronous browser automation layer for TestMate using Python and Playwright. No AI model, FastAPI server, or database is included in this phase—the engine only drives approved local/staging web pages safely and reports structured observations.

## Architecture

```mermaid
flowchart TD
    Config["core/config.py\nBrowserSettings (.env)"] --> Engine["browser/engine.py\nBrowserEngine"]
    Config --> Actions["browser/actions.py\nBrowserActions"]
    Logging["core/logging_config.py\nStructured secret-free logs"] --> Engine
    Logging --> Actions
    Logging --> Observer["browser/observer.py\nBrowserObserver"]

    Engine --> SessionA["BrowserSession A\n(BrowserContext + Page)"]
    Engine --> SessionB["BrowserSession B\n(BrowserContext + Page)"]

    Actions --> SessionA
    Observer --> SessionA
    Observer -- "observation ID -> Locator" --> Actions

    SessionA --> Chromium["Single Chromium Process"]
    SessionB --> Chromium

    DemoServer["tests/fixtures/demo_server.py\nLocal synthetic HTTP app"] -. "http://127.0.0.1:<port>" .-> Chromium
    FutureLLM["Future Phase:\nAI Agent / Gemini Client"] -. "JSON observation" .-> Observer
    FutureLLM -. "Allowlisted action + element ID" .-> Actions
```

## What the browser engine does

The engine provides a clean boundary between **controlling Chromium** and **deciding what to do next**:

- `BrowserEngine` starts Playwright, launches Chromium (headless or visible), creates isolated sessions, tracks active/closed sessions, and always cleans up resources on shutdown or error.
- `BrowserSession` wraps one isolated browser context and its active page.
- `BrowserActions` performs validated, auto-waiting interactions (navigate, click, fill, clear, select dropdown, check/uncheck, press keys, scroll, hover, read text, wait, screenshot, reload, back/forward).
- `BrowserObserver` reads visible interactive elements into a JSON-serialisable dictionary and maps integer observation IDs to Playwright locators.

## Why Playwright is used

- Native `async`/`await` API in Python fits concurrent sessions and future streaming agents.
- Built-in **auto-waiting** checks that elements exist, are visible, and are enabled before interacting—avoiding fragile `time.sleep()` calls.
- Strong support for accessible selectors (`role`, `label`, `data-testid`) and isolated `BrowserContext` objects.
- Ships with managed Chromium binaries for reproducible local testing.

## Browser vs. BrowserContext vs. Page

| Concept | Analogy | Isolation |
| --- | --- | --- |
| **Browser** | One running Chromium application | Shared process managed by `BrowserEngine` |
| **BrowserContext** | One separate Incognito window | Fully isolated cookies, `localStorage`, `sessionStorage`, and cache |
| **Page** | One tab inside that window | Shares storage with its own context, separate from other contexts |

Because each `BrowserSession` gets its own `BrowserContext`, Session A and Session B can test the same local application simultaneously without sharing login state.

## What the DOM is

The **DOM (Document Object Model)** is the live tree of HTML elements that the browser keeps in memory after loading a page (for example `<form>`, `<input>`, `<button>`, and text headings). JavaScript can change the DOM dynamically—such as showing a dashboard after login or revealing a status banner 150ms later—without reloading the page URL.

## What locators are

A **locator** is a Playwright recipe for finding an element on the page right when an action runs. Instead of grabbing a fragile snapshot too early, a locator re-evaluates and waits automatically until the element is ready. TestMate prefers accessible roles, labels, and `data-testid` attributes over brittle CSS paths.

## How asynchronous execution works

Browser calls spend most of their time waiting on Chromium (rendering pages, waiting for timers, loading resources). With Python's `async`, `await`, and `asyncio`:

- `async def` defines a coroutine function that can pause while waiting for I/O.
- `await` pauses the current coroutine so the event loop can do other work until Chromium responds.
- `asyncio.gather(actions_a.navigate(url), actions_b.navigate(url))` lets two isolated sessions navigate concurrently inside one Python process.

## Why multiple browser sessions are needed

Real software testing often requires checking multi-user workflows or confirming that one user's login, permissions, or state changes never leak into another user's view. Running independent `BrowserSession` instances inside one Chromium process keeps memory usage low while guaranteeing full cookie and storage isolation.

## How the observer extracts webpage information

`BrowserObserver.observe()` runs a fixed, read-only JavaScript snapshot inside the page (never arbitrary model-generated code). It:

1. Finds visible headings (`h1`–`h6`) and visible interactive elements (`button`, `a[href]`, `input` except `hidden`, `select`, `textarea`, and common interactive ARIA roles).
2. Records structural metadata only: `id`, `tag`, `role`, `name`, `text`, `placeholder`, `type`, `visible`, `enabled` (plus `checked` for checkboxes/radios).
3. Explicitly **never reads** password values, text input values, hidden inputs, cookies, `localStorage`, or `sessionStorage`.
4. Tags each observed element with a versioned attribute (`data-testmate-obs-id="<version>-<id>"`) and stores an internal mapping from integer `id` to a Playwright `Locator`.
5. Raises `StaleElementError` if an old ID is used after the page URL changes, after `invalidate()`, or after the element disappears.

## How this will connect to an LLM later

In a future phase, the agent loop will stay completely separate from Playwright internals:

1. `BrowserObserver.observe()` produces a small JSON dictionary of visible elements.
2. The LLM receives that JSON and the user's goal, then proposes a structured action (for example: *fill element `1`, click element `2`*).
3. A validator checks the action against an allowlist and step/time limits.
4. `BrowserActions` executes the approved action using the observer's `id -> Locator` map.
5. An independent verification module checks the actual outcome.

Because `BrowserActions` never executes model-generated Python or JavaScript, the model cannot bypass browser safety boundaries.

## How to run the demonstration

From the repository root in PowerShell:

```powershell
backend\.venv\Scripts\python.exe backend\examples\browser_demo.py
```

This launches a visible Chromium window, starts the local synthetic demo server on `127.0.0.1`, prints the JSON observation for Session A, logs in to Session A, verifies Session B stays logged out, saves screenshots to `backend\screenshots\`, prints a summary, and closes all browser resources automatically.

## How to run automated tests

From the repository root in PowerShell:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests
```
