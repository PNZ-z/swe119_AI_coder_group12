# Jerrick Aguilar, Student ID: 66335000 (pytest failure classification)
"""Record pytest exception evidence used by the application's repair loop.

Runs inside the clean target interpreter, so it must only use the standard library.
"""

import json
import os
import traceback
from pathlib import Path

_app_paths = json.loads(os.environ["AI_CODER_APP_PYTHON_FILES"])
_app_files = {Path(path).resolve() for path in _app_paths}
# Top-level names the application can be imported as, such as `app` for app.py.
_app_modules = {path.split("/")[0].removesuffix(".py") for path in _app_paths}
_evidence = {"case_failure": False, "application_syntax_error": False, "application_import_error": False}


def _is_application_import_error(error: BaseException) -> bool:
    """Importing the application failed because of its own code.

    Covers a missing package or name (ImportError) and any exception raised by app
    code at import time, such as a TypeError from a wrong FastAPI argument.
    """
    if isinstance(error, ImportError) and (error.name or "").split(".")[0] in _app_modules:
        return True
    return any(
        Path(frame.filename).resolve() in _app_files
        for frame in traceback.extract_tb(error.__traceback__)
    )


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
        elif _is_application_import_error(underlying):
            _evidence["application_import_error"] = True
    elif (
        report.when == "call" and isinstance(error, AssertionError)
    ) or any(Path(entry.path).resolve() in _app_files for entry in call.excinfo.traceback):
        _evidence["case_failure"] = True


def pytest_sessionfinish(session, exitstatus):
    """Persist the collected evidence as JSON for the worker to read after the run."""
    Path(os.environ["AI_CODER_PYTEST_EVIDENCE"]).write_text(json.dumps(_evidence), encoding="utf-8")
