"""Structured engine schemas and deterministic contract validation."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .util import hash_json, new_id, utc_now


def _object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or list(properties),
        "additionalProperties": False,
    }


UNDERSTANDING_SCHEMA: dict[str, Any] = _object(
    {
        "goal": {"type": "string", "minLength": 1},
        "workspace_root": {"type": "string", "minLength": 1},
        "verified_facts": {
            "type": "array",
            "items": _object(
                {
                    "fact": {"type": "string"},
                    "evidence": {"type": "string"},
                    "validation": {"type": "string", "enum": ["PASS", "INCONCLUSIVE"]},
                }
            ),
        },
        "assumptions": {
            "type": "array",
            "items": _object(
                {
                    "assumption": {"type": "string"},
                    "impact": {"type": "string"},
                    "validation_plan": {"type": "string"},
                }
            ),
        },
        "decisive_questions": {
            "type": "array",
            "items": _object(
                {
                    "question_id": {"type": "string"},
                    "question": {"type": "string"},
                    "blocking": {"type": "boolean"},
                    "affected_decisions": {"type": "array", "items": {"type": "string"}},
                }
            ),
        },
        "reversible_defaults": {
            "type": "array",
            "items": _object(
                {
                    "default_id": {"type": "string"},
                    "affected_question_id": {"type": "string"},
                    "value": {"type": "string"},
                    "rationale": {"type": "string"},
                    "rollback": {"type": "string"},
                    "selection_status": {
                        "type": "string",
                        "enum": ["AUTO_SELECTED", "AVAILABLE"],
                    },
                }
            ),
        },
        "future_system_gates": {
            "type": "array",
            "items": _object(
                {
                    "gate_id": {"type": "string"},
                    "notice": {"type": "string"},
                    "condition": {"type": "string"},
                }
            ),
        },
        "scope": {"type": "array", "items": {"type": "string"}},
        "out_of_scope": {"type": "array", "items": {"type": "string"}},
        "risks": {
            "type": "array",
            "items": _object(
                {
                    "risk_id": {"type": "string"},
                    "description": {"type": "string"},
                    "likelihood": {"type": "string"},
                    "impact": {"type": "string"},
                    "mitigation": {"type": "string"},
                    "residual_risk": {"type": "string"},
                }
            ),
        },
        "project_structure": {
            "type": "array",
            "items": _object(
                {"path": {"type": "string"}, "purpose": {"type": "string"}}
            ),
        },
        "acceptance_criteria": {
            "type": "array",
            "minItems": 1,
            "items": _object(
                {
                    "criterion_id": {"type": "string"},
                    "rule": {"type": "string"},
                    "evidence": {"type": "string"},
                    "severity": {"type": "string", "enum": ["MANDATORY", "ADVISORY"]},
                }
            ),
        },
        "verification_plan": {
            "type": "array",
            "minItems": 1,
            "items": _object(
                {
                    "step": {"type": "string"},
                    "method": {"type": "string"},
                    "expected_evidence": {"type": "string"},
                }
            ),
        },
    }
)
UNDERSTANDING_SCHEMA["$schema"] = "https://json-schema.org/draft/2020-12/schema"


VERIFICATION_SCHEMA: dict[str, Any] = _object(
    {
        "result": {"type": "string", "enum": ["PASS", "FAIL", "INCONCLUSIVE"]},
        "criterion_results": {
            "type": "array",
            "items": _object(
                {
                    "criterion_id": {"type": "string"},
                    "result": {"type": "string", "enum": ["PASS", "FAIL", "INCONCLUSIVE"]},
                    "evidence_refs": {"type": "array", "items": {"type": "string"}},
                    "notes": {"type": "string"},
                }
            ),
        },
        "findings": {"type": "array", "items": {"type": "string"}},
    }
)
VERIFICATION_SCHEMA["$schema"] = "https://json-schema.org/draft/2020-12/schema"


UNDERSTANDING_KEYS = {
    "goal",
    "workspace_root",
    "verified_facts",
    "assumptions",
    "decisive_questions",
    "reversible_defaults",
    "future_system_gates",
    "scope",
    "out_of_scope",
    "risks",
    "project_structure",
    "acceptance_criteria",
    "verification_plan",
}


def validate_understanding(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    missing = sorted(UNDERSTANDING_KEYS - set(payload))
    if missing:
        errors.append(f"Missing understanding fields: {', '.join(missing)}")
    if not isinstance(payload.get("goal"), str) or not payload.get("goal", "").strip():
        errors.append("goal must be a non-empty string")
    for key in (
        "verified_facts",
        "assumptions",
        "decisive_questions",
        "reversible_defaults",
        "future_system_gates",
        "scope",
        "out_of_scope",
        "risks",
        "project_structure",
        "acceptance_criteria",
        "verification_plan",
    ):
        if key in payload and not isinstance(payload[key], list):
            errors.append(f"{key} must be a list")
    if not payload.get("acceptance_criteria"):
        errors.append("acceptance_criteria must not be empty")
    if not payload.get("verification_plan"):
        errors.append("verification_plan must not be empty")
    ids = [item.get("criterion_id") for item in payload.get("acceptance_criteria", []) if isinstance(item, dict)]
    if len(ids) != len(set(ids)) or any(not item for item in ids):
        errors.append("acceptance criterion ids must be present and unique")
    return errors


_SYSTEM_GATE_MARKERS = (
    "workspace write authority",
    "workspace-write authority",
    "write authority",
    "authorize workspace",
    "auktorisera workspace",
    "execution authority",
    "execution approval",
    "memory elevation",
    "policy activation",
    "verification authority",
    "future approval",
    "framtida godkännande",
    "later context",
    "senare sammanhang",
)


def _is_system_gate_question(question: dict[str, Any]) -> bool:
    material = " ".join(
        [str(question.get("question", "")), *map(str, question.get("affected_decisions", []))]
    ).casefold()
    return any(marker in material for marker in _SYSTEM_GATE_MARKERS)


def normalize_understanding_semantics(
    payload: dict[str, Any],
    *,
    workspace_root: str,
    inherited_payload: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Apply the runtime boundary between project questions and system gates.

    This is deliberately authority-free: it selects only reversible technical defaults and
    describes future gates. It never creates an approval or grants execution authority.
    """

    normalized = deepcopy(payload)
    if normalized.get("workspace_root") != workspace_root:
        corrections = [
            {
                "type": "WORKSPACE_ROOT_CANONICALIZED",
                "previous": normalized.get("workspace_root"),
                "workspace-root": workspace_root,
            }
        ]
    else:
        corrections = []
    normalized["workspace_root"] = workspace_root
    normalized.setdefault("future_system_gates", [])

    defaults = [
        item for item in normalized.get("reversible_defaults", []) if isinstance(item, dict)
    ]
    defaults_by_question = {
        item.get("affected_question_id"): item
        for item in defaults
        if item.get("affected_question_id")
    }
    retained_questions: list[dict[str, Any]] = []
    system_question_ids: set[str] = set()
    auto_selected_ids: set[str] = set()
    for question in normalized.get("decisive_questions", []):
        if not isinstance(question, dict):
            retained_questions.append(question)
            continue
        question_id = str(question.get("question_id", ""))
        if _is_system_gate_question(question):
            system_question_ids.add(question_id)
            corrections.append(
                {
                    "type": "SYSTEM_GATE_RECLASSIFIED",
                    "question-id": question_id,
                    "reason": "Authority and future execution gates are runtime concerns, not project questions",
                }
            )
            continue
        default = defaults_by_question.get(question_id)
        if question.get("blocking") is False and default is not None:
            auto_selected_ids.add(str(default.get("default_id", "")))
            corrections.append(
                {
                    "type": "REVERSIBLE_DEFAULT_AUTO_SELECTED",
                    "question-id": question_id,
                    "default-id": default.get("default_id"),
                }
            )
            continue
        retained_questions.append(question)
    normalized["decisive_questions"] = retained_questions

    normalized_defaults: list[dict[str, Any]] = []
    for default in defaults:
        if str(default.get("affected_question_id", "")) in system_question_ids:
            continue
        selected = str(default.get("default_id", "")) in auto_selected_ids
        default["selection_status"] = "AUTO_SELECTED" if selected else default.get(
            "selection_status", "AVAILABLE"
        )
        normalized_defaults.append(default)
    normalized["reversible_defaults"] = normalized_defaults

    if system_question_ids:
        normalized["future_system_gates"].append(
            {
                "gate_id": "EXPERIMENTAL_APPROVE_AND_RUN_WORKSPACE_SCOPE",
                "notice": (
                    "Workspace-write och lokal bootstrap-execution kräver ett separat explicit "
                    "GODKÄNN OCH KÖR bundet till exakt kontraktsrevision och workspace root."
                ),
                "condition": "Före första write i den godkända nya projektroten",
            }
        )

    if inherited_payload is not None:
        inherited, inherited_corrections = normalize_understanding_semantics(
            inherited_payload, workspace_root=workspace_root
        )
        corrections.extend(inherited_corrections)
        known_defaults = {
            str(item.get("default_id")) for item in normalized["reversible_defaults"]
        }
        for default in inherited.get("reversible_defaults", []):
            if (
                default.get("selection_status") == "AUTO_SELECTED"
                and str(default.get("default_id")) not in known_defaults
            ):
                normalized["reversible_defaults"].append(default)
                known_defaults.add(str(default.get("default_id")))
        known_gates = {str(item.get("gate_id")) for item in normalized["future_system_gates"]}
        for gate in inherited.get("future_system_gates", []):
            if str(gate.get("gate_id")) not in known_gates:
                normalized["future_system_gates"].append(gate)
                known_gates.add(str(gate.get("gate_id")))

    return normalized, corrections


def blocking_questions(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        question
        for question in payload.get("decisive_questions", [])
        if isinstance(question, dict) and question.get("blocking") is True
    ]


def build_context_package(
    *,
    role: str,
    run: dict[str, Any],
    intent: dict[str, Any],
    adapter_id: str,
    adapter_version: str,
    artifact_inputs: list[dict[str, Any]] | None = None,
    supplemental_inputs: list[dict[str, Any]] | None = None,
    contract: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    package: dict[str, Any] = {
        "context-package-id": new_id("ctx"),
        "context-role": role,
        "run-id": run["run-id"],
        "intent-id": run["intent-id"],
        "skill-id": run["skill-id"],
        "skill-version": run["skill-version"],
        "mode": "EXPERIMENTAL",
        "formal-authority": "NOT_IMPLEMENTED",
        "intent": intent["content"],
        "contract-revision-id": contract["contract-revision-id"] if contract else None,
        "contract-hash": contract["contract-hash"] if contract else None,
        "approval-ids": [],
        "authority-snapshot-id": None,
        "artifact-inputs": artifact_inputs or [],
        "supplemental-human-inputs": supplemental_inputs or [],
        "memory-inputs": [],
        "allowed-capabilities": ["read", "interpret", "structured-generate"],
        "forbidden-actions": [
            "source-write",
            "workspace-write",
            "network-access",
            "external-side-effect",
            "authority-creation",
            "owner-approval",
            "persistent-governing-memory",
            "deployment",
            "machine-control",
        ],
        "adapter-id": adapter_id,
        "adapter-version": adapter_version,
        "created-at": utc_now(),
        "extra": extra or {},
    }
    package["package-hash"] = hash_json(package)
    return package
