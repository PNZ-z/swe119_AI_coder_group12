# Peining Zhang, peiniz1@uci.edu
"""Local task snapshots for a single backend process."""

import logging
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from ai_coder.shared.schemas import TaskEvent, TaskRecord, TaskStatus

logger = logging.getLogger(__name__)


class TaskStore:
    """Persist each task as artifacts/<task_id>/task.json."""

    def __init__(self, root: Path):
        """Keep the storage location injectable for tests and local development."""
        self.root = root

    def save(self, task: TaskRecord) -> None:
        """Replace snapshots atomically so polling cannot read a partial write."""
        folder = self.root / str(task.task_id)
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / "task.json.tmp"
        # Computed result fields are reconstructed on load, not accepted as input.
        temporary.write_text(
            task.model_dump_json(indent=2, exclude_computed_fields=True),
            encoding="utf-8",
        )
        temporary.replace(folder / "task.json")

    def load(self, task_id: UUID) -> TaskRecord:
        """Read a UUID-addressed task or propagate FileNotFoundError."""
        path = self.root / str(task_id) / "task.json"
        return TaskRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def interrupt_unfinished(self) -> None:
        """Mark work left by a previous process interrupted instead of resuming it."""
        for path in self.root.glob("*/task.json"):
            try:
                task = TaskRecord.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValidationError):
                logger.warning("Skipping unreadable task snapshot: %s", path)
                continue
            if not task.status.terminal:
                task.status = TaskStatus.INTERRUPTED
                task.result.error = "Backend restarted before this task finished."
                task.events.append(TaskEvent(
                    sequence=len(task.events) + 1, stage=task.status,
                    message=task.result.error,
                ))
                self.save(task)
