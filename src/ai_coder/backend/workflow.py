# Peining Zhang, peiniz1@uci.edu
"""Sequential workflow with replaceable services and a bounded repair loop."""

import asyncio
import logging
from uuid import UUID

from ai_coder.backend.ports import GenerationPort, RequirementsPort, TestingPort
from ai_coder.backend.storage import TaskStore
from ai_coder.shared.schemas import (
    OperationContext,
    TaskEvent,
    TaskRecord,
    TaskStatus,
    TaskSubmission,
    validate_file_tree,
)
from ai_coder.shared.service_errors import ServiceError
from ai_coder.shared.usage import UsageLedger

logger = logging.getLogger(__name__)


class BusyError(Exception):
    """Signal that the single task slot is occupied."""


class Workflow:
    """Own the task slot; use one server worker for this initial implementation."""

    def __init__(
        self, store: TaskStore, requirements: RequirementsPort,
        generation: GenerationPort, testing: TestingPort, *,
        mode: str = "demo", ledger: UsageLedger | None = None,
    ):
        """Inject adapters without coupling orchestration to Gemini or MCP."""
        self.store = store
        self.requirements = requirements
        self.generation = generation
        self.testing = testing
        self.mode = mode
        self.ledger = ledger or UsageLedger()
        self.active_task_id: UUID | None = None

    def submit(self, submission: TaskSubmission) -> TaskRecord:
        """Reserve one slot before scheduling asynchronous work."""
        if self.active_task_id is not None:
            raise BusyError("Another task is running; submit again when it finishes.")
        task = TaskRecord(description=submission.description, mode=self.mode)
        self.event(task, TaskStatus.ANALYZING, f"Task accepted in {self.mode} mode.")
        self.active_task_id = task.task_id
        return task

    def event(
        self, task: TaskRecord, stage: TaskStatus, message: str,
        context: OperationContext | None = None,
    ) -> None:
        """Persist ordered progress events and the current partial result."""
        task.status = stage
        task.events.append(TaskEvent(
            sequence=len(task.events) + 1, stage=stage, message=message,
            operation_id=context.operation_id if context else None,
            transport=self.operation_transport(stage) if context else "local",
        ))
        task.result.usage_events = self.ledger.snapshot(task.task_id)
        task.result.usage_complete = (
            self.mode != "demo" and bool(task.result.usage_events)
            and all(entry.usage.complete for entry in task.result.usage_events)
        )
        task.result.mcp_calls = list(self.ledger.traces.get(task.task_id, []))
        self.store.save(task)

    def operation_transport(self, stage: TaskStatus) -> str:
        """Describe the adapter actually used by the current operation."""
        adapter = self.generation
        if stage == TaskStatus.ANALYZING:
            adapter = self.requirements
        elif stage == TaskStatus.TESTING:
            adapter = self.testing
        return getattr(adapter, "transport", "demo")

    async def run(self, task_id: UUID) -> None:
        """Run fixtures through the workflow and always release the task slot."""
        task = None
        try:
            task = self.store.load(task_id)
            context = OperationContext(task_id=task_id)
            self.event(task, TaskStatus.ANALYZING, "Requirements analysis started.", context)
            requirements = await self.requirements.analyze(context, task.description)
            task.result.requirements = requirements

            context = OperationContext(task_id=task_id)
            self.event(task, TaskStatus.GENERATING, "generate_code started.", context)
            application = await self.generation.generate_code(context, requirements)
            task.result.application = application

            context = OperationContext(task_id=task_id)
            self.event(task, TaskStatus.TESTING, "generate_tests started.", context)
            fixed_tests = await self.testing.generate_tests(
                context, requirements, application.model_copy(deep=True),
            )
            task.result.tests = fixed_tests.model_copy(deep=True)
            original_cases = None

            # Initial execution plus at most two code repairs; tests are generated once.
            for attempt in range(3):
                if any(file.path.casefold().split("/")[0] == "tests" for file in application.files):
                    task.result.error = "Application files overlap fixed test paths."
                    self.event(task, TaskStatus.FAILED, task.result.error)
                    return
                validate_file_tree(application.files + fixed_tests.files)
                context = OperationContext(task_id=task_id)
                self.event(task, TaskStatus.TESTING, "run_tests started.", context)
                outcome = await self.testing.run_tests(
                    context, application.model_copy(deep=True),
                    fixed_tests.model_copy(deep=True),
                )
                task.result.test_outcome = outcome
                if outcome.case_ids:
                    if original_cases is not None and sorted(outcome.case_ids) != original_cases:
                        task.result.test_outcome = None
                        task.result.error = "Collected test cases changed between revisions."
                        self.event(task, TaskStatus.FAILED, task.result.error)
                        return
                    original_cases = sorted(outcome.case_ids)
                if outcome.classification == "runner_error":
                    task.result.error = f"Test runner failed (exit code {outcome.exit_code})."
                    self.event(task, TaskStatus.FAILED, task.result.error)
                    return
                if outcome.classification != "application_failure" or attempt == 2:
                    break
                context = OperationContext(task_id=task_id)
                task.result.repair_attempts = attempt + 1
                self.event(task, TaskStatus.REPAIRING, "repair_code started.", context)
                application = await self.generation.repair_code(
                    context, requirements, application.model_copy(deep=True),
                    fixed_tests.model_copy(deep=True), outcome,
                )
                task.result.application = application
                task.result.test_outcome = None

            self.event(
                task, TaskStatus.COMPLETED,
                "Workflow finished.",
            )
        except ServiceError as exc:
            if task is not None:
                task.result.error = str(exc)
                task.result.runner_error = exc.error.report
                self.event(task, TaskStatus.FAILED, task.result.error)
        except asyncio.CancelledError:
            if task is not None:
                task.result.error = "Task interrupted before the workflow finished."
                self.event(task, TaskStatus.INTERRUPTED, task.result.error)
            raise
        except Exception:
            logger.exception("Workflow failed for task %s", task_id)
            if task is not None:
                task.result.error = "Workflow service failed; inspect the backend log."
                self.event(task, TaskStatus.FAILED, task.result.error)
        finally:
            if self.active_task_id == task_id:
                self.active_task_id = None
            self.ledger.release(task_id)
