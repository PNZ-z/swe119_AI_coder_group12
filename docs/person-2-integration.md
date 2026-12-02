# Person 2 Integration

## Run the Smoke Test

```powershell
uv sync --locked
uv run python scripts/smoke_mcp.py
```

- Starts two independent local MCP service processes on temporary ports.
- Connects through the official SDK using Streamable HTTP.
- Calls `generate_code`, `generate_tests`, `run_tests`, `repair_code`, then `run_tests`.
- Runs ten fixed pytest cases against a known addition CLI. The initial code subtracts, and repair changes it to addition.
- Verifies unchanged collected case IDs, downloads the project ZIP, and runs its CLI.
- Reports actual test counts and zero model API calls. Temporary services and files are cleaned up automatically.

## Run the Host Manually

Start each service in its own terminal from the repository root.

```powershell
uv run uvicorn ai_coder.dev.reference_services:create_generation_app --factory --app-dir src --port 8001
```

```powershell
uv run uvicorn ai_coder.dev.reference_services:create_testing_app --factory --app-dir src --port 8002
```

```powershell
$env:AI_CODER_MODE="mcp"
uv run uvicorn ai_coder.backend.api:app --app-dir src --port 8000
```

Open `http://127.0.0.1:8000/docs`. Use one host worker.

| Mode | Requirements | Generation and testing |
| --- | --- | --- |
| `demo` | Local fixture | Local simulated adapters |
| `mcp` | Local fixture | Actual MCP calls to configured services |
| `live` | Gemini | Actual MCP calls to configured services |

The reference services generate a fixed addition project. Their runner accepts only that known fixture. Person 4 owns isolated execution for arbitrary generated code.

## Live Configuration

- Create a personal `.env` from `.env.example` and set `AI_CODER_MODE=live`, `GEMINI_API_KEY`, and `GEMINI_MODEL`.
- Set `GENERATION_MCP_URL` and `TESTING_MCP_URL` to Persons 3 and 4's services.
- Each model-calling service loads its own key and model settings.
- Live startup validates the key and model configuration. SDK retries are disabled, and tool calls have a configurable timeout.
- `RequirementsAgent` returns structured requirements and assumptions, or rejects applications outside the agreed CLI scope.

## HTTP API

| Endpoint | Behavior |
| --- | --- |
| `POST /tasks` | JSON description, immediately returns task ID |
| `POST /tasks/upload` | Multipart `file`, UTF-8 `.txt` or `.md`, maximum 64 KiB and 20,000 characters |
| `GET /tasks/{id}` | Progress, files, and actual MCP invocation traces |
| `GET /tasks/{id}/result` | Completed, failed, or interrupted output |
| `GET /tasks/{id}/usage` | Model usage JSON download and `X-Usage-Complete` header |
| `GET /tasks/{id}/project` | ZIP containing `project/` and `task-result.json` |

Usage exports sum known provider token totals. Check `usage_complete` in the result or download header when any operation or token total is unavailable.

## Shared Integration Points

| Module | Responsibility |
| --- | --- |
| `shared/config.py` | Local environment settings |
| `shared/model_client.py` | Structured Gemini output and actual call accounting |
| `shared/usage.py` | Per-operation records, call-ID deduplication, per-model totals |
| `shared/mcp_contracts.py` | Four tool request and response models |
| `shared/mcp_server.py` | SDK tool registration and structured argument errors |
| `backend/mcp_client.py` | SDK sessions, tool discovery, validation, timeouts, and traces |
| `backend/requirements.py` | Gemini requirements analysis |

Paths are relative to `src/ai_coder/`. Persons 3 and 4 can register async tool handlers with `create_mcp_app` and reuse the shared models. The host initializes and discovers tools for each operation. All services currently run from this repository using `--app-dir src`.

## Contract Clarifications

These rules extend the initial contract draft.

- The runner owns its pytest configuration and selects files exclusively from the fixed `tests/` bundle. Application files cannot occupy `tests/`. Disable inherited pytest options and automatic plugin loading, and exclude application-owned `conftest.py` from collection.
- Check the merged file tree for duplicate paths and file/directory prefix collisions before writing files.
- Report each unique pytest node ID once. Setup or teardown errors take precedence over assertion failures, followed by skipped and passed results. Count xfail and non-strict xpass as skipped, and strict xpass as failed. Collection failures have separate diagnostics.
- Include `case_ids` for completed collection. Their count must equal the sum of case statuses. The host compares collected IDs across repair rounds.
- Return `application_failure` only for a failure attributable to application code. The host uses this classification to decide repair, including known application collection failures with exit code 2. Inconclusive results end the workflow with their observed counts.
- Runner errors stop the task. Partial error reports allow `exit_code: null` to retain timeout logs. Successful operation reports require the actual exit code.
- With valid operation IDs, `create_mcp_app` validates arguments inside its handler and returns structured `invalid_input` with complete empty usage before model execution. Invalid identities and protocol failures can return ordinary SDK errors, which the host reports with incomplete usage.

## Verification and Remaining Work

```powershell
uv run pytest -q
```

Tests include real SDK calls against independent local service processes, fixed-test repair, structured invalid arguments, uploads, downloads, model-client failures, usage deduplication, and task recovery.

The remaining integration milestone is one live Gemini run against Persons 3 and 4's actual services, followed by Person 1's UI connection and shared startup packaging. A real provider call requires a configured personal key and model.
