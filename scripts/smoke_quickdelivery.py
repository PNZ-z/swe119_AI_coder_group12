# Peining Zhang, peiniz1@uci.edu
"""Submit QuickDelivery to the running host and collect its delivery artifacts."""

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID
from zipfile import is_zipfile

import httpx


DESCRIPTION = (
    "QuickDelivery is a Restaurants&Delivery software application that focuses on "
    "providing fast and efficient delivery services for users. It allows users to "
    "easily browse through a curated selection of popular dishes from local "
    "restaurants and place orders for delivery. Users can track the progress of "
    "their orders in real-time and benefit from seamless payment options."
)
TERMINAL = {"completed", "failed", "interrupted"}
EXPECTED_AGENTS = {"requirements", "generation", "testing"}


def write_json(path: Path, data) -> None:
    """Save a readable copy of a host response or acceptance summary."""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def error_text(exc: Exception) -> str:
    """Include the host's error detail when an HTTP request fails."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}: {exc.response.text[:400]}"
    return str(exc)


def download(client: httpx.Client, route: str, destination: Path) -> None:
    """Validate a download before saving it; leave ZIPs archived for inspection."""
    response = client.get(route).raise_for_status()
    if destination.suffix == ".json":
        write_json(destination, response.json())
    else:
        if not is_zipfile(BytesIO(response.content)):
            raise ValueError("Host did not return a ZIP archive")
        destination.write_bytes(response.content)


def run(client: httpx.Client, output_dir: Path, timeout: float, poll_interval: float) -> int:
    """Submit once, retain the latest task state, and evaluate terminal results."""
    submission = client.post("/tasks", json={"description": DESCRIPTION}).raise_for_status()
    task = submission.json()
    task_id = str(UUID(task["task_id"]))
    folder = output_dir / task_id
    folder.mkdir(parents=True, exist_ok=True)
    route = f"/tasks/{task_id}"
    deadline = monotonic() + timeout
    last_status = None
    poll_error = None

    while True:
        write_json(folder / "task.json", task)
        status = task["status"]
        if status != last_status:
            print(f"{task_id}: {status}", file=sys.stderr, flush=True)
            last_status = status
        if status in TERMINAL:
            break
        remaining = deadline - monotonic()
        if remaining <= 0:
            poll_error = f"Task did not finish within {timeout:g} seconds"
            break
        try:
            task = client.get(route, timeout=min(15.0, remaining)).raise_for_status().json()
        except (httpx.HTTPError, ValueError) as exc:
            poll_error = error_text(exc)
            break
        if task["status"] not in TERMINAL and task["status"] == status:
            sleep(min(poll_interval, max(0, deadline - monotonic())))

    result = task.get("result") or {}
    outcome = result.get("test_outcome")
    successful_agents = {
        call["agent"]
        for entry in result.get("usage_events", [])
        for call in entry["usage"]["calls"]
        if call["status"] == "succeeded"
    }
    artifacts = {"task": "task.json"}
    download_errors = {}
    if last_status in TERMINAL:
        downloads = {"usage": "usage.json"}
        if result.get("application"):
            downloads["project"] = "project.zip"
        for endpoint, filename in downloads.items():
            try:
                download(client, f"{route}/{endpoint}", folder / filename)
                artifacts[endpoint] = filename
            except (httpx.HTTPError, ValueError) as exc:
                download_errors[endpoint] = error_text(exc)

    missing_agents = sorted(EXPECTED_AGENTS - successful_agents)
    problems = []
    if last_status != "completed":
        problems.append(f"Task status is {last_status}")
    if task.get("mode") != "live" or missing_agents:
        problems.append("Live model activity is required for requirements, generation, and testing")
    if not outcome or not outcome.get("delivery_gate_met"):
        problems.append("The host did not report at least 10 actual tests and an 80% pass rate")
    if not result.get("usage_complete"):
        problems.append("The host reported incomplete model usage")
    if {"project", "usage"} - artifacts.keys():
        problems.append("The project ZIP or usage JSON is missing")

    summary = {
        "task_id": task_id,
        "mode": task.get("mode"),
        "status": last_status,
        "accepted": not problems and poll_error is None,
        "acceptance_issues": problems,
        "error": result.get("error"),
        "poll_error": poll_error,
        "repair_attempts": result.get("repair_attempts"),
        "test_outcome": outcome,
        "usage_complete": result.get("usage_complete"),
        "missing_live_agents": missing_agents,
        "output_dir": str(folder.resolve()),
        "artifacts": artifacts,
        "download_errors": download_errors,
    }
    write_json(folder / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if poll_error:
        return 2
    return 0 if summary["accepted"] else 1


def main() -> int:
    """Run the acceptance check against the already running Compose host."""
    parser = argparse.ArgumentParser(description="Verify and download a QuickDelivery delivery.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/quickdelivery"))
    parser.add_argument("--timeout", type=float, default=600, help="Maximum task polling time in seconds")
    parser.add_argument("--poll-interval", type=float, default=2, help="Seconds between polls")
    args = parser.parse_args()
    if not (0 < args.timeout < float("inf") and 0 < args.poll_interval < float("inf")):
        parser.error("--timeout and --poll-interval must be finite and positive")
    try:
        with httpx.Client(base_url=args.base_url, timeout=15, trust_env=False) as client:
            return run(client, args.output_dir, args.timeout, args.poll_interval)
    except (httpx.HTTPError, OSError, ValueError) as exc:
        print(f"QuickDelivery check failed: {error_text(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
