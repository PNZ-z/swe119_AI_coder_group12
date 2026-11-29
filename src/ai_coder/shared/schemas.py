# Peining Zhang, peiniz1@uci.edu
"""Transport-independent contracts for the first workflow iteration."""

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


def utc_now() -> datetime:
    """Create a timezone-aware timestamp for persisted events."""
    return datetime.now(UTC)


class Schema(BaseModel):
    """Reject misspelled contract fields at integration boundaries."""

    model_config = ConfigDict(extra="forbid")


class TaskStatus(StrEnum):
    """Workflow stages exposed to the frontend."""

    ANALYZING = "analyzing"
    GENERATING = "generating"
    TESTING = "testing"
    REPAIRING = "repairing"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"

    @property
    def terminal(self) -> bool:
        """Identify tasks that will receive no further background work."""
        return self in {self.COMPLETED, self.FAILED, self.INTERRUPTED}


class TaskSubmission(Schema):
    """Text-only submission; uploads belong to a later iteration."""

    description: str = Field(min_length=1, max_length=20_000)

    @field_validator("description")
    @classmethod
    def nonblank_description(cls, value: str) -> str:
        """Normalize user text and reject whitespace-only requests."""
        if not value.strip():
            raise ValueError("Description must contain text")
        return value.strip()


class Requirement(Schema):
    """An individually identifiable application requirement."""

    id: str = Field(pattern=r"^REQ-\d{3,}$")
    description: str
    acceptance_criteria: list[str] = Field(min_length=1)


class Requirements(Schema):
    """Output contract for the requirements analysis step."""

    title: str
    summary: str
    assumptions: list[str] = Field(default_factory=list)
    requirements: list[Requirement] = Field(min_length=1)


class ProjectFile(Schema):
    """An in-memory file transferred between services, never an absolute path."""

    path: str
    content: str

    @field_validator("path")
    @classmethod
    def relative_path(cls, value: str) -> str:
        """Keep portable project paths within the future task workspace."""
        if (
            not value
            or "\\" in value
            or ":" in value
            or "\x00" in value
            or PurePosixPath(value).is_absolute()
            or any(part in {"", ".", ".."} for part in value.split("/"))
        ):
            raise ValueError("Use a relative POSIX file path without traversal")
        return value


class RequirementMapping(Schema):
    """Connect a requirement to application or test file paths."""

    requirement_id: str
    paths: list[str]


class FileBundle(Schema):
    """Files and requirement mappings returned by a generation step."""

    files: list[ProjectFile] = Field(min_length=1)
    mappings: list[RequirementMapping] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_file_tree(self):
        """Reject duplicates and file/directory conflicts before materialization."""
        validate_file_tree(self.files)
        return self


def validate_file_tree(files: list[ProjectFile]) -> None:
    """Check portable file paths, including case-insensitive filesystem aliases."""
    paths = sorted(file.path.casefold() for file in files)
    for previous, current in zip(paths, paths[1:]):
        if current == previous or current.startswith(previous + "/"):
            raise ValueError("File paths overlap or conflict with directories")


class OperationContext(Schema):
    """Identity carried by every future MCP operation."""

    task_id: UUID
    operation_id: UUID = Field(default_factory=uuid4)


class PartialTestRunReport(Schema):
    """Observed runner diagnostics, including output captured before a timeout."""

    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    errored: int = Field(default=0, ge=0)
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    failure_details: list[str] = Field(default_factory=list)
    case_ids: list[str] = Field(default_factory=list)


class TestRunReport(PartialTestRunReport):
    """A finished run always includes its observed exit code."""

    exit_code: int

    @model_validator(mode="after")
    def check_unique_cases(self):
        """When collection IDs are available, count each collected case exactly once."""
        if self.case_ids and (
            len(set(self.case_ids)) != len(self.case_ids)
            or len(self.case_ids) != self.passed + self.failed + self.skipped + self.errored
        ):
            raise ValueError("Each collected case must contribute exactly one final result")
        return self


class TestOutcome(TestRunReport):
    """Backend result with grading fields and support for demo fixtures."""

    simulated: bool = False
    classification: Literal["passed", "application_failure", "inconclusive", "runner_error"] | None = None

    @model_validator(mode="after")
    def classify_legacy_result(self):
        """Load older demo snapshots while retaining explicit service classifications."""
        if self.classification is None:
            if self.all_passed:
                self.classification = "passed"
            elif self.exit_code == 1:
                self.classification = "application_failure"
            elif self.exit_code in {0, 5}:
                self.classification = "inconclusive"
            else:
                self.classification = "runner_error"
        return self

    @computed_field
    @property
    def total(self) -> int:
        """Count all reported cases, including skips and errors."""
        return self.passed + self.failed + self.skipped + self.errored

    @computed_field
    @property
    def pass_rate(self) -> float:
        """Return a fraction; skips and errors remain in the denominator."""
        return self.passed / self.total if self.total else 0.0

    @property
    def all_passed(self) -> bool:
        """Allow early completion only for a nonempty, successful run."""
        return self.total > 0 and self.passed == self.total and self.exit_code == 0

    @computed_field
    @property
    def delivery_gate_met(self) -> bool:
        """Require real results, ten cases, and at least 80 percent passing."""
        return (
            not self.simulated
            and self.total >= 10
            and self.passed * 5 >= self.total * 4
            and self.errored == 0
            and self.exit_code in {0, 1}
        )


class TaskEvent(Schema):
    """An ordered workflow event, explicitly labeled by its transport."""

    sequence: int
    timestamp: datetime = Field(default_factory=utc_now)
    stage: TaskStatus
    message: str
    operation_id: UUID | None = None
    transport: Literal["local", "demo", "mcp"] = "local"


class ModelCall(Schema):
    """One outgoing provider attempt, including failed attempts."""

    call_id: UUID
    agent: Literal["requirements", "generation", "testing"]
    model: str = Field(min_length=1)
    status: Literal["succeeded", "failed"]
    total_tokens: int | None = Field(ge=0)


class OperationUsage(Schema):
    """Available call records for a single operation."""

    complete: bool
    calls: list[ModelCall]

    @model_validator(mode="after")
    def check_complete_usage(self):
        """Unknown tokens require an incomplete report."""
        if self.complete and any(call.total_tokens is None for call in self.calls):
            raise ValueError("Unknown token counts require usage.complete=false")
        return self


class UsageEntry(OperationContext):
    """Associate operation usage with its original task and operation."""

    usage: OperationUsage


class MCPTrace(OperationContext):
    """Observed MCP tool invocation without request contents or credentials."""

    tool: str
    server: str
    status: Literal["ok", "error"]
    duration_ms: int


class TaskResult(Schema):
    """Incrementally persisted output; real model usage is deferred."""

    requirements: Requirements | None = None
    application: FileBundle | None = None
    tests: FileBundle | None = None
    test_outcome: TestOutcome | None = None
    repair_attempts: int = 0
    usage_complete: bool = False
    usage_events: list[UsageEntry] = Field(default_factory=list)
    mcp_calls: list[MCPTrace] = Field(default_factory=list)
    runner_error: PartialTestRunReport | None = None
    error: str | None = None


class TaskRecord(Schema):
    """Complete task snapshot stored as JSON."""

    task_id: UUID = Field(default_factory=uuid4)
    description: str
    mode: Literal["demo", "mcp", "live"] = "demo"
    status: TaskStatus = TaskStatus.ANALYZING
    created_at: datetime = Field(default_factory=utc_now)
    events: list[TaskEvent] = Field(default_factory=list)
    result: TaskResult = Field(default_factory=TaskResult)
