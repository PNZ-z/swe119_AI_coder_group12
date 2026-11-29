# Peining Zhang, peiniz1@uci.edu
"""Exercise the actual installed SDK against local independent HTTP services."""

from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ai_coder.dev.smoke import reference_services, run_smoke


async def test_full_real_mcp_workflow():
    """Run real tests, repair once, retain collection, and open the downloaded web app."""
    summary = await run_smoke()
    assert summary["tests_passed"] == summary["tests_total"] == 10
    assert summary["transport"] == "Streamable HTTP"
    assert summary["model_api_calls"] == 0
    assert summary["downloaded_app_result"] == "5"


async def test_sdk_validation_error_with_valid_ids_keeps_structured_usage():
    """Missing requirements reach our handler and return invalid_input before any model call."""
    async with reference_services() as (url, _):
        async with httpx.AsyncClient(trust_env=False) as http:
            async with streamable_http_client(url, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    await session.list_tools()
                    arguments = {"task_id": str(uuid4()), "operation_id": str(uuid4())}
                    result = await session.call_tool("generate_code", arguments)
                    assert result.isError is True
                    payload = result.structuredContent
                    assert payload["result"]["error"]["code"] == "invalid_input"
                    assert payload["usage"] == {"complete": True, "calls": []}
                    assert (payload["task_id"], payload["operation_id"]) == (
                        arguments["task_id"], arguments["operation_id"],
                    )
