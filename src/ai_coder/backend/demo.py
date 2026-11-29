# Peining Zhang, peiniz1@uci.edu
"""Deterministic fixtures for frontend development; no model or MCP calls."""

from ai_coder.shared.schemas import (
    FileBundle,
    OperationContext,
    ProjectFile,
    Requirement,
    RequirementMapping,
    Requirements,
    TestOutcome,
)


class DemoRequirements:
    """Return a fixed example rather than pretending to analyze the user input."""

    async def analyze(self, context: OperationContext, description: str) -> Requirements:
        """Expose the submitted text and label the fixture assumption."""
        return Requirements(
            title="Demo Web App", summary=description,
            assumptions=["Demo fixture only; the description has not been analyzed."],
            requirements=[Requirement(
                id="REQ-001", description="Show a demo greeting in a browser page.",
                acceptance_criteria=["GET / displays Demo only."],
            )],
        )


class DemoGeneration:
    """Provide sample files without generating or executing an application."""

    async def generate_code(
        self, context: OperationContext, requirements: Requirements,
    ) -> FileBundle:
        """Return one fixed Python file for preview."""
        return FileBundle(
            files=[ProjectFile(
                path="app.py",
                content=(
                    "from pathlib import Path\nfrom fastapi import FastAPI\n"
                    "from fastapi.responses import HTMLResponse\n\n"
                    "def create_app():\n"
                    "    app = FastAPI()\n"
                    "    @app.get('/', response_class=HTMLResponse)\n"
                    "    def home():\n"
                    "        return Path(__file__).with_name('index.html').read_text(encoding='utf-8')\n"
                    "    return app\n\napp = create_app()\n"
                ),
            ), ProjectFile(
                path="index.html", content="<!doctype html><html lang='en'><title>Demo</title><h1>Demo only</h1></html>",
            ), ProjectFile(
                path="requirements.txt", content="fastapi\nuvicorn\nhttpx\npytest\n",
            ), ProjectFile(
                path="README.md", content="# Demo Web App\n\nRun `uvicorn app:app --port 8090`. Test with `python run_tests.py`.\n",
            ), ProjectFile(
                path="run_tests.py",
                content="import subprocess\nimport sys\nsys.exit(subprocess.call([sys.executable, '-m', 'pytest', 'tests']))\n",
            )],
            mappings=[RequirementMapping(requirement_id="REQ-001", paths=["app.py", "index.html"])],
        )

    async def repair_code(
        self, context: OperationContext, requirements: Requirements,
        application: FileBundle, tests: FileBundle, outcome: TestOutcome,
    ) -> FileBundle:
        """Return a copy for exercising the orchestration interface."""
        return application.model_copy(deep=True)


class DemoTesting:
    """Return simulated results; this adapter never runs pytest or user code."""

    async def generate_tests(
        self, context: OperationContext, requirements: Requirements,
        application: FileBundle,
    ) -> FileBundle:
        """Return a preview fixture, not a requirement-complete test suite."""
        return FileBundle(
            files=[ProjectFile(
                path="tests/test_demo.py",
                content=("# Demo fixture; not executed by this backend.\n"
                         "import asyncio\nimport httpx\nfrom app import create_app\n\n"
                         "def test_demo():\n"
                         "    async def check():\n"
                         "        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url='http://demo') as client:\n"
                         "            response = await client.get('/')\n"
                         "            assert response.status_code == 200 and 'Demo only' in response.text\n"
                         "    asyncio.run(check())\n"),
            )],
            mappings=[RequirementMapping(
                requirement_id="REQ-001", paths=["tests/test_demo.py"],
            )],
        )

    async def run_tests(
        self, context: OperationContext, application: FileBundle, tests: FileBundle,
    ) -> TestOutcome:
        """Return a visibly simulated one-test result with no delivery claim."""
        return TestOutcome(
            passed=1, exit_code=0, simulated=True,
            stdout="DEMO: no tests were executed; this is a fixture result.",
        )
