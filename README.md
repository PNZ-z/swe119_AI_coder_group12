# AI Coder — Group 12

SWE119 final project: a multi-agent system that turns requirements into runnable Python applications and tests through MCP.

# Quick start (instructions for TAs)

## 1. Set up `.env`

Copy `.env.example` to `.env` in the repository root and set `GEMINI_API_KEY` to your own Gemini API key. The other values are already set for the demo:

- `COMPOSE_AI_CODER_MODE=live` runs requirements analysis with Gemini.
- `GENERATION_ASGI_FACTORY` and `TESTING_ASGI_FACTORY` point to our generation and testing agents.
- `GEMINI_MODEL=gemini-3.5-flash-lite` is the model we used in our demo.

## 2. Start the system

Start Docker Desktop, then run from the repository root:

```sh
docker compose up --build --wait
```

The first build takes a few minutes. When all three containers (host, generation, testing) are healthy, open <http://localhost:8080/>. The header should show **LIVE Mode**.

## 3. Generate the application

Paste this into the requirements box (or upload it as a .txt file) and click **Generate Application**:

```
QuickDelivery is a Restaurants&Delivery software application that focuses on providing fast and efficient delivery services for users. It allows users to easily browse through a curated selection of popular dishes from local restaurants and place orders for delivery. Users can track the progress of their orders in real-time and benefit from seamless payment options.
```

A run usually takes under a minute. The page shows each step, the test results, the MCP calls, and the model usage. If a run fails with a Gemini error such as HTTP 503 (high demand), click **Generate Application** again.

## 4. Run the generated project

Click **Download Project ZIP** and **Download Usage JSON**. Unzip the project and run these commands from the `project` folder.

macOS / Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python run_tests.py
.venv/bin/python -m uvicorn app:app --port 8090
```

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_tests.py
.\.venv\Scripts\python.exe -m uvicorn app:app --port 8090
```

`run_tests.py` runs the generated tests. Then open <http://localhost:8090/> to use the generated app.

The generated project's `requirements.txt` pins recent package versions, so use Python 3.14 (the version we tested with).

## 5. Stop the system

```sh
docker compose down
```


# README

See [Features & Team Responsibilities](docs/README.md) for scope and the four-person work split.

### Start the three-service demo with Docker

Start Docker Desktop (or an equivalent Docker engine with Compose) and run from the repository root:

```sh
docker compose up --build --wait
```

Open <http://127.0.0.1:8080/docs>. Submit `{"description":"Build a one-page addition demo"}` to `POST /tasks` and poll `GET /tasks/{task_id}`. The default mode uses the two reference agents over MCP and runs ten tests after one repair. The reference agents return a fixed addition demo. Run `docker compose down` to stop the services. Task artifacts persist in the `artifacts` volume.

- Set `DEMO_PORT` in `.env` if 8080 is in use. The two MCP services use internal Compose addresses.
- To deploy a new agent, add its module under `src/` and lock any dependencies with uv. Set `GENERATION_ASGI_FACTORY` or `TESTING_ASGI_FACTORY` in `.env` to its `module:factory` entry point. The factory must serve the agreed Streamable HTTP tools at `/mcp`. Run `docker compose up --build --wait` again.
- For Gemini requirements analysis, set `COMPOSE_AI_CODER_MODE=live`, `GEMINI_API_KEY`, and `GEMINI_MODEL` in your local `.env`. Compose keeps the MCP URLs internal and injects model settings at runtime. The container build uses locked dependencies and installs the development group for the reference testing service.

### Run directly with uv

The Person 2 backend provides task APIs, Gemini requirements analysis, MCP clients, usage tracking, and project downloads. Run the real MCP smoke test with local reference services:

```powershell
uv sync --locked
uv run python scripts/smoke_mcp.py
```

Start the host in its default demo mode:

```powershell
uv sync --locked
uv run uvicorn ai_coder.backend.api:app --app-dir src --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080/docs` to submit a task and inspect its results. Run one backend worker.

```powershell
uv run pytest -q
```

For live development, copy `.env.example` to a personal `.env`, set `GEMINI_API_KEY`, `GEMINI_MODEL`, and `AI_CODER_MODE=live`, and configure both MCP service URLs. Exported environment variables take precedence over `.env`. Each model-calling service uses its own credentials.

The generated target is a minimal browser demo using FastAPI, one HTML page, and in-memory seeded data. Requirements analysis selects one core workflow and records simulation assumptions. Delivery requires at least 10 meaningful pytest cases and an actual pass rate of at least 80%.

For manual MCP integration, start the reference services in separate terminals, then run the host with `AI_CODER_MODE=mcp`:

```powershell
uv run uvicorn ai_coder.dev.reference_services:create_generation_app --factory --app-dir src --port 8001
uv run uvicorn ai_coder.dev.reference_services:create_testing_app --factory --app-dir src --port 8002
```

The reference services return a fixed one-page addition web demo and run ten API and page tests. Persons 3 and 4 provide generation and isolated execution for arbitrary requirements. Shared model prompts are in `src/ai_coder/shared/prompts.py`, and every MCP request carries the same `spec`.

Submit JSON with `POST /tasks`, or a UTF-8 `.txt` / `.md` file with `POST /tasks/upload`. Use `GET /tasks/{id}` for progress and `/tasks/{id}/result` for final output. Download the project and usage through `/tasks/{id}/project` and `/tasks/{id}/usage`.

### Check QuickDelivery and collect the delivery

With Compose already running, set `COMPOSE_AI_CODER_MODE=live` and point `GENERATION_ASGI_FACTORY` and `TESTING_ASGI_FACTORY` at the real services for a live acceptance run. Run the script from the repository root:

```sh
uv run python scripts/smoke_quickdelivery.py
```

It submits the QuickDelivery description to the host at `http://127.0.0.1:8080`. Use `--base-url` if the host port differs. Results go to `artifacts/quickdelivery/<task_id>/` as `task.json`, `summary.json`, and any available `project.zip` and `usage.json`. Exit code `0` means live acceptance passed, `1` means the terminal task did not meet acceptance, and `2` means the client could not finish the check. The current testing service returns a placeholder error at `run_tests`, so a partial ZIP may be available before final acceptance is possible.

See [MCP Tool Contract](docs/person-2-mcp-contract.md) for service interfaces and [Development Environment](docs/development-setup.md) for uv setup.
