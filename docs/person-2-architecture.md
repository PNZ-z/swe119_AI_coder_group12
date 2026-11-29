# Person 2: Workflow & Models

Architecture and module ownership. The current generated target is a minimal browser demo.

## Architecture

```text
Frontend (Person 1)
  | HTTP: submit, poll, view results, download
  v
FastAPI Backend (Person 2)
  |-- Requirements Agent --> Shared Gemini Client
  |-- Task Storage --> artifacts/<task_id>/
  |-- MCP Client --> Generation Server (Person 3)
  |                    `--> Shared Gemini Client
  `-- MCP Client --> Testing Server (Person 4)
                       |-- Shared Gemini Client
                       `-- Isolated pytest Runner
```

- Python services; Pydantic shared schemas; MCP over Streamable HTTP.
- Each developer runs all three services locally with their own Gemini key.
- Docker Compose starts the integrated system; Person 1 owns startup packaging.
- The backend controls the workflow. Agents generate content within their assigned step.
- MCP exchanges file contents, so services do not require a shared filesystem.

## Ownership

- **Person 1:** frontend submission, progress, results, and download controls.
- **Person 2:** task API, requirements agent, orchestration, storage, shared schemas, Gemini client, and usage aggregation.
- **Person 3:** code generation and repair MCP tools.
- **Person 4:** test generation, execution, and isolation MCP tools.

## Proposed Source Layout

```text
src/ai_coder/
  shared/                 # Pydantic schemas, config, Gemini client, usage
  backend/                # API, requirements agent, workflow, storage, MCP clients
  generation/             # Person 3 service
  testing/                # Person 4 service
tests/                    # Repository unit and integration tests
artifacts/<task_id>/       # Task state, files, events, results, usage
```

- All services import the same shared Python package.
- Runtime artifacts and personal configuration stay outside Git.

## Workflow

1. Accept text or a `.txt` / `.md` upload and return a task ID immediately.
2. Analyze requirements into a title, summary, assumptions, and requirements with IDs such as `REQ-001` and acceptance criteria.
3. Generate application files and requirement-to-file mappings.
4. Generate tests and requirement-to-test mappings once.
5. Execute tests; repair application code and rerun unchanged tests when needed.
6. Finish when all tests pass or two repair attempts are exhausted.
7. Save actual results, usage, and the downloadable project.

- Generate one core workflow using Python, FastAPI, one HTML page, and in-memory seeded data.
- Resolve ambiguity through explicit assumptions. Simulate external capabilities and record that state resets after restart.
- Process one task at a time; reject additional submissions as busy.
- Use local files without a database or queue. After restart, retain results and mark unfinished tasks interrupted; do not resume automatically.
- Send application failures through repair. Report missing credentials, unavailable services, and other infrastructure failures directly.

## HTTP API

| Endpoint | Purpose |
| --- | --- |
| `POST /tasks` | Submit text or a requirement file; return task ID |
| `GET /tasks/{id}` | Status and ordered execution events; frontend polls every two seconds |
| `GET /tasks/{id}/result` | Requirements, files, mappings, test results, usage, and errors |
| `GET /tasks/{id}/usage` | Download per-model usage JSON |
| `GET /tasks/{id}/project` | Download generated project ZIP |

Progress stages: `analyzing`, `generating`, `testing`, `repairing`, `completed`, `failed`, `interrupted`. Completion and grading success are separate result fields.

## MCP Contracts

Every request carries `task_id` and `operation_id`. Files use `{path, content}` with project-relative paths.

| Tool | Input | Output |
| --- | --- | --- |
| `generate_code` | Requirements | Application files, requirement mappings, usage |
| `repair_code` | Requirements, application files, fixed tests, failure details | Updated application files, mappings, usage |
| `generate_tests` | Requirements, application files | Test files, requirement mappings, usage |
| `run_tests` | Application files, test files | Counts, failure details, stdout, stderr, exit code |

- Responses include operation identity, success/error status, data, and available usage records, including on caught failures.
- The backend preserves test files during repair and records actual MCP events.
- Do not automatically retry MCP generation calls after a timeout.
- Generated files remain within the task workspace; Person 4 applies execution limits.

## Generated Project Contract

```text
app.py                    # create_app() factory and app; uvicorn app:app
index.html                # One browser page with minimal CSS and JavaScript
requirements.txt          # Application dependencies
tests/test_*.py            # At least 10 meaningful pytest cases
run_tests.py              # Automatic test runner
README.md                 # Install, run, and test instructions
```

- Report passed, failed, skipped, and errored counts separately.
- The delivery gate requires at least 10 tests and an actual pass rate of at least 80%; skipped tests do not count as passed.
- Continue repair below 100% while attempts remain. Preserve results even when the delivery gate is missed.

## Gemini Configuration & Usage

```dotenv
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=chosen_model_id
```

- Commit `.env.example`; each developer supplies an ignored `.env`.
- Each service loads its own configuration and checks it at startup.
- Compose injects credentials into model-calling services. Keep keys out of the frontend, MCP payloads, logs, generated execution environments, and images.
- All model calls use the shared client, including analysis, generation, testing, repair, and retries.
- Record a unique call ID, task ID, operation ID, agent, model, status, and provider-reported token usage.
- Count each outgoing API attempt, including failures and explicit retries. Disable hidden SDK retries so attempts remain observable.
- Services return operation usage; the backend deduplicates by call ID and aggregates by model.
- Mark missing usage as unknown. On incomplete reporting, set `usage_complete: false` in task results and identify the missing operation; never invent token counts.
- Export known totals in the required shape; incomplete reports represent recorded usage only:

```json
{"model-name": {"numApiCalls": 3, "totalTokens": 1200}}
```

## Development Order & Checks

1. Define shared schemas and example MCP requests/responses with Persons 3 and 4.
2. Build the task API, storage, and complete workflow using fake MCP responses.
3. Add the Gemini client, usage tracking, and requirements agent.
4. Connect real MCP services and verify generation, fixed-test repair, results, and downloads.

- Test transitions, the two-repair limit, busy submissions, restart handling, and usage deduplication.
- Test failed model attempts and incomplete usage without charging real API calls.
- Finish with a real Gemini/MCP run and verify the downloaded project independently.
- Add working setup commands when implementation exists.
