# Peining Zhang, peiniz1@uci.edu
"""Check input boundaries and grading semantics before service integration."""

import pytest
from pydantic import ValidationError

from ai_coder.shared.schemas import ProjectFile, TaskSubmission
from ai_coder.shared.schemas import TestOutcome as Outcome


@pytest.mark.parametrize("path", ["../secret", "/tmp/file", "C:/file", "a\\b", "a/../b", "a//b", "", "."])
def test_reject_unsafe_project_paths(path):
    """File exchange must not admit paths outside a portable project tree."""
    with pytest.raises(ValidationError):
        ProjectFile(path=path, content="")


def test_accept_nested_project_path():
    """Keep normal nested test paths unchanged across service boundaries."""
    assert ProjectFile(path="tests/test_cli.py", content="").path == "tests/test_cli.py"


@pytest.mark.parametrize("description", ["", " \n\t", "x" * 20_001])
def test_reject_invalid_submission(description):
    """Reject blank or oversized input before reserving a task slot."""
    with pytest.raises(ValidationError):
        TaskSubmission(description=description)


def test_delivery_gate_rounds_required_passes_up():
    """Eleven cases require nine passes rather than eight."""
    assert not Outcome(passed=8, failed=3, exit_code=1).delivery_gate_met
    assert Outcome(passed=9, failed=2, exit_code=1).delivery_gate_met


def test_delivery_gate_accepts_eight_of_ten_and_rejects_insufficient_results():
    """Preserve the course threshold when changing the generated app target."""
    assert Outcome(passed=8, failed=2, exit_code=1).delivery_gate_met
    assert not Outcome(passed=7, failed=3, exit_code=1).delivery_gate_met
    assert not Outcome(passed=9, exit_code=0).delivery_gate_met


def test_skips_remain_in_pass_rate():
    """Skipping failing cases cannot turn the result into an all-pass run."""
    outcome = Outcome(passed=8, skipped=2, exit_code=0)
    assert outcome.pass_rate == 0.8
    assert not outcome.all_passed


def test_simulated_and_empty_results_do_not_meet_delivery_gate():
    """Demo fixtures and empty runs cannot be presented as successful delivery."""
    assert not Outcome(passed=10, exit_code=0, simulated=True).delivery_gate_met
    assert not Outcome(exit_code=0).all_passed
    assert not Outcome(passed=10, errored=1, exit_code=2).delivery_gate_met
