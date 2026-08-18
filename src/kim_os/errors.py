"""Stable runtime exceptions and failure normalization helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class KimOSError(Exception):
    """Base class for expected KIM OS runtime failures."""


class ImmutableRecordError(KimOSError):
    pass


class LedgerIntegrityError(KimOSError):
    pass


class RecordIntegrityError(KimOSError):
    pass


class InvalidTransitionError(KimOSError):
    pass


class WorkspaceBoundaryError(KimOSError):
    pass


class ExistingProjectError(WorkspaceBoundaryError):
    pass


class CheckpointValidationError(KimOSError):
    pass


class MemoryElevationDisabled(KimOSError):
    pass


class EngineInvocationError(KimOSError):
    pass


@dataclass(frozen=True)
class NormalizedFailure:
    failure_id: str
    failure_class: str
    failure_code: str
    retryability: str
    source_error_reference: str
    affected_artifacts: tuple[str, ...]
    safe_state: str
    occurred_at: str
    adapter_id: str
    adapter_version: str
    engine_identity: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "failure-id": self.failure_id,
            "failure-class": self.failure_class,
            "failure-code": self.failure_code,
            "retryability": self.retryability,
            "source-error-reference": self.source_error_reference,
            "affected-artifacts": list(self.affected_artifacts),
            "safe-state": self.safe_state,
            "occurred-at": self.occurred_at,
            "adapter-id": self.adapter_id,
            "adapter-version": self.adapter_version,
            "engine-identity": self.engine_identity,
        }
