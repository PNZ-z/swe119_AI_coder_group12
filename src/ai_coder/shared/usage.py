# Peining Zhang, peiniz1@uci.edu
"""Operation usage collection shared by model clients and the MCP host."""

from uuid import UUID

from ai_coder.shared.schemas import MCPTrace, OperationContext, OperationUsage, UsageEntry


class UsageLedger:
    """Keep per-task records until the workflow persists them."""

    def __init__(self):
        """Create independent ledgers for each backend instance."""
        self.entries: dict[UUID, dict[UUID, UsageEntry]] = {}
        self.traces: dict[UUID, list[MCPTrace]] = {}

    def record(self, context: OperationContext, usage: OperationUsage) -> None:
        """Merge per-call records and repeated operation replies by call ID."""
        entries = self.entries.setdefault(context.task_id, {})
        if context.operation_id in entries:
            previous = entries[context.operation_id].usage
            calls = {call.call_id: call for call in previous.calls}
            calls.update({call.call_id: call for call in usage.calls})
            usage = OperationUsage(
                complete=previous.complete and usage.complete, calls=list(calls.values()),
            )
        entries[context.operation_id] = UsageEntry(**context.model_dump(), usage=usage)

    def missing(self, context: OperationContext) -> None:
        """Mark an operation whose model usage could not be obtained."""
        self.record(context, OperationUsage(complete=False, calls=[]))

    def snapshot(self, task_id: UUID) -> list[UsageEntry]:
        """Return the known records in operation order."""
        return list(self.entries.get(task_id, {}).values())

    def release(self, task_id: UUID) -> None:
        """Release in-memory data after the final snapshot is persisted."""
        self.entries.pop(task_id, None)
        self.traces.pop(task_id, None)


def aggregate_usage(entries: list[UsageEntry]) -> dict[str, dict[str, int]]:
    """Count each call ID once and sum provider-reported token totals."""
    totals = {}
    seen = set()
    for entry in entries:
        for call in entry.usage.calls:
            if call.call_id in seen:
                continue
            seen.add(call.call_id)
            model = totals.setdefault(call.model, {"numApiCalls": 0, "totalTokens": 0})
            model["numApiCalls"] += 1
            if call.total_tokens is not None:
                model["totalTokens"] += call.total_tokens
    return totals
