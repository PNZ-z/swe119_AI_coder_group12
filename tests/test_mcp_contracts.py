# Peining Zhang, peiniz1@uci.edu
"""Check the published examples and reject ambiguous MCP results."""

import json
import re
from pathlib import Path

import pytest
from mcp.types import CallToolResult, TextContent, Tool
from pydantic import ValidationError

from ai_coder.shared.mcp_contracts import (
    TOOL_CONTRACTS,
    DemoSpec,
    FileResponse,
    GenerateCodeRequest,
    OperationUsage,
    RunTestsData,
)
from ai_coder.shared.target_stack import DEPENDENCIES


_DOC = Path(__file__).resolve().parents[1] / "docs" / "person-2-mcp-contract.md"
_EXAMPLES = [
    json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", _DOC.read_text("utf-8"), re.S)
]


def test_every_tool_has_a_request_and_response_example():
    """Cover every advertised tool with a complete published wire example."""
    assert {example["tool"] for example in _EXAMPLES if "arguments" in example} == set(TOOL_CONTRACTS)


@pytest.mark.parametrize("example", _EXAMPLES, ids=lambda example: example["tool"])
def test_examples_round_trip_through_mcp_models(example):
    """Advertise object schemas and preserve both reply branches after serialization."""
    name = example["tool"]
    request, response = TOOL_CONTRACTS[name]
    tool = Tool(name=name, inputSchema=request.model_json_schema(), outputSchema=response.model_json_schema())
    assert tool.inputSchema["type"] == tool.outputSchema["type"] == "object"
    structured = example["structuredContent"]
    mcp_result = CallToolResult(
        content=[TextContent(type="text", text=json.dumps(structured))],
        structuredContent=structured,
        isError=example["isError"],
    )
    result = response.model_validate(mcp_result.structuredContent)
    assert mcp_result.isError == (result.result.status == "error")
    assert response.model_validate_json(result.model_dump_json()) == result
    if "arguments" in example:
        arguments = request.model_validate(example["arguments"])
        assert (result.task_id, result.operation_id) == (arguments.task_id, arguments.operation_id)
        assert arguments.spec == DemoSpec()
        assert arguments.model_dump(mode="json")["spec"]["entrypoint"] == "app:app"


def test_required_operation_id_cannot_be_generated_during_request_validation():
    """Detect missing IDs on the wire rather than creating a new identity."""
    example = next(example for example in _EXAMPLES if example["tool"] == "generate_code")
    arguments = dict(example["arguments"])
    del arguments["operation_id"]
    with pytest.raises(ValidationError, match="operation_id"):
        GenerateCodeRequest.model_validate(arguments)


def test_tool_failure_cannot_also_contain_success_data():
    """A failed operation has a single unambiguous error branch."""
    example = next(example for example in _EXAMPLES if example["tool"] == "generate_code")
    response = dict(example["structuredContent"])
    response["result"] = {
        **response["result"],
        "status": "error",
        "error": {"code": "model_error", "message": "No response"},
    }
    with pytest.raises(ValidationError, match="data"):
        FileResponse.model_validate(response)


def test_unknown_tokens_cannot_be_declared_complete():
    """A failed provider attempt stays countable when its token total is missing."""
    example = next(example for example in _EXAMPLES if example["tool"] == "generate_code")
    call = {**example["structuredContent"]["usage"]["calls"][0], "status": "failed", "total_tokens": None}
    partial = OperationUsage.model_validate({"complete": False, "calls": [call]})
    assert partial.calls[0].total_tokens is None
    with pytest.raises(ValidationError, match="Unknown token counts"):
        OperationUsage.model_validate({"complete": True, "calls": [call]})


@pytest.mark.parametrize(("classification", "report"), [
    ("passed", {"exit_code": 0, "skipped": 1}),
    ("application_failure", {"exit_code": 3, "failure_details": ["pytest internal error"]}),
    ("application_failure", {"exit_code": 2}),
    ("inconclusive", {"exit_code": 3}),
])
def test_invalid_runner_classifications_are_rejected(classification, report):
    """Avoid false passing or sending an infrastructure fault to code repair."""
    with pytest.raises(ValidationError):
        RunTestsData.model_validate({"classification": classification, "report": report})


@pytest.mark.parametrize("override", [
    {"framework": "django"}, {"frontend": "react"}, {"storage": "sqlite"},
    {"min_tests": 9}, {"min_pass_rate": 0.7},
])
def test_demo_scope_and_delivery_thresholds_cannot_drift(override):
    """All agents receive the agreed small stack and minimum delivery thresholds."""
    with pytest.raises(ValidationError):
        DemoSpec.model_validate(override)


def test_demo_spec_carries_the_pinned_dependencies():
    """Every request names the dependency list the worker installs and delivery ships."""
    spec = DemoSpec()
    assert spec.dependencies == DEPENDENCIES
    assert spec.dependencies["fastapi"] == "0.165.0"
    assert DemoSpec.model_validate({"dependencies": dict(DEPENDENCIES)}) == spec
    assert spec.model_dump(mode="json")["dependencies"]["pytest"] == "9.2.0"


@pytest.mark.parametrize("dependencies", [
    {**DEPENDENCIES, "python-multipart": "0.0.20"},
    {**DEPENDENCIES, "fastapi": "0.115.0"},
    {name: version for name, version in DEPENDENCIES.items() if name != "httpx"},
])
def test_demo_spec_dependencies_cannot_drift(dependencies):
    """Adding, changing, or removing a package is rejected like any other spec change."""
    with pytest.raises(ValidationError, match="dependencies"):
        DemoSpec.model_validate({"dependencies": dependencies})
