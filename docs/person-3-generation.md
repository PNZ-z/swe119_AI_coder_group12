<!-- Nicole Ying, Student ID: 48093978 (generation service) -->
# Generation service

The generation service exposes `generate_code` and `repair_code` at `/mcp`.
Both tools build a prompt from the shared prompt module, ask Gemini for a
`FileBundle`, clean the returned files, and reply with the model usage of that
operation.

- `generate_code` takes the structured requirements and returns `app.py`,
  `index.html`, `README.md`, and a mapping from each requirement ID to the files
  that implement it.
- `repair_code` also receives the current application, the fixed tests, and the
  test report. It returns updated files. Files the model leaves out are kept from
  the previous version.

## Output checks

Before replying, the service cleans the model's files:

- It drops test files (`tests/`, `test_*.py`, `*_test.py`, `conftest.py`,
  `pytest.ini`), because the testing agent owns the tests.
- It requires `app.py` with `create_app()` and `index.html`.
- It rejects imports outside the pinned stack in
  `src/ai_coder/shared/target-requirements.txt`.
- It writes the pinned `requirements.txt` and the standard `run_tests.py`, and
  adds a README if the model did not return one.
- It keeps only requirement mappings that point to existing files.

If the files are unusable, the service asks Gemini once more with the reason.
If the second answer is also unusable, the tool returns `model_error`. Every
Gemini call, including failed ones, is reported in the tool's usage.

## Unit tests

Run from the repository root after syncing the development dependencies.
These tests use a fake Gemini client and include one call over the real MCP
transport.

```sh
uv sync --locked
uv run --locked pytest -q tests/test_generation_service.py
```

## Live smoke check

Set `GEMINI_API_KEY` and `GEMINI_MODEL` in your local `.env`. The script starts
the generation service on a free port, calls `generate_code` over MCP with a
sample food delivery spec, and checks that the generated app starts and serves
its home page.

```sh
uv run --locked python scripts/smoke_generation.py
```

Options: `--requirements` (a Requirements JSON file), `--timeout` (seconds
allowed for the Gemini call, default 180), and `--factory` (the ASGI factory to
test). Results are written to `artifacts/smoke-generation/<timestamp>/`:
the generated `project/`, `summary.json`, `usage.json`, and `service.log`.

## Compose

To run the real generation agent in Docker Compose, set
`GENERATION_ASGI_FACTORY=ai_coder.generation.service:create_app` in `.env`.