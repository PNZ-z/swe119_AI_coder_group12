# Jerrick Aguilar, Student ID: 66335000 (pytest failure classification)
"""Record pytest exception evidence used by the application's repair loop."""

import json
import os
from pathlib import Path

_app_files = {Path(path).resolve() for path in json.loads(os.environ["AI_CODER_APP_PYTHON_FILES"])}
_evidence = {"case_failure": False, "application_syntax_error": False}


def pytest_exception_interact(node, call, report):
    """Keep ordinary failed assertions and errors attributable to app source."""
    if not report.failed or call.excinfo is None:
        return
    error = call.excinfo.value
    if report.when == "collect":
        underlying = error.__cause__ or error
        if (
            isinstance(underlying, SyntaxError) and underlying.filename
            and Path(underlying.filename).resolve() in _app_files
        ):
            _evidence["application_syntax_error"] = True
    elif (
        report.when == "call" and isinstance(error, AssertionError)
    ) or any(Path(entry.path).resolve() in _app_files for entry in call.excinfo.traceback):
        _evidence["case_failure"] = True


def pytest_sessionfinish(session, exitstatus):
    Path(os.environ["AI_CODER_PYTEST_EVIDENCE"]).write_text(json.dumps(_evidence), encoding="utf-8")
