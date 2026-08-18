"""Engine-independent adapter contract for the experimental runtime."""

from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EngineCapability:
    engine_id: str
    display_name: str
    status: str
    implementation_status: str
    client_version: str
    executable: str | None
    supported_roles: tuple[str, ...]
    details: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "engine-id": self.engine_id,
            "display-name": self.display_name,
            "status": self.status,
            "implementation-status": self.implementation_status,
            "client-version": self.client_version,
            "executable": self.executable,
            "supported-roles": list(self.supported_roles),
            "details": self.details,
        }


@dataclass(frozen=True)
class EngineResult:
    ok: bool
    role: str
    invocation_id: str
    context_package_id: str
    normalized: dict[str, Any] | None
    stdout: str
    stderr: str
    exit_code: int | None
    failure: dict[str, Any] | None
    provenance: dict[str, Any]


class EngineAdapter(ABC):
    adapter_id: str
    adapter_version: str

    def configure_execution_profile(self, envelope: dict[str, Any]) -> None:
        """Accept only the runtime-issued profile; adapters cannot add authority."""

        self._execution_profile = {
            "authority": "KIM_OS",
            "execution-envelope-id": envelope["envelope-id"],
            "execution-envelope-record-hash": envelope["record-hash"],
            "run-id": envelope["run-id"],
            "intent-id": envelope["intent-id"],
            "contract-revision-id": envelope["contract-revision-id"],
            "contract-hash": envelope["contract-hash"],
            "approved-workspace-root": envelope["approved-workspace-root"],
            "write-set": deepcopy(envelope["write-set"]),
            "risk-class": envelope["risk-class"],
            "allowed-action-classes": deepcopy(envelope["allowed-action-classes"]),
            "forbidden-action-classes": deepcopy(envelope["forbidden-action-classes"]),
            "engine-may-broaden-authority": False,
            "engine-approval-policy": "NO_SECOND_OWNER_LOOP_WITHIN_ENVELOPE",
        }

    def execution_profile(self) -> dict[str, Any] | None:
        profile = getattr(self, "_execution_profile", None)
        return deepcopy(profile) if profile else None

    @abstractmethod
    def detect(self) -> EngineCapability: ...

    @abstractmethod
    def invoke(
        self,
        *,
        role: str,
        context_package: dict[str, Any],
        output_schema: dict[str, Any],
        instruction: str,
    ) -> EngineResult: ...
