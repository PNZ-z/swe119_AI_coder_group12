# Peining Zhang, peiniz1@uci.edu
"""Streamable HTTP adapters for the two course MCP services."""

import asyncio
from datetime import timedelta
from time import monotonic

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ai_coder.shared.mcp_contracts import (
    TOOL_CONTRACTS, GenerateCodeRequest, GenerateTestsRequest, RepairCodeRequest,
    RunTestsRequest, ToolError,
)
from ai_coder.shared.schemas import MCPTrace, OperationContext, TestOutcome, TestRunReport
from ai_coder.shared.service_errors import ServiceError
from ai_coder.shared.usage import UsageLedger


class MCPService:
    """Validate requests and replies, collect usage, and record actual invocations."""

    transport = "mcp"

    def __init__(self, url: str, ledger: UsageLedger, timeout: float = 60, simulated: bool = False):
        """Share one ledger between requirements analysis and both adapters."""
        self.url, self.ledger, self.timeout, self.simulated = url, ledger, timeout, simulated

    async def invoke(self, tool: str, request):
        """Open a bounded SDK session for one tool call without automatic retries."""
        context = OperationContext(task_id=request.task_id, operation_id=request.operation_id)
        started = monotonic()
        status = "error"
        received_usage = False
        try:
            async with asyncio.timeout(self.timeout):
                async with httpx.AsyncClient(timeout=self.timeout, trust_env=False) as http:
                    async with streamable_http_client(self.url, http_client=http) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            tools = await session.list_tools()
                            if tool not in {item.name for item in tools.tools}:
                                raise ValueError(f"Required tool is missing: {tool}")
                            response = await session.call_tool(
                                tool, request.model_dump(mode="json"),
                                read_timeout_seconds=timedelta(seconds=self.timeout),
                            )
            if response.structuredContent is None:
                raise ValueError("Service returned an unstructured tool error")
            result = TOOL_CONTRACTS[tool][1].model_validate(response.structuredContent)
            if (result.task_id, result.operation_id) != (context.task_id, context.operation_id):
                raise ValueError("Service response IDs do not match the request")
            if response.isError != (result.result.status == "error"):
                raise ValueError("Service error flag disagrees with the structured result")
            self.ledger.record(context, result.usage)
            received_usage = True
            if result.result.status == "error":
                raise ServiceError(result.result.error)
            status = "ok"
            return result.result.data
        except ServiceError:
            raise
        except TimeoutError as exc:
            raise ServiceError(ToolError(code="timeout", message=f"{tool} timed out")) from exc
        except Exception as exc:
            raise ServiceError(ToolError(code="internal_error", message=f"{tool} MCP communication or contract validation failed")) from exc
        finally:
            if not received_usage:
                self.ledger.missing(context)
            self.ledger.traces.setdefault(context.task_id, []).append(MCPTrace(
                **context.model_dump(), tool=tool, server=self.url, status=status,
                duration_ms=int((monotonic() - started) * 1000),
            ))


class MCPGeneration(MCPService):
    """Implement the generation port using the shared wire contract."""

    async def generate_code(self, context, requirements):
        """Call the generation service and return its full application bundle."""
        return await self.invoke("generate_code", GenerateCodeRequest(**context.model_dump(), requirements=requirements))

    async def repair_code(self, context, requirements, application, tests, outcome):
        """Send raw observed results while preserving the fixed test bundle."""
        report = TestRunReport.model_validate({
            key: getattr(outcome, key) for key in TestRunReport.model_fields
        })
        return await self.invoke("repair_code", RepairCodeRequest(
            **context.model_dump(), requirements=requirements, application=application,
            tests=tests, outcome=report,
        ))


class MCPTesting(MCPService):
    """Preserve service classifications when adapting runner results."""

    async def generate_tests(self, context, requirements, application):
        """Generate the fixed tests once for the current task."""
        return await self.invoke("generate_tests", GenerateTestsRequest(
            **context.model_dump(), requirements=requirements, application=application,
        ))

    async def run_tests(self, context, application, tests):
        """Retain application failures and inconclusive results across the port."""
        result = await self.invoke("run_tests", RunTestsRequest(
            **context.model_dump(), application=application, tests=tests,
        ))
        return TestOutcome(
            **result.report.model_dump(), classification=result.classification,
            simulated=self.simulated,
        )
