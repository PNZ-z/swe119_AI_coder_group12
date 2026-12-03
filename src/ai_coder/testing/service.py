# Nicole Ying, Student ID: 48093978 (service skeleton and generate_tests)
# Jerrick Aguilar, Student ID: 66335000 (MCP test execution)
# Peining Zhang, peiniz1@uci.edu
"""Testing agent: an MCP server that exposes generate_tests and run_tests.

generate_tests asks Gemini for a pytest suite for the generated application,
checks that the suite is usable (syntax, location, at least spec.min_tests cases),
and retries once with feedback when it is not.

run_tests executes the fixed suite in a disposable worker.

Run:
    uv run uvicorn ai_coder.testing.service:create_app --factory --app-dir src --port 8002
"""

import ast
import logging

from ai_coder.shared.config import Settings
from ai_coder.shared.mcp_contracts import FileResponse, RunTestsRequest, RunTestsResponse, ToolError
from ai_coder.shared.mcp_server import create_mcp_app
from ai_coder.shared.model_client import GeminiClient
from ai_coder.shared.prompts import build_tool_prompt
from ai_coder.shared.schemas import FileBundle, OperationContext, OperationUsage, ProjectFile
from ai_coder.shared.service_errors import ServiceError
from ai_coder.shared.target_stack import check_imports, local_module_names
from ai_coder.shared.usage import UsageLedger
from ai_coder.testing.runner import TestRunner, run_in_container

logger = logging.getLogger(__name__)

# One normal attempt plus one retry when the suite is unusable (too few tests, bad syntax).
MAX_ATTEMPTS = 2


def is_parametrize(decorator: ast.expr) -> bool:
    """Return True for @pytest.mark.parametrize(...) or @mark.parametrize(...)."""
    return (
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "parametrize"
    )


def cases_for_function(function: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """Estimate how many pytest cases one test function produces.

    Each @parametrize decorator whose argument list is a literal list/tuple
    multiplies the count by its length; anything we cannot read counts as 1.
    """
    count = 1
    for decorator in function.decorator_list:
        if is_parametrize(decorator) and len(decorator.args) >= 2:
            values = decorator.args[1]
            if isinstance(values, (ast.List, ast.Tuple)) and values.elts:
                count *= len(values.elts)
    return count


def count_test_cases(source: str) -> int:
    """Count test cases in one file: top-level test_* functions and test_* methods of Test* classes.

    Raises SyntaxError when the file is not valid Python.
    """
    total = 0
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            total += cases_for_function(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            total += sum(
                cases_for_function(item) for item in node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name.startswith("test")
            )
    return total


def async_test_names(source: str) -> list[str]:
    """Names of `async def test_*` functions and methods; the clean stack has no async plugin."""
    return [
        node.name for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("test")
    ]


def clean_tests(
    bundle: FileBundle, min_tests: int, application: FileBundle | None = None,
) -> FileBundle:
    """Normalize the model's suite into a usable fixed test bundle.

    - Keep only Python files under tests/ (the application owns everything else).
    - Every file must parse; the suite must import the app and reach min_tests cases.
    - Tests are synchronous and import only the pinned stack, the standard library,
      the application's modules, and the suite itself.
    - Keep only mappings that point to kept test files.
    Raises ValueError with a short reason that is also fed back to Gemini on retry.
    """
    files = {
        f.path: f.content for f in bundle.files
        if f.path.startswith("tests/") and f.path.endswith(".py")
    }
    if not files:
        raise ValueError("No Python test files under tests/ were returned")

    total = 0
    for path, content in files.items():
        try:
            total += count_test_cases(content)
        except SyntaxError as exc:
            raise ValueError(f"{path} has a syntax error on line {exc.lineno}: {exc.msg}") from exc
    if total < min_tests:
        raise ValueError(f"Only {total} test cases were found; at least {min_tests} are required")
    if not any("from app import" in content or "import app" in content for content in files.values()):
        raise ValueError("Tests must import the application with `from app import create_app`")
    for path, content in files.items():
        if names := async_test_names(content):
            raise ValueError(
                f"{path} defines async tests ({', '.join(names[:3])}); write synchronous tests "
                "with fastapi.testclient.TestClient"
            )
    app_paths = [f.path for f in application.files] if application else ["app.py"]
    check_imports(files, local_module_names(app_paths) | local_module_names(files))

    mappings = [
        m.model_copy(update={"paths": [p for p in m.paths if p in files]})
        for m in bundle.mappings
    ]
    return FileBundle(
        files=[ProjectFile(path=p, content=c) for p, c in files.items()],
        mappings=[m for m in mappings if m.paths],
    )


class TestingAgent:
    """Generate tests with Gemini and execute them in an isolated worker."""

    __test__ = False  # tell pytest this class is not a test class

    def __init__(self, model_client, ledger: UsageLedger, runner: TestRunner = run_in_container):
        """Use the shared model ledger and the configured pytest runner."""
        self.model_client = model_client
        self.ledger = ledger
        self.runner = runner

    async def generate_tests(self, request) -> FileResponse:
        """MCP tool: generate the fixed pytest suite for the supplied application.

        Up to MAX_ATTEMPTS Gemini calls are made in the same operation; every call,
        including the rejected one, is reported in usage.
        """
        context = OperationContext(task_id=request.task_id, operation_id=request.operation_id)
        prompt = build_tool_prompt("generate_tests", request)
        feedback = ""
        result = None
        try:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                bundle = await self.model_client.generate(
                    context, "testing", prompt + feedback, FileBundle,
                )
                try:
                    data = clean_tests(bundle, request.spec.min_tests, request.application)
                    result = {"status": "ok", "data": data}
                    break
                except ValueError as exc:
                    logger.warning("generate_tests attempt %d rejected: %s", attempt, exc)
                    feedback = f"\nYour previous answer was rejected: {exc}."
                    syntax_error = exc.__cause__
                    if isinstance(syntax_error, SyntaxError) and syntax_error.text:
                        rejected_line = syntax_error.text.rstrip()[:160]
                        feedback += f"\nThe rejected Python line was {rejected_line!r}."
                    feedback += "\nReturn a corrected, complete test suite."
                    result = {"status": "error", "error": ToolError(
                        code="model_error", message=f"Generated tests are invalid: {exc}"[:400],
                    )}
        except ServiceError as exc:
            # Gemini API failure or output that does not match the FileBundle schema.
            result = {"status": "error", "error": exc.error}
        except Exception:
            logger.exception("generate_tests failed for task %s", request.task_id)
            result = {"status": "error", "error": ToolError(
                code="internal_error", message="generate_tests failed inside the testing service",
            )}
        return FileResponse.model_validate({
            "task_id": request.task_id, "operation_id": request.operation_id,
            "result": result, "usage": self._take_usage(context),
        })

    async def run_tests(self, request: RunTestsRequest) -> RunTestsResponse:
        """Run fixed tests against one application revision without a model call."""
        return RunTestsResponse(
            task_id=request.task_id,
            operation_id=request.operation_id,
            result=await self.runner(request),
            usage=OperationUsage(complete=True, calls=[]),
        )

    def _take_usage(self, context: OperationContext) -> OperationUsage:
        """Usage tracking: return and remove the calls the model client recorded.

        GeminiClient.generate writes one ModelCall (call ID, model, provider-reported
        total_tokens) for every attempt, including failed ones, so a retry shows up
        as a second call. If no model call happened, the report is empty and complete.
        """
        task_entries = self.ledger.entries.get(context.task_id, {})
        entry = task_entries.pop(context.operation_id, None)
        if not task_entries:
            self.ledger.entries.pop(context.task_id, None)
        return entry.usage if entry else OperationUsage(complete=True, calls=[])


def create_app(model_client=None, *, runner: TestRunner = run_in_container):
    """Factory for `uvicorn --factory`; tests can inject a fake model client.

    Reads GEMINI_API_KEY / GEMINI_MODEL from .env and fails fast when they are missing.
    """
    if model_client is None:
        model_client = GeminiClient(Settings.from_env(), UsageLedger())
    agent = TestingAgent(model_client, model_client.ledger, runner)
    return create_mcp_app("AI Coder Testing", {
        "generate_tests": agent.generate_tests,
        "run_tests": agent.run_tests,
    })
