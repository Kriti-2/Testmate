# TestMate

TestMate is an AI-powered software testing platform being built for authorised testing of local, development, and staging environments. The long-term goal is an autonomous QA workflow: describe a scenario in natural language, let the system interact with a web application, check the business outcome independently, and produce a bug report that a person can reproduce.

This repository is at **Phase 1: project initialisation**. The layout, Python toolchain, and a Playwright/Chromium smoke test are in place. The agent, model integration, browser automation engine, API, dashboard, and data stores are not implemented.

## Problem

Manual exploratory testing does not scale when a product has many user flows, and traditional scripts break whenever the interface changes. Teams then spend time reconstructing what happened from incomplete notes and screenshots. An automated system has to observe the real page, take constrained actions, and prove whether the expected outcome occurred.

## Proposed solution

TestMate will separate three responsibilities that are easy to mix together:

1. **Reasoning.** A model turns a natural-language scenario into a proposed next action.
2. **Execution.** A browser runner validates that action and performs it in an isolated browser context.
3. **Verification.** A separate checker decides whether the business outcome happened, using evidence rather than the model's own claim.

Later phases will record screenshots and traces, write structured bug reports, and emit Playwright regression tests from a completed run. None of that behaviour exists yet.

## Planned features

These are targets, not current capabilities:

- Natural-language test scenario generation
- Autonomous browser navigation and interaction
- DOM and accessibility-tree extraction
- Multimodal page understanding
- Multi-agent and multi-user workflow testing
- Controlled network failure and recovery simulation
- Independent business-outcome verification
- Screenshots and execution recordings
- Structured bug reports with reproduction steps
- Generated Playwright regression tests
- Real-time execution dashboard
- Execution history and analytics
- GitHub integration and deployment testing
- Persistent agent memory and workflow management

## Proposed architecture

```text
frontend (later)          backend
Next.js dashboard  <--->  FastAPI
                              |
                              +-- services        use-case coordination
                              +-- agents          model loop, limits, memory
                              +-- llm             provider-neutral model client
                              +-- browser         Playwright execution
                              +-- verification    outcome checks
                              +-- workers         background runs
                              |
                           PostgreSQL, Redis, object storage
```

The frontend will present runs and reports. The API will accept authorised test requests and stream status. Agents will propose actions. The browser package will be the only code allowed to drive Chromium. Verification will consume observations and decide pass or fail. Workers will run longer sessions outside the request process. Phase 1 creates these directories so later work has a stable place to land. It does not connect them.

## Technology stack

| Area | Choice | Why it is planned | Used now |
| --- | --- | --- | --- |
| Frontend | Next.js, TypeScript, Tailwind CSS | Dashboard and live run views | No |
| API | Python, FastAPI, Pydantic | Typed HTTP boundary | No |
| Persistence | SQLAlchemy, PostgreSQL, pgvector | Runs, reports, later retrieval | No |
| Models | Gemini first, then a provider-neutral client | Structured actions without locking the design to one vendor | No |
| Agent orchestration | Custom loop first, LangGraph later | A small loop is easier to audit before adding a framework | No |
| Browser | Python Playwright, Chromium | Asynchronous, isolated browser contexts | Smoke test only |
| Jobs and live updates | Celery, Redis, WebSockets | Long runs and a live dashboard | No |
| Delivery | Docker, GitHub Actions, S3-compatible storage | Repeatable environments and artifacts | No |
| Tests | pytest, pytest-asyncio | Async tests for browser and service code | Yes |

## Repository layout

```text
Testmate/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   ├── api/routes/
│   │   ├── browser/
│   │   ├── core/
│   │   ├── database/
│   │   ├── llm/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── utils/
│   │   ├── verification/
│   │   ├── workers/
│   │   └── main.py
│   ├── tests/
│   ├── .env.example
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/
├── docs/
└── README.md
```

`backend/.venv/` is created locally and is not committed.

## Installation

Requirements: Windows, Python 3.13, and network access for the Chromium download. Commands below use PowerShell from the repository root.

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m playwright install chromium
```

Optional activation, if the current PowerShell execution policy allows it:

```powershell
backend\.venv\Scripts\Activate.ps1
```

Copy `backend/.env.example` to `backend/.env` only when a later phase needs configuration. Phase 1 does not read environment variables.

Run the smoke test:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests
```

The test launches headless Chromium, loads an in-memory HTML page, and checks the title and status text. It does not open a public website.

## Development roadmap

1. **Project initialisation.** Layout, toolchain, and Chromium smoke test. Current phase.
2. **Configuration and application shell.** Settings, logging, and a minimal FastAPI process.
3. **Browser execution.** Authorised navigation, isolated contexts, and validated actions.
4. **Model client.** Provider-neutral structured output, starting with Gemini.
5. **Agent loop.** Bounded observe-decide-act cycle with the model kept apart from the browser.
6. **Verification and reporting.** Independent outcome checks, screenshots, and bug reports.
7. **Product surface.** Dashboard, history, persistence, and background workers.
8. **Delivery.** Regression-test generation, GitHub integration, and deployment testing.

## Current status

- The Git repository tracks the initial project structure.
- Python dependencies for this phase are Playwright, python-dotenv, pytest, and pytest-asyncio.
- Chromium is installed for Playwright on the developer machine, not stored in Git.
- `backend/app/main.py` raises `NotImplementedError` if run. That is intentional.
- No AI agent, model API, browser automation engine, web application, database, queue, or container setup is included.

## Licence

No licence is selected yet.
