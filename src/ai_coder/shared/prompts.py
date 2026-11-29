# Peining Zhang, peiniz1@uci.edu
"""Shared scope and model prompts for minimal browser demos."""

DEMO_SCOPE = (
    "Build the smallest locally runnable browser demo of the requested application. "
    "Use Python, FastAPI, one HTML page, minimal CSS and vanilla JavaScript, and "
    "in-memory state with a small seeded dataset. Implement one core workflow "
    "from start to finish. Keep optional features out of the demo. Simulate "
    "external services using local state changes and state the assumptions. "
    "Data resets when the process restarts. Use app.py with create_app() and "
    "a module-level app, plus index.html. Start with uvicorn app:app. "
    "Include requirements.txt, a short README.md, and run_tests.py. "
    "Use pytest and HTTPX for at least 10 meaningful cases covering the core "
    "workflow, invalid inputs, and edge cases. The delivery gate is at least "
    "10 tests and a pass rate of at least 80%."
)

REQUIREMENTS_INSTRUCTIONS = (
    "Analyze the user description within this demo scope. Preserve the app name "
    "and select one essential business workflow with a visible browser interaction. "
    "For a delivery app, use browsing dishes, placing an order, and viewing its "
    "status as the core flow. Mention simulated payments or delivery only when "
    "needed by that flow. Return title, summary, explicit assumptions, and a "
    "small set of uniquely numbered REQ-001 requirements with testable acceptance "
    "criteria. Accept general software descriptions using these simplifications. "
    "Reject only explicit essential requirements incompatible with a local demo."
)

TOOL_INSTRUCTIONS = {
    "generate_code": (
        "Return a FileBundle containing the complete application files and "
        "requirement-to-file mappings. Keep business state local to each app "
        "instance so tests can start clean. The testing agent owns tests/."
    ),
    "generate_tests": (
        "Return a FileBundle containing only tests/ files and requirement mappings. "
        "Use create_app() to isolate test state. Cover at least 10 meaningful "
        "cases, including API behavior and the presence of the browser page. "
        "Keep collection independent of application-controlled settings."
    ),
    "repair_code": (
        "Return the full replacement application FileBundle. Fix only problems "
        "identified by the supplied failure report. Preserve the original test "
        "files and the core demo scope."
    ),
}


def build_tool_prompt(tool: str, request) -> str:
    """Build the shared prompt for a model-calling generation or testing tool."""
    payload = request.model_dump_json(exclude={"task_id", "operation_id"})
    return f"{DEMO_SCOPE}\n{TOOL_INSTRUCTIONS[tool]}\nRequest:\n{payload}"
