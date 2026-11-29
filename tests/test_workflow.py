# Peining Zhang, peiniz1@uci.edu
"""Verify orchestration behavior using controlled service adapters."""

from asyncio import CancelledError

import pytest

from ai_coder.backend.demo import DemoGeneration, DemoRequirements, DemoTesting
from ai_coder.backend.storage import TaskStore
from ai_coder.backend.workflow import BusyError, Workflow
from ai_coder.shared.schemas import TaskStatus, TaskSubmission
from ai_coder.shared.schemas import TestOutcome as Outcome


class ScriptedTesting(DemoTesting):
    """Fail a chosen number of executions while recording test bundle identity."""

    def __init__(self, failures):
        """Set the failure schedule independently of application contents."""
        self.failures = failures
        self.generated = 0
        self.executed_tests = []

    async def generate_tests(self, context, requirements, application):
        """Count generations so repairs cannot silently replace tests."""
        self.generated += 1
        return await super().generate_tests(context, requirements, application)

    async def run_tests(self, context, application, tests):
        """Return a scripted outcome rather than execute generated files."""
        self.executed_tests.append(tests.model_dump())
        failing = len(self.executed_tests) <= self.failures
        return Outcome(
            passed=0 if failing else 1, failed=1 if failing else 0,
            exit_code=1 if failing else 0, simulated=True,
            failure_details=["Demo assertion failed"] if failing else [],
        )


class MutatingGeneration(DemoGeneration):
    """Exercise the copy boundary against an adapter that mutates its input."""

    async def repair_code(self, context, requirements, application, tests, outcome):
        """Try to alter tests; orchestration must retain its own fixed snapshot."""
        tests.files[0].content = "replaced by repair"
        return application


@pytest.mark.parametrize("failures,repairs,runs", [(0, 0, 1), (1, 1, 2), (2, 2, 3), (9, 2, 3)])
async def test_repair_limit_and_fixed_tests(tmp_path, failures, repairs, runs):
    """Stop on success or two repairs and never regenerate or replace tests."""
    store = TaskStore(tmp_path)
    testing = ScriptedTesting(failures)
    workflow = Workflow(store, DemoRequirements(), MutatingGeneration(), testing)
    task = workflow.submit(TaskSubmission(description="Build a CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.COMPLETED
    assert saved.result.repair_attempts == repairs
    assert saved.result.test_outcome.failed == (1 if failures > 2 else 0)
    assert len(testing.executed_tests) == runs
    assert testing.generated == 1
    assert all(tests == testing.executed_tests[0] for tests in testing.executed_tests)
    assert saved.result.tests.model_dump() == testing.executed_tests[0]
    assert workflow.active_task_id is None
    operations = [event.operation_id for event in saved.events if event.operation_id]
    assert len(operations) == len(set(operations))
    assert [event.sequence for event in saved.events] == list(range(1, len(saved.events) + 1))


async def test_busy_slot_is_reusable_after_completion(tmp_path):
    """Reject overlapping submissions and accept new work after completion."""
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), DemoTesting())
    submission = TaskSubmission(description="Build a CLI")
    first = workflow.submit(submission)
    with pytest.raises(BusyError):
        workflow.submit(submission)
    await workflow.run(first.task_id)
    assert workflow.submit(submission).task_id != first.task_id


class BrokenGeneration(DemoGeneration):
    """Represent an unavailable service, which must not consume repair rounds."""

    async def generate_code(self, context, requirements):
        """Fail before returning application files."""
        raise ConnectionError("Service unavailable")


async def test_service_failure_preserves_partial_result_and_releases_slot(tmp_path):
    """Keep completed analysis and expose failure without attempting code repair."""
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), BrokenGeneration(), DemoTesting())
    task = workflow.submit(TaskSubmission(description="Build a CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.FAILED
    assert saved.result.requirements is not None
    assert saved.result.application is None
    assert saved.result.repair_attempts == 0
    assert saved.result.error
    assert workflow.active_task_id is None


@pytest.mark.parametrize("error_type", [ConnectionError, CancelledError])
async def test_failed_rerun_keeps_repaired_revision_without_previous_outcome(tmp_path, error_type):
    """A revised application cannot inherit the previous revision's passing grade."""
    generation = DemoGeneration()
    testing = DemoTesting()
    store = TaskStore(tmp_path)
    first_outcome = Outcome(passed=8, failed=2, exit_code=1)
    outcomes = iter([first_outcome, error_type("Rerun interrupted")])

    async def run_tests(context, application, tests):
        """Return a passing grade before repair, then fail the rerun."""
        result = next(outcomes)
        if isinstance(result, BaseException):
            raise result
        return result

    async def repair_code(context, requirements, application, tests, outcome):
        """Change the application after confirming the earlier grade."""
        assert outcome.delivery_gate_met
        application.files[0].content += "# Revision two\n"
        return application

    testing.run_tests = run_tests
    generation.repair_code = repair_code
    workflow = Workflow(store, DemoRequirements(), generation, testing)
    task = workflow.submit(TaskSubmission(description="Build a CLI"))
    if error_type is CancelledError:
        with pytest.raises(CancelledError):
            await workflow.run(task.task_id)
        store.interrupt_unfinished()
        expected_status = TaskStatus.INTERRUPTED
    else:
        await workflow.run(task.task_id)
        expected_status = TaskStatus.FAILED
    saved = store.load(task.task_id)
    assert saved.status == expected_status
    assert "# Revision two" in saved.result.application.files[0].content
    assert saved.result.test_outcome is None


async def test_internal_runner_error_stops_without_repair(tmp_path):
    """Keep runner diagnostics and mark the task failed immediately."""
    testing = DemoTesting()

    async def run_tests(context, application, tests):
        """Return a pytest internal error."""
        return Outcome(exit_code=3, stderr="Internal error")

    testing.run_tests = run_tests
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), testing)
    task = workflow.submit(TaskSubmission(description="Build a CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.FAILED
    assert saved.result.repair_attempts == 0
    assert saved.result.test_outcome.stderr == "Internal error"
    assert "exit code 3" in saved.result.error


@pytest.mark.parametrize("collision_on_repair", [False, True])
async def test_path_collision_is_rejected_before_runner(tmp_path, collision_on_repair):
    """Reject initial and repaired application files that would overwrite a fixed test."""
    generation = DemoGeneration()
    generate = generation.generate_code

    async def generate_code(context, requirements):
        """Optionally introduce a conflicting application path at generation."""
        application = await generate(context, requirements)
        if not collision_on_repair:
            application.files[0].path = "tests/test_demo.py"
        return application

    async def repair_code(context, requirements, application, tests, outcome):
        """Introduce an alias on a case-insensitive filesystem after a failed test."""
        application.files[0].path = "Tests/TEST_DEMO.py"
        return application

    generation.generate_code = generate_code
    generation.repair_code = repair_code
    testing = ScriptedTesting(failures=1)
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), generation, testing)
    task = workflow.submit(TaskSubmission(description="Build a CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.FAILED
    assert "overlap" in saved.result.error
    assert len(testing.executed_tests) == int(collision_on_repair)
    assert saved.result.test_outcome is None


async def test_failing_test_generation_cannot_mutate_saved_application(tmp_path):
    """A test generator can fail after changing its input without changing task files."""
    testing = DemoTesting()

    async def generate_tests(context, requirements, application):
        """Modify the received bundle and then raise before returning tests."""
        application.files[0].content = "replaced by test generation"
        raise ConnectionError("Test generator unavailable")

    testing.generate_tests = generate_tests
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), testing)
    task = workflow.submit(TaskSubmission(description="Build a CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.FAILED
    assert "print('Demo only')" in saved.result.application.files[0].content


async def test_restart_interrupts_only_unfinished_tasks(tmp_path):
    """Completed tasks survive restart; interrupted work is never resumed."""
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), DemoTesting())
    completed = workflow.submit(TaskSubmission(description="First task"))
    await workflow.run(completed.task_id)
    unfinished = workflow.submit(TaskSubmission(description="Second task"))
    TaskStore(tmp_path).interrupt_unfinished()
    assert store.load(completed.task_id).status == TaskStatus.COMPLETED
    interrupted = store.load(unfinished.task_id)
    assert interrupted.status == TaskStatus.INTERRUPTED
    assert "restarted" in interrupted.result.error
    event_count = len(interrupted.events)
    store.interrupt_unfinished()
    assert len(store.load(unfinished.task_id).events) == event_count


@pytest.mark.parametrize("classification,exit_code,expected_repairs", [
    ("application_failure", 2, 1),
    ("inconclusive", 0, 0),
    ("inconclusive", 5, 0),
])
async def test_explicit_runner_classification_controls_repair(tmp_path, classification, exit_code, expected_repairs):
    """Preserve service classification across exit-code differences."""
    testing = DemoTesting()
    attempts = []

    async def run_tests(context, application, tests):
        """Produce one classified result followed by a passing repair result."""
        attempts.append(context.operation_id)
        if len(attempts) > 1:
            return Outcome(passed=1, exit_code=0, classification="passed")
        return Outcome(
            skipped=1, exit_code=exit_code, classification=classification,
            failure_details=["Application syntax prevents collection"],
        )

    testing.run_tests = run_tests
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), testing)
    task = workflow.submit(TaskSubmission(description="CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.COMPLETED
    assert saved.result.repair_attempts == expected_repairs


async def test_changed_case_ids_cannot_produce_a_passing_grade(tmp_path):
    """Detect changed collection even when the test bundle itself stays unchanged."""
    testing = DemoTesting()
    outcomes = iter([
        Outcome(failed=1, exit_code=1, case_ids=["tests/test_cli.py::original"]),
        Outcome(passed=1, exit_code=0, case_ids=["tests/test_cli.py::replacement"]),
    ])

    async def run_tests(context, application, tests):
        """Change the reported case identity during the repair cycle."""
        return next(outcomes)

    testing.run_tests = run_tests
    store = TaskStore(tmp_path)
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), testing)
    task = workflow.submit(TaskSubmission(description="CLI"))
    await workflow.run(task.task_id)
    saved = store.load(task.task_id)
    assert saved.status == TaskStatus.FAILED
    assert saved.result.test_outcome is None
    assert "changed" in saved.result.error
