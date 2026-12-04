# Jerrick Aguilar, Student ID: 66335000 (isolated pytest launcher)
"""Launch pytest outside the testing service's process and environment."""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import PurePosixPath
from uuid import uuid4

from ai_coder.shared.mcp_contracts import (
    RunTestsData, RunTestsRequest, RunTestsResponse, ToolError, ToolFailure, ToolSuccess,
)
from ai_coder.shared.schemas import PartialTestRunReport

logger = logging.getLogger(__name__)

type RunResult = ToolSuccess[RunTestsData] | ToolFailure
type TestRunner = Callable[[RunTestsRequest], Awaitable[RunResult]]

WORKER_TIMEOUT = 20
CONTAINER_TIMEOUT = WORKER_TIMEOUT + 10
LOG_LIMIT = 32_768
MAX_WORKER_OUTPUT = 1_048_576


def is_test_module(path: str) -> bool:
    """True for pytest test modules (test_*.py or *_test.py), by filename alone."""
    name = PurePosixPath(path).name
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def runner_failure(code, message, report=None) -> ToolFailure:
    """Wrap a runner error code, message and optional partial report in a ToolFailure."""
    return ToolFailure(status="error", error=ToolError(code=code, message=message, report=report))


def decode_log(data: bytes) -> str:
    """Decode captured bytes to text, truncating past LOG_LIMIT with a visible marker."""
    suffix = "\n[output truncated]" if len(data) > LOG_LIMIT else ""
    return data[:LOG_LIMIT].decode("utf-8", errors="replace") + suffix


async def capture(stream, limit: int, chunks: bytearray) -> None:
    """Drain the stream even after its retained output reaches the limit."""
    while data := await stream.read(16_384):
        remaining = limit + 1 - len(chunks)
        if remaining > 0:
            chunks.extend(data[:remaining])


async def send_request(stream, request: RunTestsRequest) -> None:
    """Send the request as JSON to the worker's stdin, then close it; ignore a dead pipe."""
    try:
        stream.write(request.model_dump_json().encode("utf-8"))
        await stream.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        stream.close()


async def remove_container(name: str) -> None:
    """Stop an interrupted job and reap its Docker CLI process."""
    try:
        process = await asyncio.create_subprocess_exec(
            "docker", "rm", "--force", name,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            process.kill()
            await process.wait()
            logger.warning("Docker cleanup timed out for %s", name)
    except OSError:
        logger.exception("Could not invoke Docker cleanup for %s", name)


async def run_in_container(request: RunTestsRequest) -> RunResult:
    """Run a single request in a disposable worker with preinstalled dependencies."""
    name = f"ai-coder-pytest-{uuid4().hex}"
    image = os.getenv("AI_CODER_TEST_RUNNER_IMAGE", "ai-coder-test-runner:local")
    try:
        process = await asyncio.create_subprocess_exec(
            "docker", "run", "--rm", "--init", "--interactive", "--pull=never",
            "--name", name, "--network=none", "--read-only", "--user=65534:65534",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=32",
            "--cpus=1", "--memory=512m", "--log-driver=none",
            "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777",
            "--env", "PYTHONPATH=/app/src", "--env", "HOME=/tmp",
            image, "python", "-B", "-m", "ai_coder.testing.worker",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        return runner_failure("runner_error", "Could not start the Docker test worker.")

    stdout, stderr = bytearray(), bytearray()
    try:
        async with asyncio.timeout(CONTAINER_TIMEOUT):
            async with asyncio.TaskGroup() as jobs:
                jobs.create_task(send_request(process.stdin, request))
                jobs.create_task(capture(process.stdout, MAX_WORKER_OUTPUT, stdout))
                jobs.create_task(capture(process.stderr, LOG_LIMIT, stderr))
                jobs.create_task(process.wait())
    except (TimeoutError, asyncio.CancelledError, ExceptionGroup) as exc:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        await remove_container(name)
        await asyncio.gather(
            process.wait(), capture(process.stdout, MAX_WORKER_OUTPUT, stdout),
            capture(process.stderr, LOG_LIMIT, stderr),
        )
        if isinstance(exc, asyncio.CancelledError):
            raise
        return runner_failure(
            "timeout" if isinstance(exc, TimeoutError) else "runner_error",
            "The Docker test worker did not finish.",
            PartialTestRunReport(stderr=decode_log(stderr)),
        )

    if process.returncode != 0 or len(stdout) > MAX_WORKER_OUTPUT:
        return runner_failure(
            "runner_error", "The Docker worker exited without a usable report.",
            PartialTestRunReport(stderr=decode_log(stderr)),
        )
    try:
        response = RunTestsResponse.model_validate_json(bytes(stdout))
    except ValueError:
        return runner_failure("runner_error", "The Docker worker returned an invalid report.")
    if (response.task_id, response.operation_id) != (request.task_id, request.operation_id):
        return runner_failure("runner_error", "The Docker worker returned unexpected operation IDs.")
    return response.result
