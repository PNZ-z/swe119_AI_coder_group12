# Peining Zhang, peiniz1@uci.edu
"""Minimal demo API: submit, poll, and inspect persisted task results."""

from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile
from fastapi.staticfiles import StaticFiles # Person 1

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from ai_coder.backend.demo import DemoGeneration, DemoRequirements, DemoTesting
from ai_coder.backend.storage import TaskStore
from ai_coder.backend.workflow import BusyError, Workflow
from ai_coder.backend.mcp_client import MCPGeneration, MCPTesting
from ai_coder.backend.requirements import RequirementsAgent
from ai_coder.shared.config import Settings
from ai_coder.shared.model_client import GeminiClient
from ai_coder.shared.schemas import TaskRecord, TaskResult, TaskSubmission, validate_file_tree
from ai_coder.shared.usage import UsageLedger, aggregate_usage


def validation_text(value: str) -> str:
    """Replace invalid Unicode in validation messages and field names."""
    return value.encode("utf-8", errors="replace").decode("utf-8")


class FrontendFiles(StaticFiles):
    """Serve the UI so browsers revalidate it and never run stale scripts."""

    async def get_response(self, path: str, scope) -> Response:
        """Add a revalidation header; ETags keep unchanged files cheap."""
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(artifacts_dir: Path | None = None, settings: Settings | None = None) -> FastAPI:
    """Build a demo, real MCP, or live Gemini host using injectable settings."""
    settings = settings or Settings()
    artifacts_dir = artifacts_dir or settings.artifacts_dir
    store = TaskStore(artifacts_dir)
    ledger = UsageLedger()
    workflow = Workflow(store, DemoRequirements(), DemoGeneration(), DemoTesting(), mode=settings.mode, ledger=ledger)
    model_client = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Recover task status before accepting new submissions."""
        nonlocal model_client
        if settings.mode != "demo":
            workflow.generation = MCPGeneration(settings.generation_url, ledger, settings.timeout_seconds)
            workflow.testing = MCPTesting(settings.testing_url, ledger, settings.timeout_seconds)
        if settings.mode == "live":
            model_client = GeminiClient(settings, ledger)
            workflow.requirements = RequirementsAgent(model_client)
        store.interrupt_unfinished()
        try:
            yield
        finally:
            if model_client is not None:
                await model_client.close()

    app = FastAPI(title="AI Coder Host", lifespan=lifespan)
    app.state.workflow = workflow

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
        """Preserve the error structure without echoing rejected values."""
        detail = [
            {
                "type": error["type"],
                "loc": [validation_text(part) if isinstance(part, str) else part
                        for part in error["loc"]],
                "msg": validation_text(error["msg"]),
            }
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": detail})

    def load_task(task_id: UUID) -> TaskRecord:
        """Translate missing task files into an HTTP resource error."""
        try:
            return store.load(task_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Make demo mode visible to developers and service checks."""
        return {"status": "ok", "mode": settings.mode}

    @app.post("/tasks", status_code=202, response_model=TaskRecord)
    async def submit_task(
        submission: TaskSubmission, background_tasks: BackgroundTasks,
    ) -> TaskRecord:
        """Persist a submission and schedule work after returning acceptance."""
        try:
            task = workflow.submit(submission)
        except BusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        background_tasks.add_task(workflow.run, task.task_id)
        return task

    @app.post("/tasks/upload", status_code=202, response_model=TaskRecord)
    async def upload_task(file: UploadFile, background_tasks: BackgroundTasks) -> TaskRecord:
        """Accept a UTF-8 requirements text file of at most 64 KiB."""
        try:
            if Path(file.filename or "").suffix.lower() not in {".txt", ".md"}:
                raise HTTPException(status_code=422, detail="Upload a .txt or .md file")
            content = await file.read(65_537)
            if len(content) > 65_536:
                raise HTTPException(status_code=413, detail="Upload limit is 64 KiB")
            submission = TaskSubmission(description=content.decode("utf-8-sig"))
        except (UnicodeError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail="Provide valid UTF-8 requirements within 20,000 characters") from exc
        finally:
            await file.close()
        return await submit_task(submission, background_tasks)

    @app.get("/tasks/{task_id}", response_model=TaskRecord)
    async def get_task(task_id: UUID) -> TaskRecord:
        """Return progress events and the current snapshot for polling."""
        return load_task(task_id)

    @app.get("/tasks/{task_id}/result", response_model=TaskResult)
    async def get_result(task_id: UUID) -> TaskResult:
        """Return final or interrupted output, including preserved partial files."""
        task = load_task(task_id)
        if not task.status.terminal:
            raise HTTPException(status_code=409, detail="Task has not finished")
        return task.result

    @app.get("/tasks/{task_id}/usage")
    async def download_usage(task_id: UUID) -> JSONResponse:
        """Export the required model-to-counts format from the persisted records."""
        result = await get_result(task_id)
        return JSONResponse(
            aggregate_usage(result.usage_events),
            headers={
                "Content-Disposition": f'attachment; filename="{task_id}-usage.json"',
                "X-Usage-Complete": str(result.usage_complete).lower(),
            },
        )

    @app.get("/tasks/{task_id}/project")
    async def download_project(task_id: UUID) -> Response:
        """Export available project files with their actual task result."""
        result = await get_result(task_id)
        if result.application is None:
            raise HTTPException(status_code=409, detail="No application files are available")
        files = result.application.files + (result.tests.files if result.tests else [])
        try:
            validate_file_tree(files)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail="Project files have conflicting paths") from exc
        buffer = BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            for file in files:
                archive.writestr("project/" + file.path, file.content)
            archive.writestr("task-result.json", result.model_dump_json(indent=2))
        return Response(
            content=buffer.getvalue(), media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{task_id}-project.zip"'},
        )
    # Serve the AI Coder frontend
    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"

    app.mount(
        "/",
        FrontendFiles(directory=frontend_dir, html=True),
        name="frontend"
    )

    return app


app = create_app(settings=Settings.from_env())
    