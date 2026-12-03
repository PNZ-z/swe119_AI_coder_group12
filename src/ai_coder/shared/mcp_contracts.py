# Peining Zhang, peiniz1@uci.edu
"""Version 1 argument and structured result models for the four MCP tools."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from ai_coder.shared.schemas import (
    FileBundle, ModelCall, OperationUsage, PartialTestRunReport,
    Requirements, Schema, TestRunReport, validate_file_tree,
)
from ai_coder.shared.target_stack import DEPENDENCIES


class ToolIdentity(Schema):
    """Required host-assigned IDs, echoed by the service in every structured reply."""

    task_id: UUID
    operation_id: UUID


class DemoSpec(Schema):
    """Fixed course target carried in every MCP tool request."""

    framework: Literal["fastapi"] = "fastapi"
    frontend: Literal["single_html"] = "single_html"
    storage: Literal["memory"] = "memory"
    entrypoint: Literal["app:app"] = "app:app"
    min_tests: Literal[10] = 10
    min_pass_rate: Literal[0.8] = 0.8
    dependencies: dict[str, str] = Field(default_factory=lambda: dict(DEPENDENCIES))

    @model_validator(mode="after")
    def check_dependencies(self) -> Self:
        """Keep every agent on the pinned dependency list in target-requirements.txt."""
        if self.dependencies != DEPENDENCIES:
            raise ValueError("dependencies must match the pinned target stack")
        return self


class ToolRequest(ToolIdentity):
    """Give every tool the same application scope and acceptance thresholds."""

    spec: DemoSpec = Field(default_factory=DemoSpec)


class GenerateCodeRequest(ToolRequest):
    """Ask the generation service to implement the analyzed requirements."""

    requirements: Requirements


class GenerateTestsRequest(GenerateCodeRequest):
    """Ask the testing service to build the fixed test bundle."""

    application: FileBundle

    @model_validator(mode="after")
    def check_application_paths(self) -> Self:
        """Reserve the tests directory for the fixed test bundle."""
        if any(file.path.casefold().split("/")[0] == "tests" for file in self.application.files):
            raise ValueError("Application files overlap the reserved tests directory")
        return self


class RepairCodeRequest(GenerateTestsRequest):
    """Supply the current application, fixed tests, and latest failure report."""

    tests: FileBundle
    outcome: TestRunReport


class RunTestsRequest(ToolRequest):
    """Run fixed tests against one revision of the application."""

    application: FileBundle
    tests: FileBundle

    @model_validator(mode="after")
    def check_workspace(self) -> Self:
        """Keep application files outside the exclusively owned test directory."""
        if any(file.path.casefold().split("/")[0] == "tests" for file in self.application.files):
            raise ValueError("Application files overlap the reserved tests directory")
        if any(not file.path.startswith("tests/") for file in self.tests.files):
            raise ValueError("Test files must be under tests/")
        validate_file_tree(self.application.files + self.tests.files)
        return self


class RunTestsData(Schema):
    """Classify an observed test run for host repair decisions."""

    classification: Literal["passed", "application_failure", "inconclusive"]
    report: TestRunReport

    @model_validator(mode="after")
    def check_classification(self) -> Self:
        """Require evidence for passing and repairable test results."""
        if self.classification == "passed" and (
            self.report.exit_code != 0
            or not self.report.passed
            or self.report.failed
            or self.report.skipped
            or self.report.errored
        ):
            raise ValueError("A passed run requires a nonempty, fully passing report")
        if self.classification == "application_failure" and (
            self.report.exit_code not in {1, 2} or not self.report.failure_details
        ):
            raise ValueError("An application failure requires a supported exit code and details")
        if self.classification == "inconclusive" and self.report.exit_code not in {0, 5}:
            raise ValueError("An inconclusive run requires a successful or no-tests exit code")
        return self


class ToolError(Schema):
    """A tool failure with a stable code and optional runner diagnostics."""

    code: Literal["invalid_input", "model_error", "runner_error", "timeout", "internal_error"]
    message: str = Field(min_length=1)
    report: PartialTestRunReport | None = None


class ToolSuccess[T](Schema):
    """A tool completed and produced data for the host to inspect."""

    status: Literal["ok"]
    data: T


class ToolFailure(Schema):
    """A tool could not complete its operation."""

    status: Literal["error"]
    error: ToolError


class ToolResponse[T](ToolIdentity):
    """The object carried in MCP structuredContent on success or tool failure."""

    result: Annotated[ToolSuccess[T] | ToolFailure, Field(discriminator="status")]
    usage: OperationUsage


FileResponse = ToolResponse[FileBundle]
RunTestsResponse = ToolResponse[RunTestsData]

TOOL_CONTRACTS: dict[str, tuple[type[ToolIdentity], type[ToolIdentity]]] = {
    "generate_code": (GenerateCodeRequest, FileResponse),
    "repair_code": (RepairCodeRequest, FileResponse),
    "generate_tests": (GenerateTestsRequest, FileResponse),
    "run_tests": (RunTestsRequest, RunTestsResponse),
}
