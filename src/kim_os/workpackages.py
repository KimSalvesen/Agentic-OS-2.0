"""Machine-readable work packages for project.execute.v1.

Work packages are the only execution-planning authority: an engine may
propose a plan, but only a KIM OS-validated, immutably stored work package
may be executed. State changes are events plus a run projection; the record
itself never mutates.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from .errors import InvalidTransitionError, RecordIntegrityError
from .state import RuntimePaths
from .util import hash_json, read_json, utc_now, write_json_immutable


WP_STATES: tuple[str, ...] = (
    "QUEUED",
    "READY",
    "RUNNING",
    "TESTING",
    "REPAIRING",
    "REVIEWING",
    "VERIFIED",
    "BLOCKED",
    "FAILED",
    "CANCELLED",
)

TERMINAL_WP_STATES = frozenset({"VERIFIED", "FAILED", "CANCELLED"})

ALLOWED_WP_TRANSITIONS: dict[str, frozenset[str]] = {
    "QUEUED": frozenset({"READY", "BLOCKED", "CANCELLED"}),
    "READY": frozenset({"RUNNING", "BLOCKED", "CANCELLED"}),
    "RUNNING": frozenset({"TESTING", "BLOCKED", "FAILED", "CANCELLED"}),
    "TESTING": frozenset({"REVIEWING", "REPAIRING", "BLOCKED", "FAILED", "CANCELLED"}),
    "REPAIRING": frozenset({"RUNNING", "BLOCKED", "FAILED", "CANCELLED"}),
    "REVIEWING": frozenset({"VERIFIED", "REPAIRING", "BLOCKED", "FAILED", "CANCELLED"}),
    "VERIFIED": frozenset(),
    "BLOCKED": frozenset({"READY", "FAILED", "CANCELLED"}),
    "FAILED": frozenset(),
    "CANCELLED": frozenset(),
}

DEFAULT_WP_BUDGET: dict[str, int] = {
    "max-repair-loops": 3,
    "max-identical-failures": 2,
    "max-elapsed-seconds": 1800,
}

WP_ENGINE_ROLES: tuple[str, ...] = (
    "PLANNING",
    "EXECUTION",
    "TEST",
    "REVIEW",
    "FALSIFICATION",
    "VERIFICATION",
)

# Engine-proposed plans are validated against this schema before any work
# package exists. A plan is a proposal; the validated stored record is the
# only executable form.
EXECUTION_PLAN_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["work_packages", "owner_parked_criteria"],
    "properties": {
        "owner_parked_criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["criterion_id", "reason"],
                "properties": {
                    "criterion_id": {"type": "string", "minLength": 1},
                    "reason": {"type": "string", "minLength": 1},
                },
            },
        },
        "work_packages": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "goal",
                    "inputs",
                    "allowed_paths",
                    "forbidden_paths",
                    "acceptance_criteria",
                    "verification_commands",
                    "dependencies",
                    "risk",
                    "engine_requirement",
                ],
                "properties": {
                    "goal": {"type": "string", "minLength": 1},
                    "inputs": {"type": "array", "items": {"type": "string"}},
                    "allowed_paths": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string", "minLength": 1},
                    },
                    "forbidden_paths": {"type": "array", "items": {"type": "string"}},
                    "acceptance_criteria": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["criterion_id", "rule", "verification_command"],
                            "properties": {
                                "criterion_id": {"type": "string", "minLength": 1},
                                "rule": {"type": "string", "minLength": 1},
                                "verification_command": {"type": "string"},
                            },
                        },
                    },
                    "verification_commands": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                    },
                    "dependencies": {"type": "array", "items": {"type": "integer", "minimum": 0}},
                    "risk": {"type": "string", "enum": ["LOW", "STANDARD"]},
                    "engine_requirement": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["role", "write", "structured_output"],
                        "properties": {
                            "role": {"type": "string", "enum": list(WP_ENGINE_ROLES)},
                            "write": {"type": "boolean"},
                            "structured_output": {"type": "boolean"},
                        },
                    },
                },
            },
        }
    },
}


def validate_wp_transition(from_state: str, to_state: str) -> None:
    """Fail closed: only explicitly listed transitions are legal."""

    if from_state not in ALLOWED_WP_TRANSITIONS:
        raise InvalidTransitionError(f"Unknown work package state: {from_state}")
    if to_state not in ALLOWED_WP_TRANSITIONS:
        raise InvalidTransitionError(f"Unknown work package state: {to_state}")
    if to_state not in ALLOWED_WP_TRANSITIONS[from_state]:
        raise InvalidTransitionError(
            f"Work package transition is forbidden: {from_state} -> {to_state}"
        )


_UNSAFE_PATH = re.compile(r"^([A-Za-z]:|\\\\|/)|(^|/)\.\.(/|$)")


def _is_safe_relative_glob(value: str) -> bool:
    text = value.replace("\\", "/").strip()
    if not text or _UNSAFE_PATH.search(text):
        return False
    return all(part not in {"", ".", ".."} for part in PurePosixPath(text).parts)


def validate_plan_paths(plan_item: dict[str, Any]) -> list[str]:
    """Every path is a workspace-relative glob; escapes are rejected, not fixed."""

    errors: list[str] = []
    for field in ("allowed_paths", "forbidden_paths"):
        for value in plan_item.get(field, []):
            if not _is_safe_relative_glob(str(value)):
                errors.append(f"{field} entry is not a safe workspace-relative glob: {value!r}")
    return errors


def validate_dependency_graph(items: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    count = len(items)
    for index, item in enumerate(items):
        for dep in item.get("dependencies", []):
            if not isinstance(dep, int) or dep < 0 or dep >= count:
                errors.append(f"work package {index} has an unknown dependency index: {dep!r}")
            elif dep == index:
                errors.append(f"work package {index} depends on itself")
    # Kahn's algorithm; anything left over is part of a cycle.
    remaining = {
        index: {dep for dep in item.get("dependencies", []) if isinstance(dep, int)}
        for index, item in enumerate(items)
    }
    progressed = True
    while progressed:
        progressed = False
        for index in sorted(remaining):
            if not remaining[index]:
                del remaining[index]
                for deps in remaining.values():
                    deps.discard(index)
                progressed = True
    if remaining:
        errors.append(f"work package dependency cycle: {sorted(remaining)}")
    return errors


def build_work_package(
    *,
    run: dict[str, Any],
    contract: dict[str, Any],
    envelope: dict[str, Any],
    plan_item: dict[str, Any],
    wp_number: int,
    budget: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Bind one validated plan item to the exact governing records."""

    path_errors = validate_plan_paths(plan_item)
    if path_errors:
        raise InvalidTransitionError("; ".join(path_errors))
    effective_budget = dict(DEFAULT_WP_BUDGET)
    if budget:
        for key, value in budget.items():
            if key not in DEFAULT_WP_BUDGET or not isinstance(value, int) or value < 1:
                raise InvalidTransitionError(f"Invalid work package budget entry: {key}={value!r}")
            effective_budget[key] = value
    record: dict[str, Any] = {
        "wp-id": f"wp-{run['run-id']}-{wp_number:03d}",
        "wp-number": wp_number,
        "wp-version": "1.0.0",
        "run-id": run["run-id"],
        "intent-id": run["intent-id"],
        "contract-revision-id": contract["contract-revision-id"],
        "contract-hash": contract["contract-hash"],
        "execution-envelope-id": envelope["envelope-id"],
        "execution-envelope-record-hash": envelope["record-hash"],
        "goal": plan_item["goal"],
        "inputs": list(plan_item.get("inputs", [])),
        "allowed-paths": list(plan_item["allowed_paths"]),
        "forbidden-paths": list(plan_item.get("forbidden_paths", [])),
        "acceptance-criteria": [
            {
                "criterion-id": item["criterion_id"],
                "rule": item["rule"],
                "verification-command": item.get("verification_command"),
            }
            for item in plan_item["acceptance_criteria"]
        ],
        "verification-commands": list(plan_item.get("verification_commands", [])),
        "dependencies": [int(dep) for dep in plan_item.get("dependencies", [])],
        "risk": plan_item.get("risk", "STANDARD"),
        "engine-requirement": {
            "role": plan_item["engine_requirement"]["role"],
            "write": bool(plan_item["engine_requirement"]["write"]),
            "structured-output": bool(
                plan_item["engine_requirement"].get("structured_output", True)
            ),
        },
        "budget": effective_budget,
        "created-at": utc_now(),
        "mode": "EXPERIMENTAL",
    }
    record["record-hash"] = hash_json(record)
    return record


def verify_work_package(record: dict[str, Any], *, run_id: str | None = None) -> dict[str, Any]:
    supplied = record.get("record-hash")
    material = {key: value for key, value in record.items() if key != "record-hash"}
    if supplied != hash_json(material):
        raise RecordIntegrityError("Work package record hash mismatch")
    if run_id is not None and record.get("run-id") != run_id:
        raise RecordIntegrityError("Work package run binding mismatch")
    return record


def initial_wp_state(record: dict[str, Any]) -> dict[str, Any]:
    """The mutable projection seed for one immutable work package."""

    return {
        "wp-id": record["wp-id"],
        "state": "QUEUED",
        "record-hash": record["record-hash"],
        "attempts": [],
        "repair-loops": 0,
        "blocker": None,
        "assigned-engine": None,
        "started-at": None,
        "ended-at": None,
    }


def failure_signature(*, commands: list[str], exit_codes: list[int], summary: str) -> str:
    """Stable identity of one observed failure, for the identical-retry guard."""

    return hash_json(
        {
            "commands": commands,
            "exit-codes": exit_codes,
            "summary-normalized": " ".join(summary.split())[:2000],
        }
    )


def budget_exhaustion(
    state: dict[str, Any], budget: dict[str, int], *, elapsed_seconds: float
) -> str | None:
    """Return the stable reason code when any budget line is spent."""

    if state.get("repair-loops", 0) >= budget["max-repair-loops"]:
        return "REPAIR_LOOP_BUDGET_EXHAUSTED"
    signatures = [
        attempt.get("failure-signature")
        for attempt in state.get("attempts", [])
        if attempt.get("failure-signature")
    ]
    if signatures:
        last = signatures[-1]
        if signatures.count(last) >= budget["max-identical-failures"]:
            return "IDENTICAL_FAILURE_BUDGET_EXHAUSTED"
    if elapsed_seconds >= budget["max-elapsed-seconds"]:
        return "ELAPSED_BUDGET_EXHAUSTED"
    return None


def identical_attempt_refused(
    state: dict[str, Any], *, change_summary: str, failure_sig: str
) -> bool:
    """A repair identical to one that already failed the same way is refused."""

    normalized = " ".join(change_summary.split())
    for attempt in state.get("attempts", []):
        if (
            attempt.get("failure-signature") == failure_sig
            and " ".join(str(attempt.get("change-summary", "")).split()) == normalized
        ):
            return True
    return False


class WorkPackageStore:
    """Immutable per-run work package records under the existing run layout."""

    def __init__(self, paths: RuntimePaths):
        self.paths = paths

    def _folder(self, run_id: str):
        return self.paths.run(run_id) / "work-packages"

    def save(self, record: dict[str, Any]) -> None:
        verify_work_package(record)
        write_json_immutable(self._folder(record["run-id"]) / f"{record['wp-id']}.json", record)

    def get(self, run_id: str, wp_id: str) -> dict[str, Any]:
        record = read_json(self._folder(run_id) / f"{wp_id}.json")
        return verify_work_package(record, run_id=run_id)

    def list(self, run_id: str) -> list[dict[str, Any]]:
        folder = self._folder(run_id)
        records = [
            verify_work_package(read_json(path), run_id=run_id)
            for path in sorted(folder.glob("wp-*.json"))
        ]
        return sorted(records, key=lambda item: item["wp-number"])
