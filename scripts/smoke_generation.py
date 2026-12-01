# Nicole Ying, Student ID: 48093978
"""Smoke check for the generation agent: one real Gemini call over real MCP.

Steps:
1. Start the generation MCP service in its own process on a free local port.
2. Call generate_code through MCPGeneration, the same client the backend host uses.
3. Save the generated project under artifacts/smoke-generation/<timestamp>/.
4. Import the generated app and request its page to confirm it actually runs.
5. Print a JSON summary, including the per-model usage report.

Run from the repository root after putting GEMINI_API_KEY and GEMINI_MODEL in .env:
    uv run python scripts/smoke_generation.py
    uv run python scripts/smoke_generation.py --requirements my_requirements.json
"""

import argparse
import asyncio
import json
import os
import socket
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from time import monotonic
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_coder.backend.mcp_client import MCPGeneration  # noqa: E402
from ai_coder.shared.config import Settings  # noqa: E402
from ai_coder.shared.schemas import OperationContext, Requirements  # noqa: E402
from ai_coder.shared.service_errors import ServiceError  # noqa: E402
from ai_coder.shared.usage import UsageLedger, aggregate_usage  # noqa: E402

DEFAULT_FACTORY = "ai_coder.generation.service:create_app"

# Sample requirements for the group's food delivery app. Use --requirements to
# pass a different Requirements JSON file (same shape as this object).
SAMPLE_REQUIREMENTS = Requirements(
    title="Food Delivery Demo",
    summary="Customers browse dishes, place an order, and track its status.",
    assumptions=[
        "Payment and delivery are simulated with in-memory state.",
        "Data resets when the server restarts.",
    ],
    requirements=[
        {"id": "REQ-001", "description": "List available dishes with name and price.",
         "acceptance_criteria": ["GET /api/dishes returns the seeded dishes as JSON"]},
        {"id": "REQ-002", "description": "Place an order for one or more dishes.",
         "acceptance_criteria": [
             "POST /api/orders with valid dish IDs and quantities returns the order and its total price",
             "Unknown dish IDs or non-positive quantities are rejected with HTTP 4xx",
         ]},
        {"id": "REQ-003", "description": "View the status of an order.",
         "acceptance_criteria": [
             "GET /api/orders/{id} returns the order and its status",
             "Unknown order IDs return HTTP 404",
         ]},
        {"id": "REQ-004", "description": "Use the workflow from a browser page.",
         "acceptance_criteria": ["GET / serves an HTML page that lists dishes and can submit an order"]},
    ],
)

# Runs inside the generated project folder: build the app and request its home page.
APP_CHECK = """
import asyncio, httpx
from app import create_app

async def main():
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url='http://smoke') as client:
        page = await client.get('/')
        print(page.status_code)

asyncio.run(main())
"""


def free_port() -> int:
    """Ask the OS for an unused local TCP port."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@asynccontextmanager
async def generation_service(factory: str, timeout: float, log_path: Path):
    """Start the generation MCP service in a subprocess and always stop it afterwards.

    The service reads GEMINI_API_KEY / GEMINI_MODEL from the environment or .env.
    TOOL_TIMEOUT_SECONDS is raised so a slow Gemini reply is not cut off.
    """
    port = free_port()
    env = {**os.environ, "TOOL_TIMEOUT_SECONDS": str(timeout)}
    with open(log_path, "w", encoding="utf-8") as log:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "uvicorn", factory, "--factory",
            "--app-dir", str(ROOT / "src"), "--host", "127.0.0.1", "--port", str(port),
            "--log-level", "warning", cwd=ROOT, env=env, stdout=log, stderr=log,
        )
        try:
            # Wait until the port accepts connections, or fail if the process exits.
            async with asyncio.timeout(20):
                while True:
                    if process.returncode is not None:
                        raise RuntimeError(
                            "Generation service exited during startup:\n"
                            + log_path.read_text("utf-8")[-1500:]
                        )
                    try:
                        _, writer = await asyncio.open_connection("127.0.0.1", port)
                        writer.close()
                        await writer.wait_closed()
                        break
                    except OSError:
                        await asyncio.sleep(0.2)
            yield f"http://127.0.0.1:{port}/mcp"
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    process.kill()
                    await process.wait()


async def check_app(project_dir: Path) -> dict:
    """Import the generated app in a separate process and request GET /.

    Note: this executes model-generated code on your machine, the same way
    running the generated project would.
    """
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", APP_CHECK, cwd=project_dir,
        env={**os.environ, "PYTHONPATH": ""},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), 30)
    except TimeoutError:
        process.kill()
        await process.communicate()
        return {"ok": False, "error": "App check timed out after 30 seconds"}
    status = stdout.decode().strip()
    return {
        "ok": process.returncode == 0 and status == "200",
        "page_status": status or None,
        "stderr_tail": stderr.decode("utf-8", "replace")[-800:] or None,
    }


async def run(args) -> int:
    """Run one generate_code call, save the project, check it, and print a summary."""
    settings = Settings.from_env()
    key = settings.gemini_api_key.get_secret_value()
    if args.factory == DEFAULT_FACTORY and (not settings.gemini_model or key in {"", "your_key_here"}):
        print("Set GEMINI_API_KEY and GEMINI_MODEL in .env first (copy .env.example to .env).")
        return 2

    requirements = (
        Requirements.model_validate_json(Path(args.requirements).read_text("utf-8"))
        if args.requirements else SAMPLE_REQUIREMENTS
    )
    out_dir = ROOT / "artifacts" / "smoke-generation" / datetime.now().strftime("%Y%m%d-%H%M%S")
    project_dir = out_dir / "project"
    project_dir.mkdir(parents=True)

    ledger = UsageLedger()
    context = OperationContext(task_id=uuid4())
    started = monotonic()
    bundle, error = None, None
    async with generation_service(args.factory, args.timeout, out_dir / "service.log") as url:
        # The host-side MCP client validates the reply and records usage into the ledger.
        client = MCPGeneration(url, ledger, timeout=args.timeout + 15)
        try:
            bundle = await client.generate_code(context, requirements)
        except ServiceError as exc:
            error = str(exc)

    # Usage report in the course format: {model: {numApiCalls, totalTokens}}.
    entries = ledger.snapshot(context.task_id)
    usage = aggregate_usage(entries)
    summary = {
        "status": "ok" if bundle else "error",
        "error": error,
        "seconds": round(monotonic() - started, 1),
        "transport": "MCP Streamable HTTP",
        "usage": usage,
        "usage_complete": bool(entries) and all(entry.usage.complete for entry in entries),
        "output_dir": str(out_dir),
    }
    if bundle:
        for file in bundle.files:
            destination = project_dir / file.path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(file.content, encoding="utf-8")
        mapped = {m.requirement_id for m in bundle.mappings}
        summary.update(
            files=[f.path for f in bundle.files],
            mappings={m.requirement_id: m.paths for m in bundle.mappings},
            unmapped_requirements=[r.id for r in requirements.requirements if r.id not in mapped],
            app_check=await check_app(project_dir),
        )

    (out_dir / "usage.json").write_text(json.dumps(usage, indent=2), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if bundle and summary["app_check"]["ok"] else 1


def main() -> None:
    """Parse command-line options and exit with 0 on success, 1 on failure."""
    parser = argparse.ArgumentParser(description="Smoke check the generation MCP agent.")
    parser.add_argument("--requirements", help="Path to a Requirements JSON file (default: food delivery sample).")
    parser.add_argument("--timeout", type=float, default=180, help="Seconds allowed for the Gemini call.")
    parser.add_argument("--factory", default=DEFAULT_FACTORY, help="ASGI factory of the service to test.")
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()