# Person 2: Foundation Milestone

This iteration implements the first two development steps of the architecture plan: shared contracts and a working demo workflow. It is a foundation, not the complete Person 2 implementation.

## Run

From the repository root:

```powershell
uv sync --locked
uv run uvicorn ai_coder.backend.api:app --app-dir src --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs`. Use `POST /tasks` with:

```json
{"description": "Build a calculator CLI"}
```

Copy `task_id` into `GET /tasks/{task_id}` and `GET /tasks/{task_id}/result`.

- Submissions return HTTP 202; busy submissions return 409.
- Invalid input returns 422; unknown task IDs return 404.
- Unfinished results return 409. Failed or interrupted tasks expose saved partial output.
- Use one backend process and one worker. The task slot is process-local.
- Files and results persist in `artifacts/<task_id>/task.json`; restarting marks unfinished tasks interrupted.

## Implemented

- Shared schemas for requirements, file bundles, mappings, operation IDs, events, test outcomes, and tasks.
- Replaceable requirements, generation, and testing interfaces in `backend/ports.py`.
- Demo adapters without credentials, network calls, or generated-code execution.
- Sequential analysis, generation, test generation, execution, and up to two repair attempts.
- Tests generated once and preserved throughout repair.
- Single-task admission, incremental snapshots, failure reporting, and restart handling.
- Real-result grading rules: at least ten cases and 80% passing; simulated outcomes never meet the delivery gate.

## Module Guide

| Module | Responsibility |
| --- | --- |
| `shared/schemas.py` | Shared input/output contracts |
| `backend/ports.py` | Interfaces for future service adapters |
| `backend/demo.py` | Fixed development fixtures |
| `backend/storage.py` | Atomic JSON task snapshots |
| `backend/workflow.py` | Task slot, stage transitions, and repair loop |
| `backend/api.py` | Application factory, lifecycle, and HTTP routes |

Paths are relative to `src/ai_coder/`. Source is loaded through `--app-dir src`; pytest uses the configured source path. Installing the shared package across separate service images belongs to the integration milestone.

## Demo Semantics

- Every task reports `mode: "demo"`.
- Requirements and application files are fixed examples; they do not implement the submitted description.
- Test outcomes report `simulated: true`. The example suite contains only one preview test and is never executed by this backend.
- Events identify demo operations, not actual MCP calls.
- Usage tracking is not implemented; `usage_complete` stays false and no usage totals are invented.

## Verification

```powershell
uv run pytest -q
```

Tests cover request validation, path boundaries, delivery calculations, HTTP behavior, persistence, busy submissions, repair limits, unchanged tests, failures, and restart recovery. Tests need no Gemini key or running MCP service.

## Next Iterations

1. Add the Gemini client, per-attempt usage records and aggregation, and real requirements analysis.
2. Define typed MCP request/response envelopes with operation usage and connect Persons 3 and 4 through adapters implementing the existing ports.
3. Add timeouts, incomplete-usage reporting, real MCP traces, and integration tests.
4. Add text-file uploads, usage JSON, project ZIP downloads, and service packaging with Person 1.

Keep API handlers thin. Preserve workflow behavior while replacing adapters, and keep demo data separate from real results.
