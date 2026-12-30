# TestMate

TestMate is an AI-powered software testing platform being built for authorised testing of local, development, and staging environments. The long-term goal is an autonomous QA workflow: describe a scenario in natural language, let the system interact with a web application, check the business outcome independently, and produce a bug report that a person can reproduce.

This repository is at **Phase 2 / 2.5: Browser Automation Engine (Hardened)**. The project layout, Python toolchain, environment-backed browser configuration, centralised privacy sanitisation, structured logging, concurrency-safe asynchronous Playwright browser engine, isolated session management, reusable browser actions, origin navigation guard, versioned secret-safe DOM observer, local synthetic demo app, visible demonstration script, and automated tests are in place. The AI model client, agent loop, FastAPI endpoints, dashboard, database, and background workers are not implemented yet.

## Problem

Manual exploratory testing does not scale when a product has many user flows, and traditional scripts break whenever the interface changes. Teams then spend time reconstructing what happened from incomplete notes and screenshots. An automated system has to observe the real page, take constrained actions, and prove whether the expected outcome occurred.

## Proposed solution

TestMate separates three responsibilities that are easy to mix together:

1. **Reasoning (later).** A model turns a natural-language scenario into a proposed next action.
2. **Execution (Phase 2).** A browser runner validates that action against approved origins and performs it in an isolated browser context.
3. **Verification (later).** A separate checker decides whether the business outcome happened, using evidence rather than the model's own claim.

Later phases will add an LLM client, bounded agent loop, independent verification, bug reports, and generated Playwright regression tests.

## Planned features

These remain future targets unless marked current:

- Natural-language test scenario generation
- **Autonomous browser navigation and interaction layer (Phase 2 engine ready; no AI yet)**
- **DOM and accessibility-style interactive element observation (Phase 2 ready)**
- Multimodal page understanding
- Multi-agent and multi-user workflow testing (**isolated concurrent sessions ready in Phase 2**)
- Controlled network failure and recovery simulation
- Independent business-outcome verification
- Screenshots and execution recordings (**screenshots ready in Phase 2**)
- Structured bug reports with reproduction steps
- Generated Playwright regression tests
- Real-time execution dashboard
- Execution history and analytics
- GitHub integration and deployment testing
- Persistent agent memory and workflow management

## Current architecture (Phase 2)

```text
core (config, logging)
  |
  v
browser/engine.py  --->  BrowserSession (isolated BrowserContext + Page)
                            |               |
                            v               v
                  browser/actions.py   browser/observer.py
                  (validated actions)  (JSON DOM snapshot + ID -> Locator map)
```

For full beginner-friendly documentation and a Mermaid diagram, see [docs/phase-2-browser-engine.md](docs/phase-2-browser-engine.md).

## Technology stack

| Area | Choice | Why it is planned | Used now |
| --- | --- | --- | --- |
| Frontend | Next.js, TypeScript, Tailwind CSS | Dashboard and live run views | No |
| API | Python, FastAPI, Pydantic | Typed HTTP boundary | No |
| Persistence | SQLAlchemy, PostgreSQL, pgvector | Runs, reports, later retrieval | No |
| Models | Gemini first, then a provider-neutral client | Structured actions without locking the design to one vendor | No |
| Agent orchestration | Custom loop first, LangGraph later | A small loop is easier to audit before adding a framework | No |
| Browser | Python Playwright, Chromium | Asynchronous, isolated browser contexts | Yes (Phase 2 engine) |
| Config & logging | `python-dotenv`, stdlib `logging` | Environment-backed settings and secret-free logs | Yes |
| Jobs and live updates | Celery, Redis, WebSockets | Long runs and a live dashboard | No |
| Delivery | Docker, GitHub Actions, S3-compatible storage | Repeatable environments and artifacts | No |
| Tests | `pytest`, `pytest-asyncio` | Async tests for browser and service code | Yes |

## Repository layout

```text
Testmate/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   ├── api/routes/
│   │   ├── browser/
│   │   │   ├── __init__.py
│   │   │   ├── actions.py
│   │   │   ├── engine.py
│   │   │   ├── exceptions.py
│   │   │   ├── navigation.py
│   │   │   ├── observe_dom.js
│   │   │   ├── observer.py
│   │   │   └── sessions.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── config.py
│   │   │   ├── logging_config.py
│   │   │   └── privacy.py
│   │   ├── database/
│   │   ├── llm/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── utils/
│   │   ├── verification/
│   │   ├── workers/
│   │   └── main.py
│   ├── examples/
│   │   └── browser_demo.py
│   ├── tests/
│   │   ├── fixtures/
│   │   │   ├── demo_app/
│   │   │   └── demo_server.py
│   │   ├── conftest.py
│   │   ├── test_browser_actions.py
│   │   ├── test_browser_engine.py
│   │   ├── test_browser_observer.py
│   │   ├── test_config.py
│   │   ├── test_main.py
│   │   ├── test_phase2_5_regressions.py
│   │   └── test_playwright_smoke.py
│   ├── .env.example
│   ├── pytest.ini
│   └── requirements.txt
├── docs/
│   └── phase-2-browser-engine.md
├── frontend/
└── README.md
```

`backend/.venv/` and generated `backend/screenshots/` are created locally and ignored by Git.

## Installation

Requirements: Windows, Python 3.13, and network access for the Chromium download. Commands below use PowerShell from the repository root.

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m playwright install chromium
```

Optionally copy `backend/.env.example` to `backend/.env` to override defaults such as `HEADLESS`, `BROWSER_TIMEOUT`, `NAVIGATION_TIMEOUT`, `VIEWPORT_WIDTH`, `VIEWPORT_HEIGHT`, `SCREENSHOT_DIRECTORY`, and `ALLOWED_TEST_ORIGINS`. By default, only local test origins (`http://127.0.0.1`, `http://localhost`) are allowed.

## Running the tests and demo

Run the full automated test suite from the repository root:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests
```

Run the visible Chromium demonstration from the repository root:

```powershell
backend\.venv\Scripts\python.exe backend\examples\browser_demo.py
```

The demo starts a local synthetic HTTP server, opens two isolated browser sessions in visible Chromium, logs in to Session A using observation IDs, verifies Session B stays logged out, saves screenshots to `backend\screenshots\`, prints a summary, and shuts down all resources cleanly.

## Development roadmap

1. **Project initialisation.** Layout, toolchain, and Chromium smoke test. *(Completed)*
2. **Browser automation engine.** Configuration, logging, `BrowserEngine`, isolated sessions, `BrowserActions`, `BrowserObserver`, local demo app, demo script, and tests. *(Current phase)*
3. **API shell / Model client.** FastAPI process or provider-neutral structured LLM output (starting with Gemini).
4. **Agent loop.** Bounded observe-decide-act cycle keeping the model apart from the browser.
5. **Verification and reporting.** Independent outcome checks, screenshots, and bug reports.
6. **Product surface.** Dashboard, history, persistence, and background workers.
7. **Delivery.** Regression-test generation, GitHub integration, and deployment testing.

## Current status

- `BrowserEngine`, `BrowserSession`, `BrowserActions`, and `BrowserObserver` are implemented with explicit exceptions and secret-free logging.
- `backend/app/main.py` intentionally still raises `NotImplementedError` because FastAPI endpoints belong to a later phase.
- Python dependencies remain unchanged from Phase 1 (`playwright`, `python-dotenv`, `pytest`, `pytest-asyncio`).
- No AI agent, Gemini API client, FastAPI server, database, Redis/Celery queue, frontend dashboard, or Docker configuration is included yet.

## Licence

No licence is selected yet.
