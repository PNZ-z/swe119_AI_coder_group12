# Jerrick Aguilar, Student ID: 66335000 (testing service tests)
# Peining Zhang, 20236558
"""Tests for the testing service: pytest classification, suite cleaning, and the MCP/worker boundary."""

import asyncio
import os
import sys
from json import dumps
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr

from ai_coder.dev.reference_services import TEST_CODE, application_bundle
from ai_coder.shared.config import Settings
from ai_coder.shared.mcp_contracts import GenerateTestsRequest, RunTestsRequest, RunTestsResponse
from ai_coder.shared.model_client import GeminiClient
from ai_coder.shared.schemas import FileBundle
from ai_coder.shared.usage import UsageLedger
from ai_coder.testing.runner import run_in_container
from ai_coder.testing import worker
from ai_coder.testing.service import TestingAgent, clean_tests, create_app
from ai_coder.testing.worker import execute_pytest

FIXED_TESTS = {
    "files": [{"path": "tests/test_app.py", "content": TEST_CODE}],
    "mappings": [{"requirement_id": "REQ-001", "paths": ["tests/test_app.py"]}],
}
REQUIREMENTS = {
    "title": "Addition demo",
    "summary": "Add two integers in a browser.",
    "requirements": [{
        "id": "REQ-001", "description": "Add two integers",
        "acceptance_criteria": ["GET /api/add?a=1&b=2 returns result 3"],
    }],
}


def request_for(repaired=True, *, application=None, test_code=TEST_CODE):
    """Build a RunTestsRequest from the reference bundle, letting a test override the app or tests."""
    return RunTestsRequest(
        task_id=uuid4(),
        operation_id=uuid4(),
        application=application if application is not None else application_bundle(repaired=repaired),
        tests={"files": [{"path": "tests/test_app.py", "content": test_code}]},
    )


async def local_fixture_runner(request):
    """Run the server-owned pytest worker against only test-authored fixtures."""
    return await asyncio.to_thread(execute_pytest, request)


async def test_run_tests_keeps_case_ids_across_repair():
    """A broken app fails some cases, its repair passes all, and case IDs stay stable across both."""
    agent = TestingAgent(model_client=None, ledger=UsageLedger(), runner=local_fixture_runner)
    broken = await agent.run_tests(request_for(repaired=False))
    repaired = await agent.run_tests(request_for())

    assert broken.result.status == "ok", broken.result
    assert repaired.result.status == "ok", repaired.result
    assert broken.result.data.classification == "application_failure"
    assert repaired.result.data.classification == "passed"
    before = broken.result.data.report
    after = repaired.result.data.report
    assert (before.passed, before.failed) == (6, 4)
    assert before.failure_details
    assert after.passed == 10
    assert before.case_ids == after.case_ids and len(after.case_ids) == 10
    assert repaired.usage.complete and repaired.usage.calls == []


@pytest.mark.parametrize(("source", "exit_code", "skipped"), [
    ("# no cases\n", 5, 0),
    ("import pytest\ndef test_skip():\n    pytest.skip('fixture')\n", 0, 1),
])
def test_insufficient_results_are_inconclusive(source, exit_code, skipped):
    """No collected cases or an all-skipped run yields an inconclusive classification, not a failure."""
    result = execute_pytest(request_for(test_code=source))
    assert result.status == "ok", result
    assert result.data.classification == "inconclusive"
    assert result.data.report.exit_code == exit_code
    assert result.data.report.skipped == skipped


def test_generated_app_syntax_failure_is_repairable():
    """A syntax error in the generated app is an application_failure, so it routes to repair."""
    result = execute_pytest(request_for(
        application={"files": [{"path": "app.py", "content": "def create_app(:\n"}]},
    ))
    assert result.status == "ok", result
    assert result.data.classification == "application_failure"
    assert result.data.report.exit_code == 2


def test_test_suite_syntax_failure_is_a_runner_error():
    """A syntax error in the test suite itself is the runner's fault, not the application's."""
    result = execute_pytest(request_for(test_code="def test_syntax(:\n"))
    assert result.status == "error"
    assert result.error.code == "runner_error"
    assert result.error.report.exit_code == 2


def test_worker_uses_the_target_python(monkeypatch):
    """AI_CODER_TARGET_PYTHON selects the clean interpreter that runs pytest."""
    monkeypatch.setenv("AI_CODER_TARGET_PYTHON", str(Path(sys.executable).with_name("no-such-python")))
    result = execute_pytest(request_for())
    assert result.status == "error"
    assert result.error.code == "runner_error"
    assert "launch pytest" in result.error.message


def test_worker_exposes_only_its_plugins(monkeypatch):
    """pytest sees the two plugins, not the ai_coder package or pytest-asyncio."""
    monkeypatch.setenv("AI_CODER_TARGET_PYTHON", sys.executable)
    seen = {}
    real_run = worker.subprocess.run

    def spy(command, **kwargs):
        """Record the pytest command and env, then delegate to the real subprocess.run."""
        seen["command"], seen["env"] = command, kwargs["env"]
        return real_run(command, **kwargs)

    monkeypatch.setattr(worker.subprocess, "run", spy)
    result = execute_pytest(request_for(test_code=(
        "import importlib.util\n"
        "from app import create_app\n\n"
        "def test_isolated():\n"
        "    assert importlib.util.find_spec('ai_coder') is None\n"
    )))
    assert result.status == "ok", result
    assert result.data.classification == "passed"
    assert seen["command"][0] == sys.executable
    assert "pytest_asyncio.plugin" not in seen["command"]
    assert Path(seen["env"]["PYTHONPATH"]).name == "plugins"


def test_application_import_error_is_repairable():
    """A missing dependency imported by app.py goes to repair instead of failing the task."""
    application = application_bundle(repaired=True)
    application["files"][0]["content"] = "import not_installed_dependency\n" + application["files"][0]["content"]
    result = execute_pytest(request_for(application=application))
    assert result.status == "ok", result
    assert result.data.classification == "application_failure"
    assert result.data.report.exit_code == 2


def test_test_suite_import_error_is_a_runner_error():
    """A missing package imported only by the tests is not the application's fault."""
    result = execute_pytest(request_for(test_code="import not_installed_pkg\n\ndef test_x():\n    pass\n"))
    assert result.status == "error"
    assert result.error.code == "runner_error"


def test_timeout_returns_partial_report():
    """A test that overruns the deadline returns a timeout error with a report lacking an exit code."""
    result = execute_pytest(request_for(test_code=(
        "from time import sleep\ndef test_slow():\n    sleep(5)\n"
    )), timeout=0.1)
    assert result.status == "error"
    assert result.error.code == "timeout"
    assert result.error.report.exit_code is None


async def test_generate_tests_retries_invalid_suite_and_keeps_mappings():
    """An invalid generated suite triggers a retry whose prompt cites the syntax error and line."""
    invalid = {"files": [{
        "path": "tests/test_app.py",
        "content": "import pytest\n\n@pytest.fixture\npy_client():\n    pass\n",
    }]}
    calls = AsyncMock(side_effect=[
        SimpleNamespace(text=dumps(bundle), usage_metadata=SimpleNamespace(total_token_count=100))
        for bundle in [invalid, FIXED_TESTS]
    ])
    sdk = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=calls)))
    settings = Settings(gemini_api_key=SecretStr("test-key"), gemini_model="test-model")
    model = GeminiClient(settings, UsageLedger(), client=sdk)
    agent = TestingAgent(model, model.ledger, runner=local_fixture_runner)
    request = GenerateTestsRequest(
        task_id=uuid4(), operation_id=uuid4(), requirements=REQUIREMENTS,
        application=application_bundle(repaired=True),
    )

    response = await agent.generate_tests(request)

    assert response.result.status == "ok", response.result
    assert response.result.data.model_dump() == FIXED_TESTS
    assert calls.await_count == 2
    retry_prompt = calls.await_args.kwargs["contents"]
    assert "tests/test_app.py has a syntax error on line 4" in retry_prompt
    assert "The rejected Python line was 'py_client():'" in retry_prompt
    assert len(response.usage.calls) == 2


async def test_testing_response_over_mcp():
    """The service exposes generate_tests and run_tests over MCP and returns a valid run response."""
    app = create_app(
        model_client=SimpleNamespace(ledger=UsageLedger()), runner=local_fixture_runner,
    )
    request = request_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testing") as http:
            async with streamable_http_client("http://testing/mcp", http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    reply = await session.call_tool("run_tests", request.model_dump(mode="json"))

    assert {tool.name for tool in tools.tools} == {"generate_tests", "run_tests"}
    assert reply.isError is False
    response = RunTestsResponse.model_validate(reply.structuredContent)
    assert response.operation_id == request.operation_id
    assert response.result.data.report.passed == 10


async def test_worker_request_and_reply_cross_the_process_boundary(monkeypatch):
    """run_in_container serializes a request to a worker process and parses its reply back."""
    start_process = asyncio.create_subprocess_exec

    async def fake_docker(*command, **kwargs):
        """Stand in for `docker run`, asserting the hardening flags and launching the worker locally."""
        assert command[:2] == ("docker", "run")
        assert "--network=none" in command
        assert "--read-only" in command
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        return await start_process(
            sys.executable, "-B", "-m", "ai_coder.testing.worker", env=env, **kwargs,
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_docker)

    result = await run_in_container(request_for())

    assert result.status == "ok", result
    assert result.data.report.passed == 10


def generated_suite(extra="", *, asynchronous=False):
    """Ten synchronous (or async) cases that import the app, plus optional extra lines."""
    keyword = "async def" if asynchronous else "def"
    cases = "".join(f"\n{keyword} test_case_{i}():\n    assert create_app\n" for i in range(10))
    return {"files": [{"path": "tests/test_app.py", "content": extra + "from app import create_app\n" + cases}]}


def test_clean_tests_rejects_async_tests():
    """The clean stack has no pytest-asyncio, so async tests would never run."""
    with pytest.raises(ValueError, match="async tests"):
        clean_tests(FileBundle.model_validate(generated_suite(asynchronous=True)), 10)


@pytest.mark.parametrize(("extra", "message"), [
    ("import requests\n", "imports requests"),
    ("import pytest_asyncio\n", "imports pytest_asyncio"),
    ("from fastapi import UploadFile\n", "python-multipart"),
])
def test_clean_tests_rejects_packages_outside_the_stack(extra, message):
    """Test files may only import the pinned stack, the stdlib, and the application."""
    with pytest.raises(ValueError, match=message):
        clean_tests(FileBundle.model_validate(generated_suite(extra)), 10)


def test_clean_tests_allows_application_modules():
    """Helper modules of the application are local imports, not foreign packages."""
    application = FileBundle.model_validate({"files": [
        {"path": "app.py", "content": "def create_app():\n    pass\n"},
        {"path": "store.py", "content": "SEED = []\n"},
    ]})
    bundle = FileBundle.model_validate(generated_suite("import httpx\nfrom store import SEED\n"))
    assert clean_tests(bundle, 10, application).files[0].path == "tests/test_app.py"


def test_application_error_at_import_is_repairable():
    """An app that raises while being imported (e.g. a wrong FastAPI argument) goes to repair."""
    application = application_bundle(repaired=True)
    application["files"][0]["content"] += "\nraise TypeError(\"FastAPI.get() got an unexpected keyword argument\")\n"
    result = execute_pytest(request_for(application=application))
    assert result.status == "ok", result
    assert result.data.classification == "application_failure"
    assert result.data.report.exit_code == 2
