# Nicole Ying, Student ID: 48093978
# Peining Zhang, peiniz1@uci.edu
"""Generation agent: an MCP server that exposes generate_code and repair_code.

The host (backend/mcp_client.py) calls these tools over Streamable HTTP. Each tool
builds a prompt with the shared prompt module, asks Gemini for a FileBundle,
cleans the returned files, and replies with the model usage of that operation.

Run:
    uv run uvicorn ai_coder.generation.service:create_app --factory --app-dir src --port 8001
"""

import logging

from ai_coder.shared.config import Settings
from ai_coder.shared.mcp_contracts import FileResponse, ToolError
from ai_coder.shared.mcp_server import create_mcp_app
from ai_coder.shared.model_client import GeminiClient
from ai_coder.shared.prompts import build_tool_prompt
from ai_coder.shared.schemas import FileBundle, OperationContext, OperationUsage, ProjectFile
from ai_coder.shared.service_errors import ServiceError
from ai_coder.shared.usage import UsageLedger

logger = logging.getLogger(__name__)

# Files the model must produce itself; the service cannot invent application logic.
REQUIRED_MODEL_FILES = ("app.py", "index.html")

# Dependencies and test entry point for the supported Python 3.14 demo stack.
PROJECT_REQUIREMENTS = (
    "fastapi>=0.115,<1\n"
    "uvicorn>=0.30,<1\n"
    "pydantic>=2.12,<3\n"
    "httpx>=0.28,<1\n"
    "pytest>=8,<10\n"
)
PROJECT_RUN_TESTS = (
    "import subprocess\nimport sys\n\n"
    "# Run the generated pytest suite and exit with pytest's status code.\n"
    "sys.exit(subprocess.call([sys.executable, '-m', 'pytest', 'tests', '-q']))\n"
)


def default_readme(title: str) -> str:
    """Build a minimal README with install, run, and test instructions."""
    return (
        f"# {title}\n\n"
        "Install: `python -m pip install -r requirements.txt`\n\n"
        "Run: `uvicorn app:app --port 8090`, then open http://127.0.0.1:8090\n\n"
        "Test: `python run_tests.py`\n"
    )

def is_test_file(path: str) -> bool:
    """Return True for files the testing agent owns or that could change how pytest runs."""
    name = path.rsplit("/", 1)[-1]
    return (
        path.casefold().split("/")[0] == "tests"
        or (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or name in {"conftest.py", "pytest.ini"}
    )


def clean_bundle(bundle: FileBundle, title: str, previous: FileBundle | None = None) -> FileBundle:
    """Normalize model output into a complete application bundle.

    - For repair, start from the previous files so files the model omitted are kept.
    - Drop anything under tests/, because the testing agent owns that directory.
    - Require app.py with create_app and index.html.
    - Supply the dependency file and test entry point for the supported stack.
    - Keep only mappings that point to files that actually exist.
    Raises ValueError when the bundle cannot form a runnable project.
    """
    files = {f.path: f.content for f in previous.files} if previous else {}
    files.update({f.path: f.content for f in bundle.files})
    files = {p: c for p, c in files.items() if not is_test_file(p)}

    missing = [p for p in REQUIRED_MODEL_FILES if p not in files]
    if missing:
        raise ValueError(f"Generated project is missing {', '.join(missing)}")
    if "def create_app" not in files["app.py"]:
        raise ValueError("app.py must define create_app()")

    files["requirements.txt"] = PROJECT_REQUIREMENTS
    files["run_tests.py"] = PROJECT_RUN_TESTS
    files.setdefault("README.md", default_readme(title))

    mappings = [
        m.model_copy(update={"paths": [p for p in m.paths if p in files]})
        for m in bundle.mappings
    ]
    mappings = [m for m in mappings if m.paths] or (list(previous.mappings) if previous else [])
    return FileBundle(
        files=[ProjectFile(path=p, content=c) for p, c in files.items()],
        mappings=mappings,
    )


class GenerationAgent:
    """Implement the two generation tools on top of the shared Gemini client."""

    def __init__(self, model_client, ledger: UsageLedger):
        """Share one ledger with the model client so every Gemini call is recorded."""
        self.model_client = model_client
        self.ledger = ledger

    async def generate_code(self, request) -> FileResponse:
        """MCP tool: generate a full application from analyzed requirements."""
        return await self._run("generate_code", request)

    async def repair_code(self, request) -> FileResponse:
        """MCP tool: fix the application using the failing test report; tests stay unchanged."""
        return await self._run("repair_code", request, previous=request.application)

    async def _run(self, tool: str, request, previous: FileBundle | None = None) -> FileResponse:
        """Call Gemini once, clean the result, and wrap it in the MCP response envelope.

        Errors never escape as exceptions: they become a structured ToolError so the
        host keeps the task/operation IDs and the usage of any failed model call.
        """
        context = OperationContext(task_id=request.task_id, operation_id=request.operation_id)
        try:
            bundle = await self.model_client.generate(
                context, "generation", build_tool_prompt(tool, request), FileBundle,
            )
            data = clean_bundle(bundle, request.requirements.title, previous)
            result = {"status": "ok", "data": data}
        except ServiceError as exc:
            # Gemini API failure or output that does not match the FileBundle schema.
            result = {"status": "error", "error": exc.error}
        except ValueError as exc:
            # Model output parsed, but it is not a usable project (see clean_bundle).
            result = {"status": "error", "error": ToolError(
                code="model_error", message=f"Generated files are invalid: {exc}"[:400],
            )}
        except Exception:
            logger.exception("%s failed for task %s", tool, request.task_id)
            result = {"status": "error", "error": ToolError(
                code="internal_error", message=f"{tool} failed inside the generation service",
            )}
        return FileResponse.model_validate({
            "task_id": request.task_id, "operation_id": request.operation_id,
            "result": result, "usage": self._take_usage(context),
        })


    def _take_usage(self, context: OperationContext) -> OperationUsage:
        """Usage tracking: return and remove the calls the model client recorded.

        GeminiClient.generate writes one ModelCall (call ID, model, provider-reported
        total_tokens) into the ledger for every attempt, including failed ones. We send
        exactly those records back to the host, which sums them per model. If no model
        call happened, the honest report is an empty, complete list.
        """
        task_entries = self.ledger.entries.get(context.task_id, {})
        entry = task_entries.pop(context.operation_id, None)
        if not task_entries:
            self.ledger.entries.pop(context.task_id, None)
        return entry.usage if entry else OperationUsage(complete=True, calls=[])


def create_app(model_client=None):
    """Factory for `uvicorn --factory`; tests can inject a fake model client.

    Reads GEMINI_API_KEY / GEMINI_MODEL from .env. GeminiClient raises at startup
    when they are missing, so a misconfigured service fails fast.
    """
    if model_client is None:
        model_client = GeminiClient(Settings.from_env(), UsageLedger())
    agent = GenerationAgent(model_client, model_client.ledger)
    return create_mcp_app("AI Coder Generation", {
        "generate_code": agent.generate_code,
        "repair_code": agent.repair_code,
    })
