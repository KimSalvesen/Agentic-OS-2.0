"""Deterministic role routing over detected engine adapters.

Engine selection is execution metadata, never project semantics and never
authority. The owner does not choose engines; KIM OS routes by role, observed
availability and independence requirements, and every decision is returned as
an inspectable record for event emission by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..errors import EngineInvocationError
from .base import EngineAdapter

# Role defaults, not authority: any engine may cover any role it actually
# supports when the preferred ones are unavailable.
ROLE_PREFERENCES: dict[str, tuple[str, ...]] = {
    "PLANNING": ("claude", "codex", "grok"),
    "REVIEW": ("claude", "grok", "codex"),
    "UNDERSTANDING": ("codex", "claude", "grok"),
    "EXECUTION": ("codex", "claude", "grok"),
    "REPAIR": ("codex", "claude", "grok"),
    "TEST": ("grok", "codex", "claude"),
    "FALSIFICATION": ("grok", "claude", "codex"),
    "VERIFICATION": ("grok", "claude", "codex"),
}

# Roles a work package may map onto when invoking an engine adapter.
ADAPTER_ROLE_ALIASES: dict[str, str] = {
    "REPAIR": "EXECUTION",
}


@dataclass(frozen=True)
class RoutingDecision:
    role: str
    engine_id: str
    adapter: EngineAdapter
    adapter_role: str
    independence_level: str
    reason: str
    considered: tuple[dict[str, Any], ...] = field(default=())

    def as_event_payload(self) -> dict[str, Any]:
        capability = self.adapter.detect()
        return {
            "selection-role": self.role,
            "adapter-role": self.adapter_role,
            "engine-id": self.engine_id,
            "adapter-id": self.adapter.adapter_id,
            "adapter-version": self.adapter.adapter_version,
            "client-version": capability.client_version,
            "independence-level": self.independence_level,
            "reason": self.reason,
            "considered": list(self.considered),
        }


class EngineRouter:
    def __init__(self, adapters: dict[str, EngineAdapter]):
        self._adapters = dict(adapters)

    def available_engines(self) -> list[str]:
        return [
            engine_id
            for engine_id, adapter in sorted(self._adapters.items())
            if adapter.detect().status == "AVAILABLE"
        ]

    def route(
        self,
        *,
        role: str,
        exclude_engines: frozenset[str] | set[str] = frozenset(),
        require_engine: str | None = None,
    ) -> RoutingDecision:
        if role not in ROLE_PREFERENCES:
            raise EngineInvocationError(f"Unknown routing role: {role}")
        adapter_role = ADAPTER_ROLE_ALIASES.get(role, role)
        considered: list[dict[str, Any]] = []
        preferences = ROLE_PREFERENCES[role]
        ordered = [*preferences, *sorted(set(self._adapters) - set(preferences))]
        for engine_id in ordered:
            adapter = self._adapters.get(engine_id)
            if adapter is None:
                considered.append({"engine-id": engine_id, "outcome": "NOT_REGISTERED"})
                continue
            if require_engine and engine_id != require_engine:
                considered.append({"engine-id": engine_id, "outcome": "NOT_REQUESTED"})
                continue
            if engine_id in exclude_engines:
                considered.append({"engine-id": engine_id, "outcome": "EXCLUDED_FOR_INDEPENDENCE"})
                continue
            capability = adapter.detect()
            if capability.status != "AVAILABLE":
                considered.append({"engine-id": engine_id, "outcome": "UNAVAILABLE"})
                continue
            if adapter_role not in capability.supported_roles:
                considered.append({"engine-id": engine_id, "outcome": "ROLE_UNSUPPORTED"})
                continue
            return RoutingDecision(
                role=role,
                engine_id=engine_id,
                adapter=adapter,
                adapter_role=adapter_role,
                independence_level="NOT_APPLICABLE",
                reason=f"First available engine supporting {adapter_role} in deterministic {role} order",
                considered=tuple(considered),
            )
        raise EngineInvocationError(
            f"No available engine supports role {role}; considered: "
            + ", ".join(f"{item['engine-id']}={item['outcome']}" for item in considered)
        )

    def route_verification(self, *, executor_engine_id: str) -> RoutingDecision:
        """Prefer Level 2 (different engine); degrade honestly to Level 1."""

        try:
            decision = self.route(
                role="VERIFICATION", exclude_engines={executor_engine_id}
            )
            return RoutingDecision(
                role=decision.role,
                engine_id=decision.engine_id,
                adapter=decision.adapter,
                adapter_role=decision.adapter_role,
                independence_level="INDEPENDENCE_LEVEL_2",
                reason=f"Different engine than executor {executor_engine_id}",
                considered=decision.considered,
            )
        except EngineInvocationError:
            decision = self.route(role="VERIFICATION")
            return RoutingDecision(
                role=decision.role,
                engine_id=decision.engine_id,
                adapter=decision.adapter,
                adapter_role=decision.adapter_role,
                independence_level="INDEPENDENCE_LEVEL_1",
                reason=(
                    "Only the executor engine is available; separate context is the "
                    "highest provable independence"
                ),
                considered=decision.considered,
            )
