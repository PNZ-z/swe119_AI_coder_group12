# Peining Zhang, peiniz1@uci.edu
"""Shared scope and model prompts for minimal browser demos."""

from ai_coder.shared.target_stack import allowed_packages_text

# Built from target-requirements.txt so the prompt matches what tests run with.
STACK_RULES = (
    f"The only third-party packages installed are {allowed_packages_text()}; "
    "everything else must come from the Python standard library. "
    "Do not use fastapi Form, File, or UploadFile (they need python-multipart, "
    "which is not installed); accept JSON request bodies with Pydantic models. "
)

DEMO_SCOPE = (
    "Build the smallest locally runnable browser demo of the requested application. "
    "Use Python, FastAPI, one HTML page, minimal CSS and vanilla JavaScript, and "
    "in-memory state with a small seeded dataset. Implement the core workflow "
    "from start to finish, and give every feature the user explicitly names a "
    "visible place in the page. Simulate external services such as payment "
    "gateways with a visible mock UI and a local endpoint that only changes "
    "in-memory state, label them as simulated, and state the assumptions. "
    "Data resets when the process restarts. Use app.py with create_app() and "
    "a module-level app, plus index.html. Start with uvicorn app:app. "
    "Include a short README.md. The service supplies requirements.txt and run_tests.py. "
    + STACK_RULES +
    "Use pytest and HTTPX for at least 10 meaningful cases covering the core "
    "workflow, invalid inputs, and edge cases. The delivery gate is at least "
    "10 tests and a pass rate of at least 80%."
)

REQUIREMENTS_INSTRUCTIONS = (
    "Analyze the user description within this demo scope. Preserve the app name "
    "and select one essential business workflow with a visible browser interaction. "
    "Every capability the user explicitly names must become its own requirement; "
    "never reduce a named capability to an assumption. Use assumptions only to "
    "explain how a requirement is simulated. For payment, require a simulated "
    "payment section in the page that shows the amount, a payment method choice, "
    "and a Pay button labeled as simulated; the button calls a mock endpoint such "
    "as POST /api/orders/{id}/pay that only marks the order as paid in memory, "
    "with no real payment processing. For a delivery app, use browsing dishes, "
    "placing an order, simulated payment, and viewing its status as the core flow. "
    "Return title, summary, explicit assumptions, and a "
    "small set of uniquely numbered REQ-001 requirements with testable acceptance "
    "criteria. Accept general software descriptions using these simplifications. "
    "Reject only explicit essential requirements incompatible with a local demo."
)

TOOL_INSTRUCTIONS = {
    "generate_code": (
    "Role: you are the code generation agent. Implement every requirement and "
    "every acceptance criterion in the request; nothing may be left as a stub. "
    "Expose the workflow as a JSON API under /api and serve index.html at GET /. "
    "The page must call those endpoints with fetch() so the workflow works in a "
    "browser. Use the exact paths, status codes, and field names stated in the "
    "acceptance criteria. Validate input with Pydantic models or explicit checks: "
    "return 404 for unknown resources and 400 or 422 for invalid input. Create all "
    "state inside create_app() so each app instance starts from the same seed data. "
    "Do not use databases, network calls, environment variables, or "
    "files other than index.html, located with Path(__file__).with_name('index.html'). "
    "Add a comment with the requirement ID next to the code that implements it. "
    "README.md lists every endpoint with an example request and response, plus "
    "install, run, and test commands. Do not write requirements.txt or run_tests.py; "
    "the service supplies both. Do not write any files under tests/; the testing "
    "agent owns them. Return the complete files and a mapping from every requirement ID to "
    "the files that implement it."
    ),
    "generate_tests": (
        "Return a FileBundle containing only tests/ files and requirement mappings. "
        "Each file must contain complete, valid Python source. Include the def "
        "keyword on every fixture and test declaration. Use this fixture pattern "
        "to isolate application state:\n"
        "import pytest\n"
        "from fastapi.testclient import TestClient\n"
        "from app import create_app\n\n"
        "@pytest.fixture\n"
        "def client():\n"
        "    with TestClient(create_app()) as test_client:\n"
        "        yield test_client\n\n"
        "Write synchronous tests only: no async def tests and no pytest-asyncio; "
        "call the app through TestClient. "
        "Cover at least 10 meaningful "
        "cases, including API behavior and the presence of the browser page. "
        "Keep collection independent of application-controlled settings."
    ),
    "repair_code": (
        "Role: you are the code generation agent repairing your application. The tests "
        "are fixed and cannot change, so make the application satisfy them. Use the "
        "failure report to find the cause, fix only that, and keep all endpoints, "
        "behavior, and seed data the passing tests rely on. Keep every requirement "
        "implemented and keep the same runtime limits and allowed packages. If a test "
        "fails with ImportError or ModuleNotFoundError, remove that dependency. "
        "Return the full replacement "
        "application: every file, including unchanged ones, plus the requirement "
        "mappings. Do not return files under tests/."
    ),
}


def build_tool_prompt(tool: str, request) -> str:
    """Build the shared prompt for a model-calling generation or testing tool."""
    payload = request.model_dump_json(exclude={"task_id", "operation_id"})
    return f"{DEMO_SCOPE}\n{TOOL_INSTRUCTIONS[tool]}\nRequest:\n{payload}"
