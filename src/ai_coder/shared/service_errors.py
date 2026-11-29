# Peining Zhang, peiniz1@uci.edu
"""Structured tool failures surfaced by service adapters."""

from ai_coder.shared.mcp_contracts import ToolError


class ServiceError(Exception):
    """Retain actionable tool errors and observed runner diagnostics."""

    def __init__(self, error: ToolError):
        """Expose a safe service message to the workflow."""
        self.error = error
        super().__init__(f"{error.code}: {error.message}")
