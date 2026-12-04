# Nicole Ying, Student ID: 48093978
# Peining Zhang, 20236558
"""Unit tests for the generation agent; Gemini is replaced by a fake SDK.

The real GeminiClient wraps the fake SDK, so usage tracking goes through the
same code path as production without making paid API calls.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr

from ai_coder.generation.service import GenerationAgent, clean_bundle, create_app
from ai_coder.shared.config import Settings
from ai_coder.shared.mcp_contracts import GenerateCodeRequest, RepairCodeRequest
from ai_coder.shared.model_client import GeminiClient
from ai_coder.shared.schemas import FileBundle, Requirements
from ai_coder.shared.schemas import TestRunReport as RunReport  # alias so pytest does not try to collect it
from ai_coder.shared.target_stack import requirements_txt
from ai_coder.shared.usage import UsageLedger

APP_PY = (
    "from fastapi import FastAPI\n\n"
    "def create_app():\n    return FastAPI()\n\napp = create_app()\n"
)

REQUIREMENTS = Requirements(
    title="Food Delivery Demo", summary="Order dishes and view order status.",
    requirements=[{
        "id": "REQ-001", "description": "Place an order.",
        "acceptance_criteria": ["POST /api/orders returns the new order"],
    }],
)


def bundle_json(files, mappings=None):
    """Serialize a FileBundle-shaped payload the way Gemini would return it."""
    return json.dumps({
        "files": [{"path": p, "content": c} for p, c in files.items()],
        "mappings": mappings or [],
    })


def fake_client(responses, tokens=100):
    """Build a real GeminiClient on top of a fake SDK returning `responses` in order.

    Each item is either JSON text (a successful reply) or an Exception to raise.
    """
    replies = [
        r if isinstance(r, Exception)
        else SimpleNamespace(text=r, usage_metadata=SimpleNamespace(total_token_count=tokens))
        for r in responses
    ]
    method = AsyncMock(side_effect=replies)
    sdk = SimpleNamespace(aio=SimpleNamespace(
        models=SimpleNamespace(generate_content=method), aclose=AsyncMock(),
    ))
    settings = Settings(gemini_api_key=SecretStr("test-key"), gemini_model="test-model")
    return GeminiClient(settings, UsageLedger(), client=sdk), method


def make_agent(responses, tokens=100):
    """Create a GenerationAgent that shares the fake client's usage ledger."""
    client, method = fake_client(responses, tokens)
    return GenerationAgent(client, client.ledger), method


def generate_request():
    """Build a valid generate_code request with fresh IDs."""
    return GenerateCodeRequest(task_id=uuid4(), operation_id=uuid4(), requirements=REQUIREMENTS)


def repair_request(application):
    """Build a valid repair_code request carrying a failing test report."""
    return RepairCodeRequest(
        task_id=uuid4(), operation_id=uuid4(), requirements=REQUIREMENTS,
        application=application,
        tests=FileBundle(files=[{"path": "tests/test_app.py", "content": "def test_x():\n    assert False\n"}]),
        outcome=RunReport(failed=1, exit_code=1, failure_details=["test_x failed"]),
    )


# ---------- clean_bundle ----------

def test_clean_bundle_fills_missing_boilerplate():
    """Missing requirements.txt, run_tests.py and README.md get safe defaults."""
    bundle = FileBundle(files=[{"path": "app.py", "content": APP_PY},
                               {"path": "index.html", "content": "<h1>Hi</h1>"}])
    paths = {f.path for f in clean_bundle(bundle, "Demo").files}
    assert {"requirements.txt", "run_tests.py", "README.md"} <= paths


def test_clean_bundle_uses_python_314_dependencies_for_generation_and_repair():
    """Both fresh generation and repair pin the Python 3.14 stack, overriding model-chosen versions."""
    bundle = FileBundle(files=[
        {"path": "app.py", "content": APP_PY},
        {"path": "index.html", "content": "<h1>Hi</h1>"},
        {"path": "requirements.txt", "content": "pydantic==2.6.4\n"},
    ])
    generated = clean_bundle(bundle, "Demo")
    repaired = clean_bundle(bundle, "Demo", previous=generated)
    for result in (generated, repaired):
        requirements = next(file.content for file in result.files if file.path == "requirements.txt")
        assert requirements == requirements_txt()
        assert "pydantic==2.14.4" in requirements.splitlines()
        assert "pydantic==2.6.4" not in requirements
        assert "#" not in requirements  # no repository attribution in delivered files


def test_clean_bundle_drops_files_under_tests():
    """The testing agent owns tests/, so generated test files are removed."""
    bundle = FileBundle(files=[{"path": "app.py", "content": APP_PY},
                               {"path": "index.html", "content": "<h1>Hi</h1>"},
                               {"path": "tests/test_sneaky.py", "content": "def test_a(): pass\n"}])
    assert all(not f.path.startswith("tests/") for f in clean_bundle(bundle, "Demo").files)


def test_clean_bundle_rejects_missing_index_html():
    """A project without its HTML page cannot satisfy the demo scope."""
    bundle = FileBundle(files=[{"path": "app.py", "content": APP_PY}])
    with pytest.raises(ValueError, match="index.html"):
        clean_bundle(bundle, "Demo")


def test_clean_bundle_rejects_app_without_factory():
    """Tests import create_app(), so it must exist in app.py."""
    bundle = FileBundle(files=[{"path": "app.py", "content": "app = None\n"},
                               {"path": "index.html", "content": "<h1>Hi</h1>"}])
    with pytest.raises(ValueError, match="create_app"):
        clean_bundle(bundle, "Demo")


def test_clean_bundle_drops_mappings_to_unknown_files():
    """Mappings may only reference files that exist in the bundle."""
    bundle = FileBundle(
        files=[{"path": "app.py", "content": APP_PY}, {"path": "index.html", "content": "<h1>Hi</h1>"}],
        mappings=[{"requirement_id": "REQ-001", "paths": ["app.py", "ghost.py"]},
                  {"requirement_id": "REQ-002", "paths": ["ghost.py"]}],
    )
    mappings = clean_bundle(bundle, "Demo").mappings
    assert [(m.requirement_id, m.paths) for m in mappings] == [("REQ-001", ["app.py"])]


# ---------- tool handlers ----------

async def test_generate_code_returns_files_and_real_usage():
    """A successful call returns the bundle plus exactly one recorded model call."""
    reply = bundle_json({"app.py": APP_PY, "index.html": "<h1>Orders</h1>"},
                        [{"requirement_id": "REQ-001", "paths": ["app.py"]}])
    agent, method = make_agent([reply], tokens=321)
    response = await agent.generate_code(generate_request())

    assert response.result.status == "ok"
    assert "app.py" in {f.path for f in response.result.data.files}
    assert response.usage.complete is True
    assert [(c.agent, c.model, c.total_tokens) for c in response.usage.calls] == [
        ("generation", "test-model", 321)]
    assert method.await_count == 1


async def test_generate_code_prompt_contains_requirements():
    """The prompt sent to Gemini carries the analyzed requirements."""
    agent, method = make_agent([bundle_json({"app.py": APP_PY, "index.html": "<p>x</p>"})])
    await agent.generate_code(generate_request())
    prompt = method.await_args.kwargs["contents"]
    assert "REQ-001" in prompt and "Place an order." in prompt


async def test_generate_code_reports_invalid_project_as_model_error():
    """Two parsable replies without index.html become a structured model_error."""
    agent, method = make_agent([bundle_json({"app.py": APP_PY})] * 2)
    response = await agent.generate_code(generate_request())
    assert response.result.status == "error"
    assert response.result.error.code == "model_error"
    assert "index.html" in response.result.error.message
    assert method.await_count == 2
    assert len(response.usage.calls) == 2  # both rejected attempts are still counted


async def test_generate_code_reports_schema_mismatch_with_usage():
    """Non-JSON model output is a model_error and its tokens are still reported."""
    agent, _ = make_agent(["not json"], tokens=50)
    response = await agent.generate_code(generate_request())
    assert response.result.error.code == "model_error"
    assert response.usage.calls[0].total_tokens == 50


async def test_generate_code_reports_api_failure():
    """A network/SDK failure becomes model_error with an incomplete usage record."""
    agent, _ = make_agent([RuntimeError("connection reset")])
    response = await agent.generate_code(generate_request())
    assert response.result.error.code == "model_error"
    assert response.usage.complete is False
    assert response.usage.calls[0].status == "failed"


async def test_repair_keeps_files_the_model_omitted():
    """During repair, files missing from the reply are restored from the old version."""
    old = FileBundle(files=[{"path": "app.py", "content": APP_PY},
                            {"path": "index.html", "content": "<h1>Old page</h1>"}])
    fixed_app = APP_PY.replace("FastAPI()", "FastAPI(title='fixed')")
    agent, _ = make_agent([bundle_json({"app.py": fixed_app})])
    response = await agent.repair_code(repair_request(old))

    files = {f.path: f.content for f in response.result.data.files}
    assert files["app.py"] == fixed_app
    assert files["index.html"] == "<h1>Old page</h1>"


async def test_usage_is_released_after_each_operation():
    """The service ledger does not grow across requests."""
    agent, _ = make_agent([bundle_json({"app.py": APP_PY, "index.html": "<p>x</p>"})] * 2)
    await agent.generate_code(generate_request())
    await agent.generate_code(generate_request())
    assert agent.ledger.entries == {}


# ---------- MCP transport ----------

async def test_mcp_server_lists_and_calls_generation_tools():
    """The real MCP SDK can discover both tools and call generate_code end to end."""
    client, _ = fake_client([bundle_json({"app.py": APP_PY, "index.html": "<p>x</p>"})])
    app = create_app(model_client=client)
    request = generate_request()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gen") as http:
            async with streamable_http_client("http://gen/mcp", http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    result = await session.call_tool("generate_code", request.model_dump(mode="json"))

    assert tools == {"generate_code", "repair_code"}
    assert result.isError is False
    assert result.structuredContent["operation_id"] == str(request.operation_id)

def test_clean_bundle_drops_root_test_files_and_fixes_runner():
    """Test files outside tests/ are removed and run_tests.py always targets tests/."""
    bundle = FileBundle(files=[{"path": "app.py", "content": APP_PY},
                               {"path": "index.html", "content": "<h1>Hi</h1>"},
                               {"path": "test_app.py", "content": "def test_a(): pass\n"},
                               {"path": "conftest.py", "content": "\n"},
                               {"path": "run_tests.py", "content": "print('custom runner')\n"}])
    files = {f.path: f.content for f in clean_bundle(bundle, "Demo").files}
    assert "test_app.py" not in files and "conftest.py" not in files
    assert "'tests'" in files["run_tests.py"] and "custom runner" not in files["run_tests.py"]


# ---------- pinned target stack ----------

def test_clean_bundle_rejects_unknown_package():
    """An import outside the pinned stack is named together with its file."""
    bundle = FileBundle(files=[
        {"path": "app.py", "content": "import requests\n" + APP_PY},
        {"path": "index.html", "content": "<h1>Hi</h1>"},
    ])
    with pytest.raises(ValueError, match="app.py imports requests"):
        clean_bundle(bundle, "Demo")


@pytest.mark.parametrize("source", [
    "from fastapi import FastAPI, Form\n",
    "from fastapi import UploadFile\n",
    "import fastapi\nx = fastapi.File\n",
])
def test_clean_bundle_rejects_multipart_helpers(source):
    """Form/File/UploadFile need python-multipart, which the delivered stack lacks."""
    bundle = FileBundle(files=[
        {"path": "app.py", "content": source + APP_PY},
        {"path": "index.html", "content": "<h1>Hi</h1>"},
    ])
    with pytest.raises(ValueError, match="python-multipart"):
        clean_bundle(bundle, "Demo")


def test_clean_bundle_allows_stdlib_and_local_modules():
    """Standard-library imports and the project's own modules are not foreign."""
    bundle = FileBundle(files=[
        {"path": "app.py", "content": "import json\nfrom store import seed\nfrom pathlib import Path\n" + APP_PY},
        {"path": "store.py", "content": "from pydantic import BaseModel\nseed = []\n"},
        {"path": "index.html", "content": "<h1>Hi</h1>"},
    ])
    files = {f.path: f.content for f in clean_bundle(bundle, "Demo").files}
    assert "store.py" in files
    assert "Python 3.14" in files["README.md"]


async def test_generate_code_retries_with_feedback_after_rejection():
    """The first reply uses an unknown package; the second, fixed reply is accepted."""
    bad = bundle_json({"app.py": "import sqlalchemy\n" + APP_PY, "index.html": "<p>x</p>"})
    good = bundle_json({"app.py": APP_PY, "index.html": "<p>x</p>"})
    agent, method = make_agent([bad, good], tokens=40)
    response = await agent.generate_code(generate_request())

    assert response.result.status == "ok"
    assert method.await_count == 2
    retry_prompt = method.await_args.kwargs["contents"]
    assert "rejected: app.py imports sqlalchemy" in retry_prompt
    assert [c.total_tokens for c in response.usage.calls] == [40, 40]


async def test_generate_code_fails_after_two_rejections():
    """Both replies use Form, so the tool returns model_error naming the cause."""
    bad = bundle_json({"app.py": "from fastapi import Form\n" + APP_PY, "index.html": "<p>x</p>"})
    agent, method = make_agent([bad, bad])
    response = await agent.generate_code(generate_request())

    assert response.result.status == "error"
    assert response.result.error.code == "model_error"
    assert "Form" in response.result.error.message
    assert method.await_count == 2
    assert len(response.usage.calls) == 2


async def test_generate_code_prompt_lists_pinned_packages():
    """The prompt is built from the same pinned list that tests run with."""
    agent, method = make_agent([bundle_json({"app.py": APP_PY, "index.html": "<p>x</p>"})])
    await agent.generate_code(generate_request())
    prompt = method.await_args.kwargs["contents"]
    assert "fastapi 0.165.0" in prompt and "UploadFile" in prompt
    assert "Do not write requirements.txt or run_tests.py" in prompt
