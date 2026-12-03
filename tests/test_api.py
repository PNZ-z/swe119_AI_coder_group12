# Peining Zhang, peiniz1@uci.edu
"""Exercise the frontend API and persistence without keys or external services."""

from contextlib import asynccontextmanager
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest

from ai_coder.backend.api import create_app
from ai_coder.backend.storage import TaskStore
from ai_coder.shared.schemas import TaskRecord, TaskSubmission


@asynccontextmanager
async def api_client(app):
    """Run application lifespan explicitly with an in-process HTTP transport."""
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
        ) as client:
            yield client


async def test_submit_poll_result_and_reload(tmp_path):
    """A fresh app must serve a previous demo result from disk."""
    async with api_client(create_app(tmp_path)) as client:
        assert (await client.get("/health")).json() == {"status": "ok", "mode": "demo"}
        response = await client.post("/tasks", json={"description": "Build a calculator CLI"})
        assert response.status_code == 202
        accepted = response.json()
        assert accepted["status"] == "analyzing"
        assert accepted["mode"] == "demo"
        task_id = accepted["task_id"]
        task = (await client.get(f"/tasks/{task_id}")).json()
        assert task["status"] == "completed"
        assert any(event["transport"] == "demo" for event in task["events"])
        result = (await client.get(f"/tasks/{task_id}/result")).json()
        assert result["test_outcome"]["simulated"] is True
        assert result["test_outcome"]["delivery_gate_met"] is False
        assert result["usage_complete"] is False
    async with api_client(create_app(tmp_path)) as restarted:
        assert (await restarted.get(f"/tasks/{task_id}/result")).json() == result


@pytest.mark.parametrize("description", ["", " \n", "x" * 20_001])
async def test_invalid_submission_does_not_block_next_task(tmp_path, description):
    """Request validation must happen before claiming the active task slot."""
    async with api_client(create_app(tmp_path)) as client:
        assert (await client.post("/tasks", json={"description": description})).status_code == 422
        assert (await client.post("/tasks", json={"description": "Valid CLI"})).status_code == 202


@pytest.mark.parametrize("body", [
    b'{"description": NaN}',
    b'{"description": 1e400}',
    br'{"description": "\ud800"}',
    br'{"description": "CLI", "\ud800": true}',
])
async def test_invalid_json_values_return_422(tmp_path, body):
    """Invalid JSON values and field names must not break the error response."""
    async with api_client(create_app(tmp_path)) as client:
        response = await client.post(
            "/tasks", content=body, headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        errors = response.json()["detail"]
        assert errors
        assert all({"type", "loc", "msg"} == error.keys() for error in errors)


@pytest.mark.parametrize("content", [b"{broken", b'{"obsolete": true}', b"\xff"])
async def test_startup_recovers_healthy_tasks_with_unreadable_snapshot(tmp_path, caplog, content):
    """A damaged snapshot remains intact while startup recovers other tasks."""
    damaged = tmp_path / str(uuid4()) / "task.json"
    damaged.parent.mkdir()
    damaged.write_bytes(content)
    task = TaskRecord(description="Unfinished CLI")
    TaskStore(tmp_path).save(task)

    async with api_client(create_app(tmp_path)) as client:
        assert (await client.get("/health")).status_code == 200
        status = await client.get(f"/tasks/{task.task_id}")
        assert status.json()["status"] == "interrupted"
        assert (await client.get(f"/tasks/{task.task_id}/result")).status_code == 200

    assert str(damaged) in caplog.text
    assert damaged.read_bytes() == content


async def test_missing_and_malformed_task_ids(tmp_path):
    """Distinguish unknown tasks from invalid identifiers."""
    async with api_client(create_app(tmp_path)) as client:
        assert (await client.get(f"/tasks/{uuid4()}")).status_code == 404
        assert (await client.get("/tasks/not-a-uuid")).status_code == 422


async def test_frontend_assets_require_revalidation(tmp_path):
    """Browsers must not keep running an outdated UI script after an update."""
    async with api_client(create_app(tmp_path)) as client:
        for path in ("/", "/script.js", "/style.css"):
            response = await client.get(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-cache"
            assert response.headers["etag"]


async def test_busy_and_pending_results(tmp_path):
    """Return explicit conflicts while an accepted task occupies the slot."""
    app = create_app(tmp_path)
    async with api_client(app) as client:
        task = app.state.workflow.submit(TaskSubmission(description="Reserved task"))
        assert (await client.post("/tasks", json={"description": "Another CLI"})).status_code == 409
        assert (await client.get(f"/tasks/{task.task_id}/result")).status_code == 409


async def test_upload_and_downloads(tmp_path):
    """A UTF-8 upload produces downloadable project files and accurate demo usage."""
    async with api_client(create_app(tmp_path)) as client:
        response = await client.post("/tasks/upload", files={
            "file": ("requirements.md", "Build a CLI", "text/markdown"),
        })
        assert response.status_code == 202
        task_id = response.json()["task_id"]
        usage = await client.get(f"/tasks/{task_id}/usage")
        assert usage.json() == {}
        assert usage.headers["x-usage-complete"] == "false"
        archive = await client.get(f"/tasks/{task_id}/project")
        assert archive.status_code == 200
        with ZipFile(BytesIO(archive.content)) as project:
            assert "project/app.py" in project.namelist()
            assert "project/index.html" in project.namelist()
            assert "project/tests/test_demo.py" in project.namelist()
            assert "task-result.json" in project.namelist()


@pytest.mark.parametrize("filename,body,status", [
    ("requirements.exe", b"text", 422),
    ("requirements.txt", b"\xff", 422),
    ("requirements.md", b"x" * 65_537, 413),
    ("requirements.txt", b"   ", 422),
])
async def test_upload_validation(tmp_path, filename, body, status):
    """Reject unsupported, oversized, undecodable, and empty requirement files."""
    async with api_client(create_app(tmp_path)) as client:
        response = await client.post("/tasks/upload", files={"file": (filename, body)})
        assert response.status_code == status
