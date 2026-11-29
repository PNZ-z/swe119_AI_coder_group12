# Peining Zhang, peiniz1@uci.edu
"""Controlled pytest plugin for the trusted reference project."""

import json
import os
from pathlib import Path

_cases = []
_states = {}
_details = []
_priority = {"passed": 0, "skipped": 1, "failed": 2, "errored": 3}


def pytest_collection_finish(session):
    """Capture the unique collected case IDs before execution."""
    _cases.extend(item.nodeid for item in session.items)


def pytest_runtest_logreport(report):
    """Reduce setup, call, and teardown into one final status per case."""
    state = "passed"
    if report.failed:
        state = "failed" if report.when == "call" else "errored"
        _details.append(str(report.longrepr))
    elif report.skipped or hasattr(report, "wasxfail"):
        state = "skipped"
    if _priority[state] >= _priority.get(_states.get(report.nodeid, "passed"), 0):
        _states[report.nodeid] = state


def pytest_collectreport(report):
    """Retain collection diagnostics separately from individual case counts."""
    if report.failed:
        _details.append(str(report.longrepr))


def pytest_sessionfinish(session, exitstatus):
    """Write a single final report outside the generated workspace."""
    counts = {key: 0 for key in _priority}
    for case in _cases:
        counts[_states.get(case, "errored")] += 1
    Path(os.environ["AI_CODER_PYTEST_REPORT"]).write_text(json.dumps({
        **counts, "case_ids": _cases, "failure_details": _details,
    }), encoding="utf-8")
