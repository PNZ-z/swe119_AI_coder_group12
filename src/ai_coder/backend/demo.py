# Peining Zhang, peiniz1@uci.edu
"""Deterministic fixtures for frontend development; no model or MCP calls."""

from ai_coder.shared.schemas import (
    FileBundle,
    OperationContext,
    ProjectFile,
    Requirement,
    RequirementMapping,
    Requirements,
    TestOutcome,
)


class DemoRequirements:
    """Return a fixed example rather than pretending to analyze the user input."""

    async def analyze(self, context: OperationContext, description: str) -> Requirements:
        """Expose the submitted text and label the fixture assumption."""
        return Requirements(
            title="Demo CLI", summary=description,
            assumptions=["Demo fixture only; the description has not been analyzed."],
            requirements=[Requirement(
                id="REQ-001", description="Print a demo greeting.",
                acceptance_criteria=["The CLI prints Demo only."],
            )],
        )


class DemoGeneration:
    """Provide sample files without generating or executing an application."""

    async def generate_code(
        self, context: OperationContext, requirements: Requirements,
    ) -> FileBundle:
        """Return one fixed Python file for preview."""
        return FileBundle(
            files=[ProjectFile(
                path="main.py",
                content="# Peining Zhang, peiniz1@uci.edu\nprint('Demo only')\n",
            )],
            mappings=[RequirementMapping(requirement_id="REQ-001", paths=["main.py"])],
        )

    async def repair_code(
        self, context: OperationContext, requirements: Requirements,
        application: FileBundle, tests: FileBundle, outcome: TestOutcome,
    ) -> FileBundle:
        """Return a copy for exercising the orchestration interface."""
        return application.model_copy(deep=True)


class DemoTesting:
    """Return simulated results; this adapter never runs pytest or user code."""

    async def generate_tests(
        self, context: OperationContext, requirements: Requirements,
        application: FileBundle,
    ) -> FileBundle:
        """Return a preview fixture, not a requirement-complete test suite."""
        return FileBundle(
            files=[ProjectFile(
                path="tests/test_demo.py",
                content=("# Peining Zhang, peiniz1@uci.edu\n"
                         "# Demo fixture; not executed by this backend.\n"
                         "import subprocess\nimport sys\n\n"
                         "def test_demo():\n"
                         "    result = subprocess.run(\n"
                         "        [sys.executable, 'main.py'], capture_output=True,\n"
                         "        text=True, check=True,\n"
                         "    )\n"
                         "    assert result.stdout.strip() == 'Demo only'\n"),
            )],
            mappings=[RequirementMapping(
                requirement_id="REQ-001", paths=["tests/test_demo.py"],
            )],
        )

    async def run_tests(
        self, context: OperationContext, application: FileBundle, tests: FileBundle,
    ) -> TestOutcome:
        """Return a visibly simulated one-test result with no delivery claim."""
        return TestOutcome(
            passed=1, exit_code=0, simulated=True,
            stdout="DEMO: no tests were executed; this is a fixture result.",
        )
