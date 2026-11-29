# Peining Zhang, peiniz1@uci.edu
"""Verify model usage accounting and requirements without provider credentials."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import httpx
from google import genai
from google.genai import errors, types
from pydantic import SecretStr

from ai_coder.backend.requirements import RequirementsAgent
from ai_coder.shared.config import Settings
from ai_coder.shared.model_client import GeminiClient
from ai_coder.shared.schemas import ModelCall, OperationContext, OperationUsage, Requirements
from ai_coder.shared.service_errors import ServiceError
from ai_coder.shared.usage import UsageLedger, aggregate_usage


def sdk_response(text, tokens=25):
    """Create the provider fields consumed by the shared model client."""
    return SimpleNamespace(text=text, usage_metadata=SimpleNamespace(total_token_count=tokens))


def model_client(ledger, response):
    """Inject a fake asynchronous SDK with no outbound requests."""
    method = AsyncMock()
    if isinstance(response, Exception):
        method.side_effect = response
    else:
        method.return_value = response
    sdk = SimpleNamespace(aio=SimpleNamespace(
        models=SimpleNamespace(generate_content=method), aclose=AsyncMock(),
    ))
    client = GeminiClient(
        Settings(gemini_api_key=SecretStr("test-key"), gemini_model="test-model"), ledger, client=sdk,
    )
    return client, method


async def test_model_records_multiple_calls_in_same_operation_and_deduplicates():
    """Multiple explicit attempts stay visible while repeated records count once."""
    ledger = UsageLedger()
    context = OperationContext(task_id=uuid4())
    data = '{"title":"CLI","summary":"Test","requirements":[{"id":"REQ-001","description":"Print","acceptance_criteria":["Print OK"]}]}'
    client, method = model_client(ledger, sdk_response(data))
    await client.generate(context, "requirements", "Analyze", Requirements)
    await client.generate(context, "requirements", "Analyze again", Requirements)
    entry = ledger.snapshot(context.task_id)[0]
    ledger.record(context, entry.usage)
    assert method.await_count == 2
    assert aggregate_usage(ledger.snapshot(context.task_id)) == {
        "test-model": {"numApiCalls": 2, "totalTokens": 50},
    }
    assert entry.usage.complete
    await client.close()


@pytest.mark.parametrize("response,known_tokens,status", [
    (ConnectionError("API unavailable"), None, "failed"),
    (sdk_response("invalid JSON", 12), 12, "succeeded"),
])
async def test_failed_operations_preserve_actual_provider_usage(response, known_tokens, status):
    """Count failed attempts and retain usage from invalid model output."""
    ledger = UsageLedger()
    context = OperationContext(task_id=uuid4())
    client, method = model_client(ledger, response)
    with pytest.raises(ServiceError):
        await client.generate(context, "requirements", "Analyze", Requirements)
    usage = ledger.snapshot(context.task_id)[0].usage
    assert usage.calls[0].total_tokens == known_tokens
    assert usage.calls[0].status == status
    assert usage.complete is (known_tokens is not None)
    assert method.await_count == 1


async def test_requirements_rejection_preserves_recorded_model_call():
    """Unsupported applications stop after analysis while retaining usage."""
    ledger = UsageLedger()
    context = OperationContext(task_id=uuid4())
    client, _ = model_client(ledger, sdk_response(
        '{"supported":false,"reason":"Native mobile hardware integration is outside demo scope","requirements":null}',
    ))
    with pytest.raises(ServiceError, match="outside demo scope"):
        await RequirementsAgent(client).analyze(context, "Build a native mobile app requiring hardware integration")
    assert aggregate_usage(ledger.snapshot(context.task_id))["test-model"]["numApiCalls"] == 1


def test_unknown_and_repeated_calls_aggregate_without_fabricating_tokens():
    """A repeated failed record contributes one API attempt and zero known tokens."""
    ledger = UsageLedger()
    context = OperationContext(task_id=uuid4())
    call = ModelCall(call_id=uuid4(), agent="testing", model="test-model", status="failed", total_tokens=None)
    usage = OperationUsage(complete=False, calls=[call])
    ledger.record(context, usage)
    ledger.record(context, usage)
    assert aggregate_usage(ledger.snapshot(context.task_id)) == {
        "test-model": {"numApiCalls": 1, "totalTokens": 0},
    }
    assert not ledger.snapshot(context.task_id)[0].usage.complete


async def test_provider_error_keeps_status_and_redacts_key():
    """Expose actionable provider errors while keeping configured credentials private."""
    error = errors.ClientError(404, {"error": {
        "message": "Model unavailable for test-key", "status": "NOT_FOUND",
    }})
    ledger = UsageLedger()
    client, _ = model_client(ledger, error)
    with pytest.raises(ServiceError) as caught:
        await client.generate(OperationContext(task_id=uuid4()), "requirements", "Analyze", Requirements)
    assert "HTTP 404" in str(caught.value)
    assert "Model unavailable" in str(caught.value)
    assert "test-key" not in str(caught.value)


async def test_actual_sdk_accepts_requirements_schema_with_mock_http():
    """Exercise SDK schema conversion and response parsing without an API call."""
    async def provider_response(request):
        """Check the actual JSON Schema wire format before returning a response."""
        config = json.loads(request.content)["generationConfig"]
        assert "responseSchema" not in config
        schema = config["responseJsonSchema"]
        assert schema["$defs"]["Requirements"]["additionalProperties"] is False
        assert schema["$defs"]["Requirement"]["additionalProperties"] is False
        assert "additional_properties" not in json.dumps(schema)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": (
                '{"supported":true,"reason":"","requirements":'
                '{"title":"Web Demo","summary":"Add","requirements":'
                '[{"id":"REQ-001","description":"Add","acceptance_criteria":["Print sum"]}]}}'
            )}]}}],
            "usageMetadata": {"totalTokenCount": 20},
        })

    sdk = genai.Client(api_key="test-key", http_options=types.HttpOptions(
        async_client_args={"transport": httpx.MockTransport(provider_response)},
    ))
    ledger = UsageLedger()
    client = GeminiClient(
        Settings(gemini_api_key=SecretStr("test-key"), gemini_model="test-model"), ledger, client=sdk,
    )
    try:
        result = await RequirementsAgent(client).analyze(OperationContext(task_id=uuid4()), "Build a one-page addition demo")
        assert result.title == "Web Demo"
    finally:
        await client.close()
