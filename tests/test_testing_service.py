# Jerrick Aguilar, Student ID: 66335000 (testing service tests)
# Peining Zhang, peiniz1@uci.edu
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
from ai_coder.shared.usage import UsageLedger
from ai_coder.testing.runner import run_in_container
from ai_coder.testing.service import TestingAgent, create_app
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
    result = execute_pytest(request_for(test_code=source))
    assert result.status == "ok", result
    assert result.data.classification == "inconclusive"
    assert result.data.report.exit_code == exit_code
    assert result.data.report.skipped == skipped


def test_generated_app_syntax_failure_is_repairable():
    result = execute_pytest(request_for(
        application={"files": [{"path": "app.py", "content": "def create_app(:\n"}]},
    ))
    assert result.status == "ok", result
    assert result.data.classification == "application_failure"
    assert result.data.report.exit_code == 2


def test_test_suite_syntax_failure_is_a_runner_error():
    result = execute_pytest(request_for(test_code="def test_syntax(:\n"))
    assert result.status == "error"
    assert result.error.code == "runner_error"
    assert result.error.report.exit_code == 2


def test_worker_executes_async_fixtures_and_cases():
    test_code = (
        "import pytest\n\n"
        "@pytest.fixture\n"
        "async def value():\n"
        "    return 3\n\n"
        "async def test_with_async_fixture(value):\n"
        "    assert value == 3\n"
    )
    result = execute_pytest(request_for(test_code=test_code))
    assert result.status == "ok", result
    assert result.data.classification == "passed"
    assert result.data.report.passed == 1


def test_timeout_returns_partial_report():
    result = execute_pytest(request_for(test_code=(
        "from time import sleep\ndef test_slow():\n    sleep(5)\n"
    )), timeout=0.1)
    assert result.status == "error"
    assert result.error.code == "timeout"
    assert result.error.report.exit_code is None


async def test_generate_tests_retries_invalid_suite_and_keeps_mappings():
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
    start_process = asyncio.create_subprocess_exec

    async def fake_docker(*command, **kwargs):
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
