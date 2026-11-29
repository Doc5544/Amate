"""Typed, validated inter-agent message contract (stdlib only)."""
from __future__ import annotations
import json, uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any

AGENTS = {"market_intel", "strategy", "validation", "risk", "execution", "learning", "orchestrator"}
STATUSES = {"pending", "claimed", "completed", "failed", "expired", "dead_letter"}
SCHEMA_VERSION = 1


class MessageError(ValueError):
    pass


@dataclass
class Message:
    source_agent: str
    destination_agent: str
    task_id: str
    payload: dict[str, Any]
    expires_at_utc: str | None = None
    strategy_id: str | None = None
    strategy_version: str | None = None
    proposal_id: str | None = None
    status: str = "pending"
    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    schema_version: int = SCHEMA_VERSION

    def validate(self) -> "Message":
        if self.source_agent not in AGENTS or self.destination_agent not in AGENTS:
            raise MessageError("unknown agent")
        if self.status not in STATUSES:
            raise MessageError("unknown status")
        if not self.task_id:
            raise MessageError("task_id required")
        if not isinstance(self.payload, dict):
            raise MessageError("payload must be an object")
        for ts in (self.created_at_utc, self.expires_at_utc):
            if ts is None:
                continue
            try:
                parsed = datetime.fromisoformat(ts)
            except (TypeError, ValueError) as e:
                raise MessageError(f"invalid timestamp: {ts!r}") from e
            if parsed.tzinfo is None:
                raise MessageError("timestamps must be timezone-aware UTC")
        if self.destination_agent == "execution" and self.source_agent != "risk":
            raise MessageError("execution accepts orders only from the risk agent")
        return self

    def to_json(self) -> str:
        try:
            return json.dumps(asdict(self.validate()), sort_keys=True)
        except (TypeError, ValueError) as e:
            raise MessageError(f"message is not JSON-serialisable: {e}") from e

    @staticmethod
    def from_json(s: str) -> "Message":
        try:
            data = json.loads(s)
        except (TypeError, ValueError) as e:
            raise MessageError(f"invalid JSON: {e}") from e
        if not isinstance(data, dict):
            raise MessageError("message must be a JSON object")
        try:
            return Message(**data).validate()
        except TypeError as e:
            raise MessageError(f"malformed message: {e}") from e
