"""Domain error hierarchy for MemCanvas.

Errors carry structured codes and details so both Agent tools and future HTTP APIs
can return machine-readable diagnostics without string parsing.
"""

from __future__ import annotations

from typing import Any


class MemCanvasError(Exception):
    """Base error for all MemCanvas domain and engine failures."""

    code: str = "MEMCANVAS_ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


class NotFoundError(MemCanvasError):
    code = "NOT_FOUND"


class ConflictError(MemCanvasError):
    code = "CONFLICT"


class RevisionConflictError(MemCanvasError):
    code = "REVISION_CONFLICT"

    def __init__(self, canvas_id: str, expected_rev: int, actual_rev: int) -> None:
        super().__init__(
            f"Revision conflict on canvas '{canvas_id}': "
            f"expected {expected_rev}, actual {actual_rev}",
            details={
                "canvas_id": canvas_id,
                "expected_rev": expected_rev,
                "actual_rev": actual_rev,
            },
        )
        self.canvas_id = canvas_id
        self.expected_rev = expected_rev
        self.actual_rev = actual_rev


class PermissionDeniedError(MemCanvasError):
    code = "PERMISSION_DENIED"

    def __init__(
        self,
        agent_id: str | None = None,
        canvas_id: str | None = None,
        required_role: str | None = None,
        *,
        message: str | None = None,
    ) -> None:
        if message is not None:
            super().__init__(message)
            return
        if agent_id is None or canvas_id is None or required_role is None:
            raise TypeError("Provide a message or an agent_id, canvas_id, and required_role")
        super().__init__(
            f"Agent '{agent_id}' lacks '{required_role}' permission on canvas '{canvas_id}'",
            details={
                "agent_id": agent_id,
                "canvas_id": canvas_id,
                "required_role": required_role,
            },
        )


class ContainmentCycleError(MemCanvasError):
    code = "CONTAINMENT_CYCLE"

    def __init__(self, cycle_path: list[str]) -> None:
        super().__init__(
            f"Importing capsule would introduce a containment cycle: {' -> '.join(cycle_path)}",
            details={"cycle_path": cycle_path},
        )
        self.cycle_path = cycle_path


class InvalidReferenceError(MemCanvasError):
    code = "INVALID_REFERENCE"


class SnapshotInUseError(MemCanvasError):
    code = "SNAPSHOT_IN_USE"


class ContractValidationError(MemCanvasError):
    code = "CONTRACT_VALIDATION_ERROR"


class RunConflictError(MemCanvasError):
    code = "RUN_CONFLICT"
