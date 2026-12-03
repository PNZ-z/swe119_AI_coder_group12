<!-- Jerrick Aguilar, Student ID: 66335000 (testing service setup and verification) -->
# Testing service

The testing service exposes `generate_tests` and `run_tests` at `/mcp`.
The runner starts one disposable Docker container per request, runs the fixed
test files with server-owned pytest settings, and returns counts, case IDs,
logs, and repair diagnostics.

## Clean target environment

The worker image builds `/opt/target`, a venv with only the packages pinned in
`src/ai_coder/shared/target-requirements.txt`, and sets
`AI_CODER_TARGET_PYTHON=/opt/target/bin/python`. The worker runs pytest with that
interpreter, so generated tests see the same packages as the delivered
`requirements.txt`. Without the variable (local development), the worker falls
back to its own interpreter.

`PYTHONPATH` contains only a copy of the two standard-library-only plugins
(`pytest_report` and `pytest_evidence`), not the `ai_coder` package. The worker
does not load pytest-asyncio, so generated tests must be synchronous; the
testing service rejects `async def test_*` and imports outside the pinned stack.
An error during collection that is raised by application code (for example a
missing package or a wrong FastAPI argument), or an `ImportError` from
`import app`, is classified as `application_failure` so repair can remove the
dependency.

## Fixture tests

Run from the repository root after syncing the development dependencies.
These tests use the trusted addition fixture and a fake Gemini response.

```sh
uv sync --locked
uv run --locked pytest -q tests/test_testing_service.py
```

The broken app should report six passed and four failed. The corrected app
should pass the same ten cases.

## Compose runner smoke check

Set `TESTING_ASGI_FACTORY=ai_coder.testing.service:create_app` in `.env`
and configure `GEMINI_API_KEY` and `GEMINI_MODEL` for service startup.
Compose builds the worker image and gives the testing service access to the
Docker engine. Run the fixed suite over the Compose network without calling
Gemini.

```sh
docker compose up --build --wait
docker compose exec -T host python scripts/smoke_testing.py --runner-only --url http://testing:8000/mcp
```

Expect the same ten test cases to go from six passing to ten passing.

## Local live MCP smoke check

Start Docker and set `GEMINI_API_KEY` and `GEMINI_MODEL` in your local `.env`.
Run the testing agent on the host, where it can use the Docker CLI.

```sh
docker build -t ai-coder-test-runner:local .
uv run --locked uvicorn ai_coder.testing.service:create_app --factory --app-dir src --port 8002
```

From a second terminal, call the running service over MCP.

```sh
uv run --locked python scripts/smoke_testing.py
```

The smoke check makes one live test-generation request. It verifies the
requirement mapping and collected count, then runs both revisions of the
addition app through the Docker worker. The default Compose demo uses the
reference testing service.
