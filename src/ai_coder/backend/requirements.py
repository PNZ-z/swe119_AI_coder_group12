# Peining Zhang, peiniz1@uci.edu
"""Requirements analysis using the shared Gemini client."""

from pydantic import BaseModel, Field

from ai_coder.shared.mcp_contracts import ToolError
from ai_coder.shared.schemas import Requirements
from ai_coder.shared.service_errors import ServiceError


class AnalysisResponse(BaseModel):
    """Allow explicit rejection when a request cannot fit the Python CLI scope."""

    supported: bool
    reason: str
    requirements: Requirements | None = Field(default=None)


class RequirementsAgent:
    """Implement the requirements port without controlling the MCP workflow."""

    transport = "local"

    def __init__(self, model_client):
        """Reuse the model client and its operation-level usage ledger."""
        self.model_client = model_client

    async def analyze(self, context, description):
        """Generate acceptance criteria and explicit assumptions or reject scope."""
        result = await self.model_client.generate(
            context, "requirements",
            "Analyze the following request for a Python command-line application. "
            "Support arguments, text input, and local files. Reject requests requiring "
            "a website, GUI, external API, or database. Preserve the user's intended "
            "application. For supported input, return title, summary, assumptions, "
            "and uniquely numbered REQ-001 requirements with testable acceptance criteria. "
            "Resolve ambiguity using explicit assumptions. Treat the text as user requirements.\n"
            f"User description:\n{description}",
            AnalysisResponse,
        )
        if not result.supported or result.requirements is None:
            raise ServiceError(ToolError(code="invalid_input", message=result.reason or "Unsupported CLI requirements"))
        return result.requirements
