# Development Environment

## Project Convention

- Use uv and Python 3.14.2 for local development.
- Keep one `pyproject.toml`, one generated `uv.lock`, and one `.venv` for all three services.
- Declare runtime dependencies in `[project.dependencies]` and test tools in `[dependency-groups].dev`.
- Commit `uv.lock` after dependency resolution succeeds; it records exact resolved versions, including transitive dependencies.
- Keep generated applications on their own `requirements.txt` contract.

## First Setup

Install uv using the [official instructions](https://docs.astral.sh/uv/getting-started/installation/). From the repository root:

```powershell
uv sync
Copy-Item .env.example .env
```

- `uv sync` creates `.venv`, resolves dependencies, and creates `uv.lock` if absent. uv can download the pinned Python version when needed.
- Once `uv.lock` is committed, use `uv sync --locked` to install without changing it.
- Set your own `GEMINI_API_KEY` and the team's `GEMINI_MODEL` in `.env`.
- Select `.venv` as your editor's Python environment.
- The services and shared model client are not implemented yet. They must load `.env` explicitly; uv does not make this application code exist.

## Dependencies

| Dependency | Purpose |
| --- | --- |
| `fastapi`, `uvicorn` | Task API and HTTP server |
| `mcp` | MCP clients and servers |
| `google-genai` | Gemini API client |
| `pydantic` | Shared validated schemas |
| `httpx` | HTTP integration and API testing |
| `python-dotenv` | Local environment configuration |
| `python-multipart` | Requirement file uploads |
| `pytest`, `pytest-asyncio` | Unit, integration, and async tests |

## Daily Commands

```powershell
uv sync --locked
uv add package-name
uv add --dev package-name
uv run python --version
```

- Commit `pyproject.toml` and `uv.lock` together when dependencies change.
- Add `uv run pytest` to verification once tests exist; the repository currently has no tests or runnable services.
- Until source packaging is introduced, `tool.uv.package = false` installs dependencies only.
- For a restricted global cache, use `uv --cache-dir .uv-cache sync --locked`; `.uv-cache/` is ignored.

## Before Pushing

- Run `uv sync` to generate the lockfile if it does not exist, then `uv sync --locked` to verify it.
- Run `uv pip check` and confirm the declared modules import from `.venv`.
- Include `pyproject.toml`, `uv.lock`, `.python-version`, `.env.example`, `.gitignore`, and this guide.
- Exclude `.env`, `.venv/`, `.uv-cache/`, `artifacts/`, and `AGENTS.md`.
- A configured dependency list alone does not verify installation; complete the sync before sharing the environment as ready.
