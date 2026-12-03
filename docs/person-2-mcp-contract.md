# MCP Tool Contract v1 Draft

Person 2 owns the host and shared contract. Person 3 serves `generate_code` and `repair_code`. Person 4 serves `generate_tests` and `run_tests`. The host uses MCP over Streamable HTTP for both services.

## Shared Demo Scope

- Generate one core business workflow using Python, FastAPI, one HTML page, minimal CSS and JavaScript, and in-memory seeded data. Record simulations and state reset after restart in the requirements assumptions.
- Every request carries a `spec` with `framework: fastapi`, `frontend: single_html`, `storage: memory`, `entrypoint: app:app`, `min_tests: 10`, and `min_pass_rate: 0.8`. It also carries `dependencies`, the pinned packages from `src/ai_coder/shared/target-requirements.txt` (for example `"fastapi": "0.165.0"`). The shared model supplies these fixed defaults when omitted and rejects any other value.
- `target-requirements.txt` is the single dependency list for generated projects. The testing worker installs it in a clean venv, the generation service writes it as the delivered `requirements.txt`, and both services reject generated imports outside it (plus the standard library and the project's own modules). FastAPI `Form`, `File`, and `UploadFile` are rejected because they need `python-multipart`. Generated tests must be synchronous.
- Return `app.py` with `create_app()` and a module-level `app`, `index.html`, `requirements.txt`, `README.md`, and `run_tests.py`. The testing service owns `tests/` and creates at least ten meaningful cases using pytest and HTTPX. Include page availability, the core workflow, invalid inputs, and edge cases.
- Reuse `shared/prompts.py` across model-calling agents. Requirements analysis uses `DEMO_SCOPE`, and Persons 3 and 4 can call `build_tool_prompt(tool, request)` for generation, repair, and test generation. `run_tests` executes the fixed tests directly.
- The host retains the actual delivery gate of at least ten cases and at least 80% passing, with a maximum of two repair attempts.

## Wire Format

- `TOOL_CONTRACTS` in `src/ai_coder/shared/mcp_contracts.py` maps each tool name to its Pydantic request and response models. Publish their `model_json_schema()` output as `inputSchema` and `outputSchema`.
- The host sends the request in `tools/call` → `params.arguments`. The service echoes the host's `task_id` and `operation_id` in `structuredContent`. The host verifies both IDs before using the reply.
- A completed operation returns `result.status: "ok"` and `result.data`, with MCP `isError: false`. A tool failure with known IDs returns `result.status: "error"` and `result.error`, with `isError: true`. Keep `structuredContent` on either branch and include its serialized JSON in a text block for compatibility. The host validates both branches explicitly. See the [MCP tools specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools).
- Unknown tools and malformed MCP messages use JSON-RPC errors. If a reply is missing, has invalid IDs, or fails validation, the host reports the call failure and marks its usage incomplete. A timeout does not trigger automatic replay.
- With valid IDs, `shared/mcp_server.py` validates arguments inside its SDK handler and returns structured `invalid_input` with complete empty usage before model execution. Invalid identities can return an ordinary SDK tool error, which the host reports with incomplete usage.
- Files carry UTF-8 text and project-relative POSIX paths. Mappings reference requirement IDs and paths within the returned bundle. A repair returns the full replacement application bundle. The host retains the original test bundle and rejects colliding application paths.
- Reserve `tests/` for the fixed test bundle. Before materialization, reject duplicate paths and file/directory prefix conflicts across the merged file tree, including case-insensitive aliases.

## Test Results and Repair

| `run_tests` reply | Meaning | Host action |
| --- | --- | --- |
| `ok` / `passed` | At least one case ran and all passed | Finish and calculate the delivery grade |
| `ok` / `application_failure` | Exit code `1` or `2` with details attributable to application code, including an application syntax error or an error raised by application code while the tests import it (such as a missing dependency or a wrong FastAPI argument) | Repair if the task has attempts left |
| `ok` / `inconclusive` | Insufficient evidence, such as skipped cases or no collected tests | Report the observed result |
| `error` / `runner_error` or `timeout` | Execution service could not complete the run | Fail the task and preserve any partial runner report |

- An assertion failure rooted in application behavior or a collection error positively traced to generated application syntax can be an `application_failure`. Internal pytest errors and collection failures whose cause is unknown are `runner_error`.
- Reports carry counts, exit code, stdout, stderr, and failure details. The host computes pass rate and the delivery gate. It invalidates the previous report when a new application bundle replaces the tested bundle.
- The runner uses its own pytest configuration, explicit fixed-test paths, and controlled plugin settings. Exclude application-owned pytest configuration and `conftest.py` from collection. Use the same test bundle on every run.
- Report each unique node ID once in `case_ids`. Setup and teardown errors take precedence over assertion failures, followed by skipped and passed results. Count xfail and non-strict xpass as skipped, and strict xpass as failed. Keep collection diagnostics separate from case counts. The host checks that collected IDs stay unchanged across repairs.
- Normal reports require an observed `exit_code`. `ToolError.report` accepts a partial report with `exit_code: null`, preserving stdout and stderr captured before a timeout.
- The testing adapter preserves `classification` in the backend outcome. The workflow repairs only `application_failure`, including known application collection failures with exit code 2.

## Usage

- Each outgoing model attempt produces one `usage.calls` record with `call_id`, `agent`, `model`, `status`, and `total_tokens`. The enclosing IDs apply to every record. Explicit retries get new call IDs.
- Use `total_tokens: null` for unknown usage and set `usage.complete: false`. Return all available records on tool errors. A successful `run_tests` uses `{"complete": true, "calls": []}` because it executes tests without a model.
- The host deduplicates by call ID across operations and aggregates known usage by model. Unknown tokens or missing operation usage make the task's usage report incomplete.

## JSON Examples

Each example shows `arguments` and `structuredContent` with the outer MCP error flag. File bundles are shortened to illustrate the payload shape.

### Generate Code

```json
{
  "tool": "generate_code",
  "arguments": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000010", "requirements": {"title": "Greeting Web Demo", "summary": "Display Hello in a browser.", "requirements": [{"id": "REQ-001", "description": "Display a greeting on the page.", "acceptance_criteria": ["GET / returns a page containing Hello"]}]}, "spec": {"framework": "fastapi", "frontend": "single_html", "storage": "memory", "entrypoint": "app:app", "min_tests": 10, "min_pass_rate": 0.8}},
  "isError": false,
  "structuredContent": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000010", "result": {"status": "ok", "data": {"files": [{"path": "app.py", "content": "from pathlib import Path\nfrom fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\n\ndef create_app():\n    app = FastAPI()\n    @app.get('/', response_class=HTMLResponse)\n    def home():\n        return Path(__file__).with_name('index.html').read_text(encoding='utf-8')\n    return app\n\napp = create_app()\n"}, {"path": "index.html", "content": "<!doctype html><html><h1>Hi</h1></html>"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["app.py", "index.html"]}]}}, "usage": {"complete": true, "calls": [{"call_id": "00000000-0000-4000-8000-000000000020", "agent": "generation", "model": "gemini-model-id", "status": "succeeded", "total_tokens": 120}]}}
}
```

### Generate Tests

```json
{
  "tool": "generate_tests",
  "arguments": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000011", "requirements": {"title": "Greeting Web Demo", "summary": "Display Hello in a browser.", "requirements": [{"id": "REQ-001", "description": "Display a greeting on the page.", "acceptance_criteria": ["GET / returns a page containing Hello"]}]}, "application": {"files": [{"path": "app.py", "content": "from pathlib import Path\nfrom fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\n\ndef create_app():\n    app = FastAPI()\n    @app.get('/', response_class=HTMLResponse)\n    def home():\n        return Path(__file__).with_name('index.html').read_text(encoding='utf-8')\n    return app\n\napp = create_app()\n"}, {"path": "index.html", "content": "<!doctype html><html><h1>Hi</h1></html>"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["app.py", "index.html"]}]}, "spec": {"framework": "fastapi", "frontend": "single_html", "storage": "memory", "entrypoint": "app:app", "min_tests": 10, "min_pass_rate": 0.8}},
  "isError": false,
  "structuredContent": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000011", "result": {"status": "ok", "data": {"files": [{"path": "tests/test_app.py", "content": "import asyncio\nimport httpx\nfrom app import create_app\n\ndef test_greeting():\n    async def check():\n        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url='http://demo') as client:\n            response = await client.get('/')\n            assert response.status_code == 200 and 'Hello' in response.text\n    asyncio.run(check())\n"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["tests/test_app.py"]}]}}, "usage": {"complete": true, "calls": [{"call_id": "00000000-0000-4000-8000-000000000021", "agent": "testing", "model": "gemini-model-id", "status": "succeeded", "total_tokens": 150}]}}
}
```

### Run Tests

```json
{
  "tool": "run_tests",
  "arguments": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000012", "application": {"files": [{"path": "app.py", "content": "from pathlib import Path\nfrom fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\n\ndef create_app():\n    app = FastAPI()\n    @app.get('/', response_class=HTMLResponse)\n    def home():\n        return Path(__file__).with_name('index.html').read_text(encoding='utf-8')\n    return app\n\napp = create_app()\n"}, {"path": "index.html", "content": "<!doctype html><html><h1>Hi</h1></html>"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["app.py", "index.html"]}]}, "tests": {"files": [{"path": "tests/test_app.py", "content": "import asyncio\nimport httpx\nfrom app import create_app\n\ndef test_greeting():\n    async def check():\n        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url='http://demo') as client:\n            response = await client.get('/')\n            assert response.status_code == 200 and 'Hello' in response.text\n    asyncio.run(check())\n"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["tests/test_app.py"]}]}, "spec": {"framework": "fastapi", "frontend": "single_html", "storage": "memory", "entrypoint": "app:app", "min_tests": 10, "min_pass_rate": 0.8}},
  "isError": false,
  "structuredContent": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000012", "result": {"status": "ok", "data": {"classification": "application_failure", "report": {"passed": 0, "failed": 1, "skipped": 0, "errored": 0, "exit_code": 1, "stdout": "1 failed", "stderr": "", "failure_details": ["test_greeting: expected Hello, got Hi"]}}}, "usage": {"complete": true, "calls": []}}
}
```

### Repair Code

```json
{
  "tool": "repair_code",
  "arguments": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000013", "requirements": {"title": "Greeting Web Demo", "summary": "Display Hello in a browser.", "requirements": [{"id": "REQ-001", "description": "Display a greeting on the page.", "acceptance_criteria": ["GET / returns a page containing Hello"]}]}, "application": {"files": [{"path": "app.py", "content": "from pathlib import Path\nfrom fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\n\ndef create_app():\n    app = FastAPI()\n    @app.get('/', response_class=HTMLResponse)\n    def home():\n        return Path(__file__).with_name('index.html').read_text(encoding='utf-8')\n    return app\n\napp = create_app()\n"}, {"path": "index.html", "content": "<!doctype html><html><h1>Hi</h1></html>"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["app.py", "index.html"]}]}, "tests": {"files": [{"path": "tests/test_app.py", "content": "import asyncio\nimport httpx\nfrom app import create_app\n\ndef test_greeting():\n    async def check():\n        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url='http://demo') as client:\n            response = await client.get('/')\n            assert response.status_code == 200 and 'Hello' in response.text\n    asyncio.run(check())\n"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["tests/test_app.py"]}]}, "outcome": {"passed": 0, "failed": 1, "skipped": 0, "errored": 0, "exit_code": 1, "stdout": "1 failed", "stderr": "", "failure_details": ["test_greeting: expected Hello, got Hi"]}, "spec": {"framework": "fastapi", "frontend": "single_html", "storage": "memory", "entrypoint": "app:app", "min_tests": 10, "min_pass_rate": 0.8}},
  "isError": false,
  "structuredContent": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000013", "result": {"status": "ok", "data": {"files": [{"path": "app.py", "content": "from pathlib import Path\nfrom fastapi import FastAPI\nfrom fastapi.responses import HTMLResponse\n\ndef create_app():\n    app = FastAPI()\n    @app.get('/', response_class=HTMLResponse)\n    def home():\n        return Path(__file__).with_name('index.html').read_text(encoding='utf-8')\n    return app\n\napp = create_app()\n"}, {"path": "index.html", "content": "<!doctype html><html><h1>Hello</h1></html>"}], "mappings": [{"requirement_id": "REQ-001", "paths": ["app.py", "index.html"]}]}}, "usage": {"complete": true, "calls": [{"call_id": "00000000-0000-4000-8000-000000000022", "agent": "generation", "model": "gemini-model-id", "status": "succeeded", "total_tokens": 135}]}}
}
```

### Runner Error on Rerun

This response belongs to a new `run_tests` call with the repaired application and original tests.

```json
{
  "tool": "run_tests",
  "isError": true,
  "structuredContent": {"task_id": "00000000-0000-4000-8000-000000000001", "operation_id": "00000000-0000-4000-8000-000000000014", "result": {"status": "error", "error": {"code": "runner_error", "message": "pytest reported an internal error.", "report": {"exit_code": 3, "stderr": "INTERNALERROR"}}}, "usage": {"complete": true, "calls": []}}
}
```
