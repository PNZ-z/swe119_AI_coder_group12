# Nicole Ying, Student ID: 48093978
"""Smoke check for generate_tests: real Gemini tests for a real generated app.

Steps:
1. Load a project produced by scripts/smoke_generation.py (latest one by default).
2. Start the testing MCP service and call generate_tests through MCPTesting,
   the same client the backend host uses.
3. Copy the app and the generated tests into a fresh folder and run pytest there.
4. Print test count, pass rate, whether the 10-test / 80% gate is met, failing
   tests, and the per-model usage report.

It runs pytest locally rather than through the Docker runner, so it checks the
generated tests quickly during development. It executes model-generated code
on this machine, the same as running the generated project.

Run from the repository root:
    uv run python scripts/smoke_test_generation.py
    uv run python scripts/smoke_test_generation.py --project artifacts/smoke-generation/<time>/project
"""

import argparse
import asyncio
import json
import os
import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_generation import ROOT, SAMPLE_REQUIREMENTS, generation_service  # noqa: E402

from ai_coder.backend.mcp_client import MCPTesting  # noqa: E402
from ai_coder.shared.config import Settings  # noqa: E402
from ai_coder.shared.schemas import FileBundle, OperationContext, ProjectFile, Requirements  # noqa: E402
from ai_coder.shared.service_errors import ServiceError  # noqa: E402
from ai_coder.shared.usage import UsageLedger, aggregate_usage  # noqa: E402

DEFAULT_FACTORY = "ai_coder.testing.service:create_app"
SKIP_PARTS = {"__pycache__", "tests", ".pytest_cache"}


def latest_project() -> Path:
    """Return the newest artifacts/smoke-generation/<time>/project folder that has app.py."""
    candidates = sorted((ROOT / "artifacts" / "smoke-generation").glob("*/project/app.py"))
    if not candidates:
        raise SystemExit("No generated project found; run scripts/smoke_generation.py first.")
    return candidates[-1].parent


def load_application(project: Path) -> FileBundle:
    """Read the generated application files (text only, no tests or caches)."""
    files = []
    for path in sorted(project.rglob("*")):
        relative = path.relative_to(project)
        if path.is_file() and not SKIP_PARTS & set(relative.parts):
            files.append(ProjectFile(path=relative.as_posix(), content=path.read_text("utf-8")))
    return FileBundle(files=files)


async def run_pytest(workspace: Path, timeout: float = 90) -> dict:
    """Run pytest on tests/ in a subprocess and read the JUnit XML report.

    API keys are removed from the environment so generated code cannot read them.
    """
    report = workspace.parent / "junit.xml"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GEMINI")}
    env["PYTHONPATH"] = ""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider",
        f"--junitxml={report}", cwd=workspace, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        await process.communicate()
        return {"error": f"pytest timed out after {timeout} seconds"}
    output = stdout.decode("utf-8", "replace")
    if not report.exists():
        return {"exit_code": process.returncode, "error": "no report", "output_tail": output[-1500:]}

    failing = []
    counts = {"total": 0, "failed": 0, "errored": 0, "skipped": 0}
    for case in ET.parse(report).getroot().iter("testcase"):
        counts["total"] += 1
        for tag, key in (("failure", "failed"), ("error", "errored"), ("skipped", "skipped")):
            if case.find(tag) is not None:
                counts[key] += 1
                failing.append(f"{case.get('name')} ({key})")
                break
    counts["passed"] = counts["total"] - counts["failed"] - counts["errored"] - counts["skipped"]
    total = counts["total"]
    return {
        "exit_code": process.returncode, **counts,
        "pass_rate": round(counts["passed"] / total, 3) if total else 0.0,
        "gate_met": total >= 10 and counts["passed"] * 5 >= total * 4,
        "not_passing": failing,
        "output_tail": output[-1500:] if failing or process.returncode not in {0, 1} else None,
    }


async def run(args) -> int:
    """Generate tests for one project, run them, and print a summary."""
    settings = Settings.from_env()
    key = settings.gemini_api_key.get_secret_value()
    if args.factory == DEFAULT_FACTORY and (not settings.gemini_model or key in {"", "your_key_here"}):
        print("Set GEMINI_API_KEY and GEMINI_MODEL in .env first (copy .env.example to .env).")
        return 2

    project = Path(args.project).resolve() if args.project else latest_project()
    requirements = (
        Requirements.model_validate_json(Path(args.requirements).read_text("utf-8"))
        if args.requirements else SAMPLE_REQUIREMENTS
    )
    application = load_application(project)
    out_dir = ROOT / "artifacts" / "smoke-tests" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True)

    ledger = UsageLedger()
    context = OperationContext(task_id=uuid4())
    tests, error = None, None
    async with generation_service(args.factory, args.timeout, out_dir / "service.log") as url:
        client = MCPTesting(url, ledger, timeout=args.timeout + 15)
        try:
            tests = await client.generate_tests(context, requirements, application)
        except ServiceError as exc:
            error = str(exc)

    entries = ledger.snapshot(context.task_id)
    summary = {
        "status": "ok" if tests else "error",
        "error": error,
        "project": str(project),
        "usage": aggregate_usage(entries),
        "usage_complete": bool(entries) and all(e.usage.complete for e in entries),
        "output_dir": str(out_dir),
    }
    if tests:
        workspace = out_dir / "project"
        shutil.copytree(project, workspace, ignore=shutil.ignore_patterns(*SKIP_PARTS))
        for file in tests.files:
            destination = workspace / file.path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(file.content, encoding="utf-8")
        mapped = {m.requirement_id for m in tests.mappings}
        summary.update(
            test_files=[f.path for f in tests.files],
            untested_requirements=[r.id for r in requirements.requirements if r.id not in mapped],
            pytest=await run_pytest(workspace),
        )

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if tests and summary["pytest"].get("gate_met") else 1


def main() -> None:
    """Parse command-line options and exit with 0 when the 10-test / 80% gate is met."""
    parser = argparse.ArgumentParser(description="Smoke check generate_tests on a generated project.")
    parser.add_argument("--project", help="Generated project folder (default: latest smoke-generation run).")
    parser.add_argument("--requirements", help="Requirements JSON file (default: food delivery sample).")
    parser.add_argument("--timeout", type=float, default=180, help="Seconds allowed for Gemini calls.")
    parser.add_argument("--factory", default=DEFAULT_FACTORY, help="ASGI factory of the testing service.")
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()