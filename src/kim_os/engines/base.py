"""Engine-independent adapter contract for the experimental runtime."""

from __future__ import annotations

from abc import ABC, abstractmethod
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
