# Peining Zhang, peiniz1@uci.edu
"""Local reference MCP services with fixed code and actual pytest execution.

The runner executes only the known smoke fixture. Person 4 owns the eventual
isolated execution service for generated applications.
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ai_coder.shared.mcp_contracts import FileResponse, RunTestsResponse
from ai_coder.shared.mcp_server import create_mcp_app
from ai_coder.shared.schemas import TestRunReport

HEADER = "# Peining Zhang, peiniz1@uci.edu\n"
TEST_CODE = HEADER + (
    "import runpy\nimport pytest\n\n"
    "@pytest.mark.parametrize('a', range(10))\n"
    "def test_add(a):\n"
    "    add = runpy.run_path('main.py')['add']\n"
    "    assert add(a, 1) == a + 1\n"
)


def application_bundle(repaired=False):
    """Provide a known CLI with an intentional bug that repair can fix."""
    operator = "+" if repaired else "-"
    return {"files": [
        {"path": "main.py", "content": HEADER + (
            f"def add(a, b):\n    return a {operator} b\n\n"
            "if __name__ == '__main__':\n"
            "    import argparse\n"
            "    parser = argparse.ArgumentParser()\n"
            "    parser.add_argument('a', type=int)\n"
            "    parser.add_argument('b', type=int)\n"
            "    args = parser.parse_args()\n"
            "    print(add(args.a, args.b))\n"
        )},
        {"path": "requirements.txt", "content": "pytest>=8,<10\n"},
        {"path": "run_tests.py", "content": HEADER + (
            "import subprocess\nimport sys\n"
            "sys.exit(subprocess.call([sys.executable, '-m', 'pytest', 'tests']))\n"
        )},
        {"path": "README.md", "content": (
            "# Reference Addition CLI\n\n"
            "Install with `python -m pip install -r requirements.txt`.\n"
            "Run `python main.py 2 3` and `python run_tests.py`.\n"
        )},
    ], "mappings": [{"requirement_id": "REQ-001", "paths": ["main.py"]}]}


def reply(request, response_type, result):
    """Return an operation envelope with accurately empty model usage."""
    return response_type.model_validate({
        "task_id": request.task_id, "operation_id": request.operation_id,
        "result": result, "usage": {"complete": True, "calls": []},
    })


def create_generation_app():
    """Expose generation and repair fixtures on a standalone HTTP service."""
    async def generate(request):
        """Return the intentionally failing reference application."""
        return reply(request, FileResponse, {"status": "ok", "data": application_bundle()})

    async def repair(request):
        """Return the corrected reference application."""
        return reply(request, FileResponse, {"status": "ok", "data": application_bundle(True)})

    return create_mcp_app("Reference Generation", {"generate_code": generate, "repair_code": repair})


def create_testing_app():
    """Expose fixed test generation and a trusted-fixture pytest runner."""
    async def generate(request):
        """Return ten parametrized cases under the exclusively owned test directory."""
        return reply(request, FileResponse, {"status": "ok", "data": {
            "files": [{"path": "tests/test_add.py", "content": TEST_CODE}],
            "mappings": [{"requirement_id": "REQ-001", "paths": ["tests/test_add.py"]}],
        }})

    async def run(request):
        """Run only the known fixtures with server-owned pytest configuration."""
        expected = application_bundle(True)["files"]
        allowed = [application_bundle()["files"], expected]
        if [file.model_dump() for file in request.application.files] not in allowed or (
            [(file.path, file.content) for file in request.tests.files] != [("tests/test_add.py", TEST_CODE)]
        ):
            return reply(request, RunTestsResponse, {"status": "error", "error": {
                "code": "invalid_input", "message": "Reference runner accepts the known smoke fixture only.",
            }})
        with TemporaryDirectory(prefix="ai-coder-reference-") as directory:
            root = Path(directory)
            workspace = root / "project"
            workspace.mkdir()
            for file in request.application.files + request.tests.files:
                destination = workspace / file.path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(file.content, encoding="utf-8")
            config = root / "pytest.ini"
            config.write_text("[pytest]\n", encoding="utf-8")
            report_path = root / "report.json"
            # Keep API keys and pytest options out of the test process environment.
            env = {key: value for key, value in os.environ.items()
                   if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
            env.update(
                PYTHONPATH=str(Path(__file__).resolve().parents[2]),
                PYTHONIOENCODING="utf-8", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                AI_CODER_PYTEST_REPORT=str(report_path),
            )
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pytest", "-q", "-c", str(config),
                "--rootdir", str(workspace), "--confcutdir", str(workspace / "tests"),
                "--import-mode=importlib", "-p", "no:cacheprovider",
                "-p", "ai_coder.dev.pytest_report", "tests/test_add.py",
                cwd=workspace, env=env, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=20)
            except TimeoutError:
                process.kill()
                stdout, stderr = await process.communicate()
                return reply(request, RunTestsResponse, {"status": "error", "error": {
                    "code": "timeout", "message": "Reference pytest run timed out.",
                    "report": {"stdout": stdout.decode("utf-8", "replace"),
                               "stderr": stderr.decode("utf-8", "replace")},
                }})
            except asyncio.CancelledError:
                process.kill()
                await process.communicate()
                raise
            report = TestRunReport(
                **json.loads(report_path.read_text("utf-8")), exit_code=process.returncode,
                stdout=stdout.decode("utf-8", "replace"), stderr=stderr.decode("utf-8", "replace"),
            )
            if report.exit_code not in {0, 1}:
                return reply(request, RunTestsResponse, {"status": "error", "error": {
                    "code": "runner_error", "message": "Reference pytest run failed.", "report": report,
                }})
            return reply(request, RunTestsResponse, {"status": "ok", "data": {
                "classification": "passed" if report.exit_code == 0 else "application_failure",
                "report": report,
            }})

    return create_mcp_app("Reference Testing", {"generate_tests": generate, "run_tests": run})
