# Jerrick Aguilar, Student ID: 66335000 (testing MCP smoke check)
# Peining Zhang, peiniz1@uci.edu
"""Exercise a running testing service over Streamable HTTP."""

import argparse
import asyncio
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_coder.backend.mcp_client import MCPTesting
from ai_coder.dev.reference_services import TEST_CODE, application_bundle
from ai_coder.shared.schemas import FileBundle, OperationContext, Requirements
from ai_coder.shared.usage import UsageLedger


async def smoke(url: str, *, runner_only: bool = False) -> None:
    """Check generation and the runner's failure-to-pass transition."""
    testing = MCPTesting(url, UsageLedger())
    task_id = uuid4()
    requirements = Requirements.model_validate({
        "title": "Addition demo",
        "summary": "Add two integers on a web page.",
        "requirements": [{
            "id": "REQ-001",
            "description": "Show an addition form and add two integers.",
            "acceptance_criteria": [
                "GET / returns an HTML form",
                "GET /api/add?a=1&b=2 returns a JSON result of 3",
                "Invalid or missing integers return 422",
            ],
        }],
    })
    repaired = FileBundle.model_validate(application_bundle(repaired=True))
    if not runner_only:
        generated = await testing.generate_tests(OperationContext(task_id=task_id), requirements, repaired)
        if not any(mapping.requirement_id == "REQ-001" and mapping.paths for mapping in generated.mappings):
            raise RuntimeError("Generated suite did not map REQ-001 to a test file.")
        observed = await testing.run_tests(OperationContext(task_id=task_id), repaired, generated)
        if len(observed.case_ids) < 10:
            raise RuntimeError(f"Generated suite collected only {len(observed.case_ids)} cases.")
        print(f"Generated {len(observed.case_ids)} cases over MCP.")

    fixed = FileBundle.model_validate({
        "files": [{"path": "tests/test_app.py", "content": TEST_CODE}],
    })
    broken = FileBundle.model_validate(application_bundle(repaired=False))
    before = await testing.run_tests(OperationContext(task_id=task_id), broken, fixed)
    after = await testing.run_tests(OperationContext(task_id=task_id), repaired, fixed)
    if before.classification != "application_failure" or (before.passed, before.failed) != (6, 4):
        raise RuntimeError(f"Broken addition fixture returned {before.classification}.")
    if after.classification != "passed" or after.passed != 10 or before.case_ids != after.case_ids:
        raise RuntimeError("Repaired addition fixture did not pass the original ten cases.")
    print("Fixed suite went from 6/10 to 10/10.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8002/mcp")
    parser.add_argument("--runner-only", action="store_true", help="Run the fixed suite without calling Gemini.")
    args = parser.parse_args()
    asyncio.run(smoke(args.url, runner_only=args.runner_only))
