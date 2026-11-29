# Peining Zhang, peiniz1@uci.edu
"""Small SDK server factory used by development services and team integrations."""

from contextlib import asynccontextmanager

from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, TextContent, Tool
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.routing import Mount

from ai_coder.shared.mcp_contracts import TOOL_CONTRACTS, ToolIdentity


def create_mcp_app(name: str, handlers: dict) -> Starlette:
    """Expose registered contract tools over Streamable HTTP at /mcp."""
    server = Server(name)

    @server.list_tools()
    async def list_tools():
        """Advertise the same schemas that validate actual requests and responses."""
        return [Tool(
            name=tool, description=f"AI Coder {tool}",
            inputSchema=TOOL_CONTRACTS[tool][0].model_json_schema(),
            outputSchema=TOOL_CONTRACTS[tool][1].model_json_schema(),
        ) for tool in handlers]

    @server.call_tool(validate_input=False)
    async def call_tool(tool: str, arguments: dict):
        """Validate inside the handler to preserve IDs on invalid arguments."""
        if tool not in handlers:
            return CallToolResult(isError=True, content=[TextContent(type="text", text="Unknown tool")])
        request_type, response_type = TOOL_CONTRACTS[tool]
        try:
            identity = ToolIdentity.model_validate({
                "task_id": arguments.get("task_id"),
                "operation_id": arguments.get("operation_id"),
            })
        except ValidationError:
            return CallToolResult(isError=True, content=[TextContent(type="text", text="Valid task and operation IDs are required")])
        try:
            request = request_type.model_validate(arguments)
        except ValidationError:
            payload = response_type.model_validate({
                **identity.model_dump(),
                "result": {"status": "error", "error": {
                    "code": "invalid_input", "message": "Arguments do not match the advertised input schema.",
                }},
                "usage": {"complete": True, "calls": []},
            })
        else:
            payload = response_type.model_validate(await handlers[tool](request))
        return CallToolResult(
            structuredContent=payload.model_dump(mode="json"),
            content=[TextContent(type="text", text=payload.model_dump_json())],
            isError=payload.result.status == "error",
        )

    manager = StreamableHTTPSessionManager(server, stateless=True, json_response=True)

    @asynccontextmanager
    async def lifespan(app):
        """Run the SDK transport manager for the application lifetime."""
        async with manager.run():
            yield

    return Starlette(routes=[Mount("/", app=manager.handle_request)], lifespan=lifespan)
