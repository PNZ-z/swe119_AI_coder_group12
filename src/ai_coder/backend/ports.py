# Peining Zhang, peiniz1@uci.edu
"""Service boundaries; real MCP adapters can implement these interfaces later."""

from typing import Protocol

from ai_coder.shared.schemas import (
    FileBundle,
    OperationContext,
    Requirements,
    TestOutcome,
)


class RequirementsPort(Protocol):
    """Contract for local requirements analysis."""

    async def analyze(self, context: OperationContext, description: str) -> Requirements:
        """Convert a description into structured requirements."""
        ...


class GenerationPort(Protocol):
    """Contracts for the future generation MCP client."""

    async def generate_code(
        self, context: OperationContext, requirements: Requirements
    ) -> FileBundle:
        """Generate application files and requirement mappings."""
        ...

    async def repair_code(
        self, context: OperationContext, requirements: Requirements,
        application: FileBundle, tests: FileBundle, outcome: TestOutcome,
    ) -> FileBundle:
        """Repair application files using unchanged tests and failure details."""
        ...


class TestingPort(Protocol):
    """Contracts for the future testing MCP client."""

    async def generate_tests(
        self, context: OperationContext, requirements: Requirements,
        application: FileBundle,
    ) -> FileBundle:
        """Generate the test bundle once per task."""
        ...

    async def run_tests(
        self, context: OperationContext, application: FileBundle, tests: FileBundle,
    ) -> TestOutcome:
        """Execute existing tests against the supplied application."""
        ...
