# Jerrick Aguilar, Student ID: 66335000 (pytest execution worker)
"""Run pytest inside the disposable worker started by the testing service."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ai_coder.shared.mcp_contracts import RunTestsData, RunTestsRequest, RunTestsResponse, ToolSuccess
from ai_coder.shared.schemas import OperationUsage, PartialTestRunReport, TestRunReport
from ai_coder.testing.runner import (
    LOG_LIMIT, MAX_WORKER_OUTPUT, WORKER_TIMEOUT, RunResult, decode_log, is_test_module, runner_failure,
)

# Standard-library-only pytest plugins, copied into the workspace so the clean target
# interpreter can load them without seeing the rest of ai_coder.
PLUGINS = {
    "pytest_report": Path(__file__).resolve().parents[1] / "dev" / "pytest_report.py",
    "pytest_evidence": Path(__file__).resolve().with_name("pytest_evidence.py"),
}


def target_python() -> str:
    """Interpreter with only target-requirements.txt installed; local runs fall back to this one."""
    return os.environ.get("AI_CODER_TARGET_PYTHON") or sys.executable


def classify(report: TestRunReport, evidence: dict) -> RunResult:
    """Turn a pytest run and its evidence into pass/inconclusive/application_failure.

    Failures only count as the application's when the recorded evidence attributes
    them to app source; anything else is reported as a runner_error.
    """
    if report.exit_code == 0 and report.passed and not (report.skipped or report.failed or report.errored):
        classification = "passed"
    elif report.exit_code in {0, 5}:
        classification = "inconclusive"
    elif report.failure_details and (
        (report.exit_code == 1 and evidence.get("case_failure"))
        or (report.exit_code == 2 and (
            evidence.get("application_syntax_error") or evidence.get("application_import_error")
        ))
    ):
        classification = "application_failure"
    else:
        return runner_failure("runner_error", "pytest failed without attributable application evidence.", report)
    return ToolSuccess(
        status="ok", data=RunTestsData(classification=classification, report=report),
    )


def read_log(path: Path) -> str:
    """Read a capped slice of a log file and decode it with the shared truncation rule."""
    with path.open("rb") as stream:
        return decode_log(stream.read(LOG_LIMIT + 1))


def read_report(path: Path) -> dict:
    """Load a JSON-object report written by a plugin, rejecting oversized or non-object data."""
    with path.open("rb") as stream:
        data = stream.read(MAX_WORKER_OUTPUT + 1)
    if len(data) > MAX_WORKER_OUTPUT:
        raise ValueError("pytest report exceeds the size limit")
    report = json.loads(data)
    if not isinstance(report, dict):
        raise ValueError("pytest report must be a JSON object")
    return report


def execute_pytest(request: RunTestsRequest, *, timeout: float = WORKER_TIMEOUT) -> RunResult:
    """Materialize one bundle and run only its fixed test modules."""
    test_paths = [file.path for file in request.tests.files if is_test_module(file.path)]
    if not test_paths:
        return runner_failure("invalid_input", "The fixed bundle has no pytest test modules.")

    with TemporaryDirectory(prefix="ai-coder-pytest-") as directory:
        root = Path(directory)
        project = root / "project"
        try:
            for file in request.application.files + request.tests.files:
                destination = project / file.path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(file.content, encoding="utf-8")
            config = root / "pytest.ini"
            config.write_text("[pytest]\n", encoding="utf-8")
            plugins = root / "plugins"
            plugins.mkdir()
            for name, source in PLUGINS.items():
                shutil.copyfile(source, plugins / f"{name}.py")
        except (OSError, UnicodeError):
            return runner_failure("runner_error", "Could not write the pytest workspace.")

        report_path = root / "report.json"
        evidence_path = root / "evidence.json"
        env = {
            key: value for key, value in os.environ.items()
            if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR"}
        }
        env.update(
            HOME=str(root), TMPDIR=str(root),
            PYTHONPATH=str(plugins),
            PYTHONIOENCODING="utf-8", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            AI_CODER_PYTEST_REPORT=str(report_path),
            AI_CODER_PYTEST_EVIDENCE=str(evidence_path),
            AI_CODER_APP_PYTHON_FILES=json.dumps([
                file.path for file in request.application.files if file.path.endswith(".py")
            ]),
        )
        stdout_path, stderr_path = root / "stdout.txt", root / "stderr.txt"
        try:
            with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                completed = subprocess.run(
                    [
                        target_python(), "-B", "-m", "pytest", "-q", "-c", str(config),
                        "--rootdir", str(project), "--confcutdir", str(project / "tests"),
                        "--import-mode=importlib", "-p", "no:cacheprovider",
                        *(arg for name in PLUGINS for arg in ("-p", name)),
                        *test_paths,
                    ],
                    cwd=project, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                    timeout=timeout, check=False,
                )
        except subprocess.TimeoutExpired:
            return runner_failure(
                "timeout", "pytest exceeded its execution deadline.",
                PartialTestRunReport(stdout=read_log(stdout_path), stderr=read_log(stderr_path)),
            )
        except OSError:
            return runner_failure("runner_error", "Could not launch pytest in the worker.")

        output = PartialTestRunReport(
            exit_code=completed.returncode, stdout=read_log(stdout_path), stderr=read_log(stderr_path),
        )
        try:
            payload = read_report(report_path)
            evidence = read_report(evidence_path)
            report = TestRunReport.model_validate(payload | output.model_dump(include={
                "exit_code", "stdout", "stderr",
            }))
        except (OSError, ValueError, TypeError):
            return runner_failure("runner_error", "pytest did not produce a usable report.", output)
        return classify(report, evidence)


def main() -> None:
    """Worker entry point: read one request from stdin, run pytest, print the response as JSON."""
    request = RunTestsRequest.model_validate_json(sys.stdin.buffer.read())
    response = RunTestsResponse(
        task_id=request.task_id, operation_id=request.operation_id,
        result=execute_pytest(request), usage=OperationUsage(complete=True, calls=[]),
    )
    print(response.model_dump_json())


if __name__ == "__main__":
    main()
