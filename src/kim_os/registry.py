"""Authority-free navigation and experimental skill registries."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .util import hash_json


_SKILL_MATERIAL: dict[str, Any] = {
    "skill-id": "project.bootstrap.v1",
    "skill-version": "1.0.0",
    "definition-status": "PROPOSED — NOT ACTIVE",
    "runtime-status": "EXPERIMENTAL_ACTIVE",
    "mode": "EXPERIMENTAL",
    "display-name": "Starta nytt projekt",
    "description": "Skapa ett lokalt, verifierat experimentellt projektstartpaket.",
    "work-area": "wa.software_ai (PROPOSED)",
    "risk-class": "STANDARD",
    "canonical-outputs": [
        "understanding-contract",
        "verified-facts",
        "assumptions",
        "decisive-questions",
        "reversible-defaults",
        "scope",
        "out-of-scope",
        "authority-map",
        "project-structure-proposal",
        "acceptance-criteria",
        "work-plan",
        "verification-plan",
        "risk-register",
        "handoff",
        "verification-receipt",
    ],
}


class SkillRegistry:
    def __init__(self) -> None:
        entry = deepcopy(_SKILL_MATERIAL)
        entry["contract-hash"] = hash_json(_SKILL_MATERIAL)
        self._entries = (entry,)

    def list(self) -> list[dict[str, Any]]:
        return deepcopy(list(self._entries))

    def get(self, skill_id: str) -> dict[str, Any]:
        for entry in self._entries:
            if entry["skill-id"] == skill_id:
                return deepcopy(entry)
        raise KeyError(skill_id)

    def executable(self) -> list[dict[str, Any]]:
        return [entry for entry in self.list() if entry["runtime-status"] == "EXPERIMENTAL_ACTIVE"]


class NavigationManifest:
    """System views. These records can never be dispatched as skills."""

    VERSION = "0.1.0-experimental"
    AUTHORITY = "NONE"
    _ACTIONS = (
        {"navigation-action-id": "nav.runs.active", "label": "Visa aktiva körningar", "view": "active-runs"},
        {"navigation-action-id": "nav.approvals.pending", "label": "Visa väntande beslut", "view": "pending-decisions"},
        {"navigation-action-id": "nav.receipts.view", "label": "Visa körningskvitto", "view": "receipt-detail"},
        {"navigation-action-id": "experimental.nav.settings", "label": "Inställningar", "view": "settings"},
        {"navigation-action-id": "nav.exit", "label": "Avsluta", "view": None},
    )

    def list(self) -> list[dict[str, Any]]:
        return deepcopy(list(self._ACTIONS))

    def get(self, action_id: str) -> dict[str, Any]:
        for action in self._ACTIONS:
            if action["navigation-action-id"] == action_id:
                return deepcopy(action)
        raise KeyError(action_id)
