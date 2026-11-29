# Peining Zhang, peiniz1@uci.edu
"""Real local MCP smoke test using two temporary HTTP service processes."""

import asyncio
import json
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import httpx

from ai_coder.backend.api import create_app
from ai_coder.shared.config import Settings


@asynccontextmanager
async def reference_services():
    """Start two hidden Python processes and always clean them up on exit."""
    processes = []
    logs = []
    urls = []
    source = str(Path(__file__).resolve().parents[2])
    with TemporaryDirectory(prefix="ai-coder-mcp-") as directory:
        try:
            for kind in ("generation", "testing"):
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                log = open(Path(directory) / f"{kind}.log", "w", encoding="utf-8")
                logs.append(log)
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "uvicorn",
                    f"ai_coder.dev.reference_services:create_{kind}_app", "--factory",
                    "--app-dir", source, "--host", "127.0.0.1", "--port", str(port),
                    "--log-level", "warning", stdout=log, stderr=log,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                processes.append(process)
                async with asyncio.timeout(15):
                    while True:
                        if process.returncode is not None:
                            raise RuntimeError(f"Reference {kind} service exited before startup")
                        try:
                            reader, writer = await asyncio.open_connection("127.0.0.1", port)
                            writer.close()
                            await writer.wait_closed()
                            break
                        except OSError:
                            await asyncio.sleep(0.1)
                urls.append(f"http://127.0.0.1:{port}/mcp")
            yield tuple(urls)
        finally:
            for process in processes:
                if process.returncode is None:
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    process.kill()
                    await process.wait()
            for log in logs:
                log.close()


async def run_smoke():
    """Exercise submit, five real MCP calls, fixed-test repair, and downloads."""
    async with reference_services() as (generation_url, testing_url):
        with TemporaryDirectory(prefix="ai-coder-smoke-") as directory:
            settings = Settings(
                mode="mcp", artifacts_dir=Path(directory) / "artifacts",
                generation_url=generation_url, testing_url=testing_url,
            )
            app = create_app(settings=settings)
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://host",
                ) as client:
                    response = await client.post("/tasks", json={"description": "Build a one-page addition web demo"})
                    response.raise_for_status()
                    task_id = response.json()["task_id"]
                    task = (await client.get(f"/tasks/{task_id}")).json()
                    assert task["status"] == "completed", task["result"]["error"]
                    result = task["result"]
                    assert result["repair_attempts"] == 1
                    assert result["test_outcome"]["passed"] == 10
                    assert result["test_outcome"]["delivery_gate_met"] is True
                    assert len(result["test_outcome"]["case_ids"]) == 10
                    calls = [call["tool"] for call in result["mcp_calls"]]
                    assert calls == ["generate_code", "generate_tests", "run_tests", "repair_code", "run_tests"]
                    assert all(call["status"] == "ok" for call in result["mcp_calls"])
                    usage = await client.get(f"/tasks/{task_id}/usage")
                    assert usage.json() == {}
                    archive = await client.get(f"/tasks/{task_id}/project")
                    archive.raise_for_status()
                    extracted = Path(directory) / "download"
                    with ZipFile(BytesIO(archive.content)) as project:
                        project.extractall(extracted)
                    verify_app = (
                        "import asyncio, httpx\nfrom app import app\n"
                        "async def check():\n"
                        "    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://demo') as client:\n"
                        "        page = await client.get('/')\n"
                        "        assert page.status_code == 200 and '<form' in page.text\n"
                        "        response = await client.get('/api/add', params={'a': 2, 'b': 3})\n"
                        "        response.raise_for_status()\n"
                        "        print(response.json()['result'])\n"
                        "asyncio.run(check())\n"
                    )
                    process = await asyncio.create_subprocess_exec(
                        sys.executable, "-c", verify_app, cwd=extracted / "project",
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    )
                    stdout, stderr = await process.communicate()
                    assert process.returncode == 0 and stdout.strip() == b"5", stderr
                    return {
                        "status": task["status"], "transport": "Streamable HTTP",
                        "mcp_calls": calls, "repair_attempts": result["repair_attempts"],
                        "tests_passed": 10, "tests_total": 10,
                        "downloaded_app_result": stdout.decode().strip(),
                        "model_api_calls": 0,
                    }


def main():
    """Print a compact smoke summary for developers and course demonstrations."""
    print(json.dumps(asyncio.run(run_smoke()), indent=2))
