from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable


class GateError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class OperationRecord:
    operation_id: str
    tool: str
    arguments: dict[str, Any]
    actor: str
    summary: str
    rollback: dict[str, Any]
    token_digest: str
    expires_at: float
    status: str = "previewed"
    result: Any = None
    audit: list[dict[str, Any]] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {
            "operation_id": self.operation_id,
            "tool": self.tool,
            "actor": self.actor,
            "summary": self.summary,
            "status": self.status,
            "rollback": self.rollback,
            "result": self.result,
        }


class ConfirmationGate:
    """A small, host-neutral write gate for a test-platform MCP server.

    The gate is intentionally independent of a specific platform and transport.
    An MCP adapter can expose these methods as preview, confirm, execute,
    rollback, and audit tools.
    """

    def __init__(
        self,
        secret: str,
        allowed_tools: set[str],
        read_only_tools: set[str],
        ttl_seconds: int = 900,
        clock: Callable[[], float] = time.time,
        token_factory: Callable[[], str] = secrets.token_urlsafe,
    ) -> None:
        if len(secret) < 16:
            raise ValueError("secret must contain at least 16 characters")
        if not read_only_tools.issubset(allowed_tools):
            raise ValueError("read_only_tools must be a subset of allowed_tools")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        self._secret = secret.encode()
        self._allowed_tools = set(allowed_tools)
        self._read_only_tools = set(read_only_tools)
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._token_factory = token_factory
        self._records: dict[str, OperationRecord] = {}
        self._consumed: set[str] = set()
        self._events: list[dict[str, Any]] = []

    def _canonical(self, value: Any) -> str:
        try:
            return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        except (TypeError, ValueError) as error:
            raise GateError("INVALID_ARGUMENTS", "arguments must be JSON-serializable") from error

    def _arguments_digest(self, arguments: dict[str, Any]) -> str:
        return hashlib.sha256(self._canonical(arguments).encode()).hexdigest()

    def _token_digest(self, token: str) -> str:
        return hmac.new(self._secret, token.encode(), hashlib.sha256).hexdigest()

    def _audit(self, event: str, record: OperationRecord, **detail: Any) -> None:
        item = {"event": event, "operation_id": record.operation_id, "tool": record.tool, **detail}
        record.audit.append(item)
        self._events.append(item)

    def _ensure_allowed(self, tool: str) -> None:
        if tool not in self._allowed_tools:
            raise GateError("TOOL_NOT_ALLOWED", f"tool is not allowlisted: {tool}")

    def read(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self._ensure_allowed(tool)
        if tool not in self._read_only_tools:
            raise GateError("PREVIEW_REQUIRED", "write tools require preview and confirmation")
        digest = self._arguments_digest(arguments)
        self._events.append({"event": "read", "tool": tool, "arguments_digest": digest})
        return {"allowed": True, "read_only": True, "tool": tool, "arguments_digest": digest}

    def preview(
        self,
        tool: str,
        arguments: dict[str, Any],
        summary: str,
        rollback: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        self._ensure_allowed(tool)
        if tool in self._read_only_tools:
            raise GateError("READ_ONLY_TOOL", "read-only tools do not require confirmation")
        if not summary.strip():
            raise GateError("SUMMARY_REQUIRED", "preview summary is required")
        if not actor.strip():
            raise GateError("ACTOR_REQUIRED", "actor is required")
        if not rollback:
            raise GateError("ROLLBACK_REQUIRED", "write operations require a rollback plan")

        token = self._token_factory()
        operation_id = f"op-{self._token_factory()}"
        expires_at = self._clock() + self._ttl_seconds
        record = OperationRecord(
            operation_id=operation_id,
            tool=tool,
            arguments=arguments,
            actor=actor,
            summary=summary,
            rollback=rollback,
            token_digest=self._token_digest(token),
            expires_at=expires_at,
        )
        self._records[operation_id] = record
        self._audit("previewed", record, arguments_digest=self._arguments_digest(arguments), expires_at=expires_at)
        return {
            "operation_id": operation_id,
            "tool": tool,
            "actor": actor,
            "arguments_digest": self._arguments_digest(arguments),
            "summary": summary,
            "rollback": rollback,
            "confirmation_token": token,
            "expires_at": expires_at,
            "status": record.status,
        }

    def confirm(
        self,
        operation_id: str,
        token: str,
        arguments: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        record = self._records.get(operation_id)
        if record is None:
            raise GateError("OPERATION_NOT_FOUND", "operation does not exist")
        if operation_id in self._consumed:
            raise GateError("ALREADY_CONSUMED", "confirmation token was already used")
        if record.status != "previewed":
            raise GateError("INVALID_STATE", f"operation is {record.status}")
        if self._clock() > record.expires_at:
            record.status = "expired"
            self._audit("expired", record)
            raise GateError("EXPIRED", "confirmation token expired")
        if actor != record.actor:
            raise GateError("ACTOR_MISMATCH", "actor does not match preview")
        if self._arguments_digest(arguments) != self._arguments_digest(record.arguments):
            raise GateError("ARGUMENT_MISMATCH", "confirmation arguments differ from preview")
        if not hmac.compare_digest(self._token_digest(token), record.token_digest):
            raise GateError("INVALID_TOKEN", "confirmation token is invalid")

        self._consumed.add(operation_id)
        record.status = "confirmed"
        self._audit("confirmed", record)
        return record.public()

    def execute(self, operation_id: str, result: Any) -> dict[str, Any]:
        record = self._records.get(operation_id)
        if record is None:
            raise GateError("OPERATION_NOT_FOUND", "operation does not exist")
        if record.status != "confirmed":
            raise GateError("INVALID_STATE", f"operation is {record.status}")
        record.status = "executed"
        record.result = result
        self._audit("executed", record)
        return record.public()

    def rollback(self, operation_id: str) -> dict[str, Any]:
        record = self._records.get(operation_id)
        if record is None:
            raise GateError("OPERATION_NOT_FOUND", "operation does not exist")
        if record.status != "executed":
            raise GateError("ROLLBACK_NOT_AVAILABLE", f"operation is {record.status}")
        record.status = "rolled_back"
        self._audit("rolled_back", record)
        return record.public()

    def audit_events(self) -> list[dict[str, Any]]:
        return [dict(event) for event in self._events]
