# Peining Zhang, peiniz1@uci.edu
"""Requirements analysis using the shared Gemini client."""

from pydantic import BaseModel, Field

from ai_coder.shared.mcp_contracts import ToolError
from ai_coder.shared.prompts import DEMO_SCOPE, REQUIREMENTS_INSTRUCTIONS
from ai_coder.shared.schemas import Requirements
from ai_coder.shared.service_errors import ServiceError


class AnalysisResponse(BaseModel):
    """Represent acceptance or rejection within the minimal web demo scope."""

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
            f"{DEMO_SCOPE}\n{REQUIREMENTS_INSTRUCTIONS}\n"
            f"User description:\n{description}",
            AnalysisResponse,
        )
        if not result.supported or result.requirements is None:
            raise ServiceError(ToolError(code="invalid_input", message=result.reason or "Unsupported demo requirements"))
        return result.requirements
