"""project.execute.v1 — autonomous execution runs over an approved bootstrap.

An execution run is a linked successor of a COMPLETE bootstrap run. It
consumes the exact approved contract payload (same contract hash — the
Definition of Done is frozen), an explicit experimental owner action recorded
at the single GODKÄNN OCH KÖR gate, and a preauthorized execution envelope
covering the project workspace. KIM OS plans work packages, routes engines,
runs tests itself, repairs within budgets, reviews independently and ends at
AWAITING_OWNER_RESULT_TEST — never at automatic owner acceptance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .engines.base import EngineAdapter
from .engines.router import EngineRouter
from .errors import InvalidTransitionError
from .events import EventLedger
from .state import RuntimePaths
from .stores import FileApprovalStore, FileReceiptStore, FileRunStore
from .supervisor import ExecutionSupervisor, SupervisorJournal
from .util import hash_json, hash_text, new_id, utc_now
from .workpackages import (
    EXECUTION_PLAN_SCHEMA,
    WorkPackageStore,
    build_work_package,
    validate_dependency_graph,
    validate_plan_paths,
)


EXECUTION_STATES: tuple[str, ...] = (
    "APPROVED",
    "PLANNED",
    "RUNNING",
    "VERIFYING",
    "AWAITING_OWNER_RESULT_TEST",
    "COMPLETE",
    "BLOCKED",
    "FAILED",
    "CANCELLED",
)

ALLOWED_EXECUTION_TRANSITIONS: dict[str, set[str]] = {
    "APPROVED": {"PLANNED", "BLOCKED", "CANCELLED"},
    "PLANNED": {"RUNNING", "BLOCKED", "CANCELLED"},
    "RUNNING": {"VERIFYING", "BLOCKED", "FAILED", "CANCELLED"},
    "VERIFYING": {"AWAITING_OWNER_RESULT_TEST", "BLOCKED", "FAILED", "CANCELLED"},
    "AWAITING_OWNER_RESULT_TEST": {"COMPLETE", "PLANNED", "BLOCKED", "CANCELLED"},
    "BLOCKED": {"PLANNED", "RUNNING", "FAILED", "CANCELLED"},
    "COMPLETE": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}

TERMINAL_EXECUTION_STATES = frozenset({"COMPLETE", "FAILED", "CANCELLED"})

EXECUTION_FORBIDDEN_ACTIONS = (
    "write-outside-approved-root",
    "push",
    "remote-mutation",
    "deploy",
    "publication",
    "external-account",
    "purchase",
    "secret-modification",
    "cloud-resource-creation",
    "system-wide-change",
    "permanent-policy-activation",
    "permanent-memory-elevation",
    "cad-cam-write",
    "machine-control",
)

EXECUTION_ALLOWED_ACTIONS = (
    "workspace-file-write",
    "source-change",
    "test-execution",
    "build",
    "lint",
    "local-subprocess",
    "local-git-read",
    "local-git-commit",
    "engine-invocation",
    "repair-loop",
)

DEFAULT_WP_FORBIDDEN_PATHS = ["KIM-BOOTSTRAP/**", ".git/**"]

# Verification commands run through shlex.split(posix=False) + subprocess
# without any shell, so quotes survive into argv and shell features do not
# exist. Every planning instruction carries this rule.
VERIFICATION_COMMAND_RULE = (
    " Verification commands are executed WITHOUT a shell: the command string "
    "is split on whitespace and quotes are NOT removed, so never use quotes, "
    "pipes, redirection, wildcards or pathspec tricks in a verification "
    "command — only a plain executable followed by simple unquoted arguments "
    "that work on Windows. When a check needs quoting or scripting, have the "
    "work package write a small script file inside its own allowed paths and "
    "run that file as the verification command."
)


class _LedgerJournal(SupervisorJournal):
    """Maps supervisor state changes onto the run's event ledger + projection."""

    def __init__(self, execution: "ExecutionRuntime", run: dict[str, Any]):
        self.execution = execution
        self.run = run

    def wp_transition(self, wp_id, from_state, to_state, payload):
        self.execution._emit(
            self.run,
            "EXPERIMENTAL.WP_STATE_CHANGED",
            actor={"type": "core", "id": "execution-supervisor.experimental.v1"},
            payload={"wp-id": wp_id, "from": from_state, "to": to_state, **payload},
        )

    def save_states(self, states):
        self.run["work-packages"] = states
        self.execution.save_run_projection(self.run)

    def observe(self, update):
        observer = self.execution.progress_observer
        if observer is not None:
            try:
                observer({"run-id": self.run["run-id"], **update})
            except Exception:
                return


class ExecutionRuntime:
    skill_id = "project.execute.v1"
    skill_version = "1.0.0"

    def __init__(
        self,
        *,
        paths: RuntimePaths,
        adapters: dict[str, EngineAdapter],
        command_timeout_seconds: int = 300,
    ) -> None:
        self.paths = paths
        self.run_store = FileRunStore(paths)
        self.approval_store = FileApprovalStore(paths)
        self.receipt_store = FileReceiptStore(paths)
        self.wp_store = WorkPackageStore(paths)
        self.ledger = EventLedger(paths)
        self.router = EngineRouter(adapters)
        self.command_timeout_seconds = command_timeout_seconds
        self.progress_observer = None

    # ------------------------------------------------------------ primitives

    def _emit(
        self,
        run: dict[str, Any],
        event_type: str,
        *,
        actor: dict[str, str],
        payload: dict[str, Any],
        causation_id: str | None = None,
        to_state: str | None = None,
    ) -> dict[str, Any]:
        if to_state is not None:
            current = run["current-state"]
            if to_state != current and to_state not in ALLOWED_EXECUTION_TRANSITIONS.get(
                current, set()
            ):
                raise InvalidTransitionError(
                    f"Execution run transition is forbidden: {current} -> {to_state}"
                )
        event = self.ledger.append(
            run_id=run["run-id"],
            intent_id=run["intent-id"],
            event_type=event_type,
            actor=actor,
            payload=payload,
            causation_id=causation_id,
            from_state=run["current-state"] if to_state else None,
            to_state=to_state,
            contract_revision_id=run.get("contract-revision-id"),
        )
        run["event-cursor"] = event["sequence"]
        run["last-event"] = event_type
        run["updated-at"] = event["timestamp"]
        if to_state:
            run["current-state"] = to_state
        self.save_run_projection(run)
        return event

    def save_run_projection(self, run: dict[str, Any]) -> None:
        """Persist the in-memory projection without clobbering a concurrent stop.

        Another process (GUI or CLI STOP) may have set stop-requested or driven
        the run terminal on disk while this process holds an older in-memory
        copy. Those owner facts always survive: the stop flag is merged in, and
        a run that is already terminal on disk is never resurrected — instead
        the in-memory copy inherits the stop so the supervisor loop halts.
        """

        try:
            disk = self.run_store.get(run["run-id"])
        except (OSError, ValueError, FileNotFoundError):
            disk = None
        if disk is not None:
            if disk.get("stop-requested") is True:
                run["stop-requested"] = True
            if (
                disk.get("current-state") in TERMINAL_EXECUTION_STATES
                and run.get("current-state") not in TERMINAL_EXECUTION_STATES
            ):
                run["stop-requested"] = True
                return
        self.run_store.save_projection(run)

    def _get_run(self, run_id: str) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run.get("skill-id") != self.skill_id:
            raise InvalidTransitionError("Run is not a project.execute.v1 run")
        return run

    # ------------------------------------------------------------- creation

    def create_execution_run(
        self,
        *,
        bootstrap_runtime: Any,
        bootstrap_run_id: str,
        actor_label: str,
    ) -> dict[str, Any]:
        """Create the linked APPROVED execution run from a PASS bootstrap."""

        bootstrap_run = bootstrap_runtime.run_store.get(bootstrap_run_id)
        if bootstrap_run.get("current-state") != "COMPLETE":
            raise InvalidTransitionError("Execution requires a COMPLETE bootstrap run")
        receipt = bootstrap_runtime.receipt_store.latest(bootstrap_run_id)
        if not receipt or receipt.get("verification-result") != "PASS":
            raise InvalidTransitionError("Execution requires a PASS bootstrap receipt")
        contract = bootstrap_runtime.run_store.get_contract(
            bootstrap_run_id, bootstrap_run["approved-contract-revision-id"]
        )
        workspace = Path(bootstrap_run["project-workspace"])
        package = workspace / "KIM-BOOTSTRAP" / "bootstrap-manifest.json"
        if not package.is_file():
            raise InvalidTransitionError("Bootstrap package manifest is missing")
        return self._create_run(
            workspace=workspace,
            actor_label=actor_label,
            payload=contract["payload"],
            source={
                "bootstrap-run-id": bootstrap_run_id,
                "bootstrap-receipt-id": receipt["receipt-id"],
                "source-contract-revision-id": contract["contract-revision-id"],
                "source-contract-hash": contract["contract-hash"],
            },
        )

    def create_execution_run_from_package(
        self, *, workspace: Path, actor_label: str
    ) -> dict[str, Any]:
        """Existing-project minimum support: consume an on-disk KIM-BOOTSTRAP.

        The package manifest and every artifact hash are verified; the
        understanding-contract artifact supplies the frozen approved payload.
        Nothing outside the selected workspace is read or written.
        """

        from .util import hash_file

        package_dir = Path(workspace) / "KIM-BOOTSTRAP"
        manifest_path = package_dir / "bootstrap-manifest.json"
        if not manifest_path.is_file():
            raise InvalidTransitionError("No KIM-BOOTSTRAP/bootstrap-manifest.json in workspace")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        supplied = manifest.get("manifest-hash")
        material = {k: v for k, v in manifest.items() if k != "manifest-hash"}
        if supplied != hash_json(material):
            raise InvalidTransitionError("Bootstrap manifest hash mismatch")
        contract_content = None
        for artifact in manifest.get("artifacts", []):
            artifact_path = Path(workspace) / artifact["relative-path"]
            if not artifact_path.is_file() or hash_file(artifact_path) != artifact["sha256"]:
                raise InvalidTransitionError(
                    f"Bootstrap artifact failed verification: {artifact['relative-path']}"
                )
            if artifact["output-id"] == "understanding-contract":
                contract_content = json.loads(artifact_path.read_text(encoding="utf-8"))[
                    "content"
                ]
        if not contract_content or "payload" not in contract_content:
            raise InvalidTransitionError("Bootstrap package lacks a usable understanding contract")
        return self._create_run(
            workspace=Path(workspace),
            actor_label=actor_label,
            payload=contract_content["payload"],
            source={
                "bootstrap-run-id": manifest.get("run-id"),
                "bootstrap-receipt-id": None,
                "bootstrap-package-manifest-hash": supplied,
                "source-contract-revision-id": contract_content.get("contract-revision-id"),
                "source-contract-hash": contract_content.get("contract-hash"),
            },
        )

    def create_change_run_from_package(
        self, *, workspace: Path, actor_label: str, change_text: str
    ) -> dict[str, Any]:
        """Owner change on a completed project: a fresh execution run over the

        same frozen contract, planned from the owner's change text. Criteria
        already verified and owner-accepted in the prior COMPLETE run inherit
        through its receipt; the change run re-verifies only its change."""

        text = (change_text or "").strip()
        if not text:
            raise ValueError("En ändringsbegäran kräver text")
        run = self.create_execution_run_from_package(
            workspace=workspace, actor_label=actor_label
        )
        run_id = run["run-id"]
        input_record = {
            "input-id": new_id("input"),
            "run-id": run_id,
            "captured-at": utc_now(),
            "kind": "OWNER_RESULT_CHANGE_REQUEST",
            "content": text,
            "content-hash": hash_text(text),
            "actor-label": actor_label,
        }
        self.run_store.save_human_input(run_id, input_record)
        run = self.run_store.get(run_id)
        run["pending-change-input-id"] = input_record["input-id"]
        run["next-action"] = "PLAN_EXECUTION_CHANGE"
        self._emit(
            run,
            "CHANGE_REQUESTED",
            actor={"type": "owner", "id": hash_text(actor_label)[:16]},
            payload={
                "input-id": input_record["input-id"],
                "target-state": "PLANNED",
                "notice": "Contract stays frozen; scope changes need a new revision",
            },
            to_state="PLANNED",
        )
        return self.run_store.get(run_id)

    def amend_change_request(
        self, run_id: str, actor_label: str, change_text: str
    ) -> dict[str, Any]:
        """Owner extends the change mandate of a blocked change run.

        The amended text becomes the newest immutable human input; the next
        autonomous replanning plans against it. No state transition happens
        here — the run stays BLOCKED until replanned."""

        text = (change_text or "").strip()
        if not text:
            raise ValueError("En ändringsbegäran kräver text")
        run = self._get_run(run_id)
        if run["current-state"] != "BLOCKED":
            raise InvalidTransitionError(
                "Amending a change request requires a BLOCKED execution run"
            )
        if self._latest_change_input(run_id) is None:
            raise InvalidTransitionError("Run has no owner change request to amend")
        input_record = {
            "input-id": new_id("input"),
            "run-id": run_id,
            "captured-at": utc_now(),
            "kind": "OWNER_RESULT_CHANGE_REQUEST",
            "content": text,
            "content-hash": hash_text(text),
            "actor-label": actor_label,
        }
        self.run_store.save_human_input(run_id, input_record)
        self._emit(
            run,
            "CHANGE_REQUESTED",
            actor={"type": "owner", "id": hash_text(actor_label)[:16]},
            payload={
                "input-id": input_record["input-id"],
                "amends-blocked-change-run": True,
                "notice": "Contract stays frozen; scope changes need a new revision",
            },
        )
        return input_record

    def request_blocked_replan(
        self, run_id: str, actor_label: str, change_text: str = ""
    ) -> dict[str, Any]:
        """Owner decision on a BLOCKED run: replan the unresolved work.

        Optional guidance text becomes an immutable human input the replanner
        must read; it explains what went wrong or what to correct without
        widening the frozen contract or an existing change mandate. No engine
        runs here — next-action REPLAN_BLOCKED tells the detached runner to
        perform the replanning."""

        run = self._get_run(run_id)
        if run["current-state"] != "BLOCKED":
            raise InvalidTransitionError(
                "Requesting a replan requires a BLOCKED execution run"
            )
        text = (change_text or "").strip()
        input_record: dict[str, Any] | None = None
        if text:
            input_record = {
                "input-id": new_id("input"),
                "run-id": run_id,
                "captured-at": utc_now(),
                "kind": "OWNER_REPLAN_GUIDANCE",
                "content": text,
                "content-hash": hash_text(text),
                "actor-label": actor_label,
            }
            self.run_store.save_human_input(run_id, input_record)
        run["next-action"] = "REPLAN_BLOCKED"
        payload: dict[str, Any] = {
            "replan-blocked": True,
            "notice": "Owner requested autonomous replanning of the blocked work",
        }
        if input_record is not None:
            payload["input-id"] = input_record["input-id"]
        self._emit(
            run,
            "CHANGE_REQUESTED",
            actor={"type": "owner", "id": hash_text(actor_label)[:16]},
            payload=payload,
        )
        return {
            "run": self.run_store.get(run_id),
            "input-id": input_record["input-id"] if input_record else None,
        }

    def _latest_guidance_input(self, run_id: str) -> dict[str, Any] | None:
        """The newest owner replan guidance recorded for a run, if any."""

        inputs_dir = self.paths.run(run_id) / "inputs"
        latest: dict[str, Any] | None = None
        for path in sorted(inputs_dir.glob("*.json")):
            try:
                record = self.run_store.get_human_input(run_id, path.stem)
            except Exception:
                continue
            if record.get("kind") != "OWNER_REPLAN_GUIDANCE":
                continue
            if latest is None or str(record.get("captured-at", "")) > str(
                latest.get("captured-at", "")
            ):
                latest = record
        return latest

    def _latest_change_input(self, run_id: str) -> dict[str, Any] | None:
        """The newest recorded owner change request for a run, if any."""

        inputs_dir = self.paths.run(run_id) / "inputs"
        latest: dict[str, Any] | None = None
        for path in sorted(inputs_dir.glob("*.json")):
            try:
                record = self.run_store.get_human_input(run_id, path.stem)
            except Exception:
                continue
            if record.get("kind") != "OWNER_RESULT_CHANGE_REQUEST":
                continue
            if latest is None or str(record.get("captured-at", "")) > str(
                latest.get("captured-at", "")
            ):
                latest = record
        return latest

    def _inherited_criteria(self, run: dict[str, Any]) -> dict[str, tuple[str, str, str]]:
        """Criteria verified by an owner-accepted prior run of this workspace.

        Only COMPLETE runs under the same frozen source contract count, and
        every inheritance binds to that run's receipt id."""

        try:
            contract = self.run_store.get_contract(
                run["run-id"], run["approved-contract-revision-id"]
            )
            source_hash = contract.get("source-contract-hash")
            if not source_hash:
                return {}
            workspace = str(run.get("project-workspace", ""))
            inherited: dict[str, tuple[str, str, str]] = {}
            for prior in self.run_store.list():
                if (
                    prior.get("run-id") == run["run-id"]
                    or prior.get("skill-id") != self.skill_id
                    or prior.get("current-state") != "COMPLETE"
                    or str(prior.get("project-workspace", "")) != workspace
                ):
                    continue
                try:
                    prior_contract = self.run_store.get_contract(
                        prior["run-id"], prior.get("approved-contract-revision-id")
                    )
                except Exception:
                    continue
                if prior_contract.get("source-contract-hash") != source_hash:
                    continue
                receipt = self.receipt_store.latest(prior["run-id"])
                if not receipt or receipt.get("verification-result") != "PASS":
                    continue
                for item in receipt.get("criterion-results", []):
                    criterion_id = item.get("criterion_id")
                    status = item.get("result")
                    if criterion_id and status in {
                        "PASS",
                        "PASS_PRIOR_RUN",
                        "OWNER_EVIDENCE_REQUIRED",
                    }:
                        inherited[criterion_id] = (
                            prior["run-id"],
                            receipt["receipt-id"],
                            status,
                        )
            return inherited
        except Exception:
            return {}

    def _create_run(
        self,
        *,
        workspace: Path,
        actor_label: str,
        payload: dict[str, Any],
        source: dict[str, Any],
    ) -> dict[str, Any]:
        run_id = new_id("run")
        intent_content = {
            "derived-from": source,
            "project-purpose": payload["goal"],
            "workspace-root": str(workspace),
            "actor-label": actor_label,
        }
        intent = {
            "intent-id": new_id("intent"),
            "run-id": run_id,
            "content": intent_content,
            "content-hash": hash_json(intent_content),
            "created-at": utc_now(),
        }
        intent["record-hash"] = hash_json(intent)

        contract_record = {
            "contract-revision-id": f"contract-{run_id}-r1",
            "revision-number": 1,
            "parent-revision-id": None,
            "run-id": run_id,
            "change-reason": "EXECUTION_RUN_DERIVED_FROM_APPROVED_BOOTSTRAP_CONTRACT",
            "source-contract-revision-id": source.get("source-contract-revision-id"),
            "source-contract-hash": source.get("source-contract-hash"),
            "payload": payload,
            "created-at": utc_now(),
        }
        # The derived revision gets its own hash over its own record; the frozen
        # Definition of Done is bound through source-contract-hash plus an
        # identical payload, which _governing_records revalidates.
        contract_record["contract-hash"] = hash_json(
            {
                key: value
                for key, value in contract_record.items()
                if key not in {"contract-hash", "record-hash"}
            }
        )
        contract_record["record-hash"] = hash_json(contract_record)

        envelope_id = new_id("envelope")
        scope = {
            "type": "approved_autonomous_execution_window",
            "id": run_id,
            "operation": self.skill_id,
            "approved-workspace-root": str(workspace),
            "write-set": ["**"],
            "workspace-forbidden-paths": list(DEFAULT_WP_FORBIDDEN_PATHS),
            "execution-envelope-id": envelope_id,
            "normal-actions": list(EXECUTION_ALLOWED_ACTIONS),
            "denied-actions": list(EXECUTION_FORBIDDEN_ACTIONS),
            "risk-class": "STANDARD",
            "runtime-safety-profile": "EXPERIMENTAL_SAFE_LOCAL_EXECUTION",
        }
        action = {
            "action-id": new_id("action"),
            "run-id": run_id,
            "intent-id": intent["intent-id"],
            "actor-label": actor_label,
            "action": "APPROVE_AND_RUN_EXECUTION",
            "subject": {"type": "EXECUTION_CONTRACT", "id": contract_record["contract-revision-id"]},
            "exact-revision": contract_record["contract-revision-id"],
            "exact-hash": contract_record["contract-hash"],
            "scope": scope,
            "mode": "EXPERIMENTAL",
            "notice": "Experimental approval — not cryptographically owner-signed",
            "created-at": utc_now(),
        }
        action["record-hash"] = hash_json(action)

        envelope = {
            "envelope-id": envelope_id,
            "envelope-type": "PREAUTHORIZED_EXECUTION_ENVELOPE",
            "run-id": run_id,
            "intent-id": intent["intent-id"],
            "contract-revision-id": contract_record["contract-revision-id"],
            "contract-hash": contract_record["contract-hash"],
            "approved-workspace-root": str(workspace),
            "write-set": ["**"],
            "workspace-forbidden-paths": list(DEFAULT_WP_FORBIDDEN_PATHS),
            "risk-class": "STANDARD",
            "allowed-action-classes": list(EXECUTION_ALLOWED_ACTIONS),
            "forbidden-action-classes": list(EXECUTION_FORBIDDEN_ACTIONS),
            "owner-approval-action-id": action["action-id"],
            "execution-lifetime": {
                "starts-at": "APPROVAL_ACCEPTED",
                "ends-at": "RUN_TERMINAL_OR_REVOKED",
            },
            "created-at": utc_now(),
        }
        envelope["record-hash"] = hash_json(envelope)

        run = {
            "run-id": run_id,
            "intent-id": intent["intent-id"],
            "skill-id": self.skill_id,
            "skill-version": self.skill_version,
            "current-state": "APPROVED",
            "contract-revision-id": contract_record["contract-revision-id"],
            "approved-contract-revision-id": contract_record["contract-revision-id"],
            "experimental-approval-action-id": action["action-id"],
            "execution-envelope-id": envelope_id,
            "execution-envelope-effective-status": "ACTIVE",
            "project-workspace": str(workspace),
            "bootstrap-run-id": source.get("bootstrap-run-id"),
            "bootstrap-receipt-id": source.get("bootstrap-receipt-id"),
            "work-packages": {},
            "planner": None,
            "next-action": "PLAN_EXECUTION",
            "blocker": None,
            "event-cursor": 0,
            "started-at": utc_now(),
            "ended-at": None,
            "mode": "EXPERIMENTAL",
        }
        self.run_store.create(run)
        self.run_store.save_intent(run_id, intent)
        self.run_store.save_contract(run_id, contract_record)
        self.approval_store.append_action(action)
        self.run_store.save_execution_envelope(run_id, envelope)
        self._emit(
            run,
            "EXPERIMENTAL.EXECUTION_RUN_CREATED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={
                **source,
                "contract-hash": contract_record["contract-hash"],
                "owner-approval-action-id": action["action-id"],
                "execution-envelope-id": envelope_id,
            },
        )
        return run

    # ------------------------------------------------------------- planning

    def _governing_records(self, run: dict[str, Any]):
        contract = self.run_store.get_contract(run["run-id"], run["approved-contract-revision-id"])
        envelope = self.run_store.get_execution_envelope(run["run-id"], run["execution-envelope-id"])
        approvals = [
            item
            for item in self.approval_store.list_actions(run["run-id"])
            if item["action-id"] == run["experimental-approval-action-id"]
        ]
        if len(approvals) != 1:
            raise InvalidTransitionError("Execution approval action is missing or ambiguous")
        approval = approvals[0]
        if (
            approval["exact-hash"] != contract["contract-hash"]
            or envelope["contract-hash"] != contract["contract-hash"]
            or envelope["owner-approval-action-id"] != approval["action-id"]
        ):
            raise InvalidTransitionError("Execution governing bindings are inconsistent")
        return contract, envelope, approval

    @staticmethod
    def _plan_errors(
        plan: dict[str, Any], mandatory_criterion_ids: list[str] | None = None
    ) -> list[str]:
        errors: list[str] = []
        items = plan.get("work_packages")
        if not isinstance(items, list) or not items:
            return ["plan has no work_packages"]
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"work package {index} is not an object")
                continue
            for key in ("goal", "allowed_paths", "acceptance_criteria", "engine_requirement"):
                if not item.get(key):
                    errors.append(f"work package {index} lacks {key}")
            errors.extend(validate_plan_paths(item))
        errors.extend(validate_dependency_graph([i for i in items if isinstance(i, dict)]))
        # Every mandatory frozen criterion must be either covered by a work
        # package or explicitly parked for the owner result test with a reason.
        # Nothing may be silently dropped.
        if mandatory_criterion_ids:
            covered = {
                criterion.get("criterion_id")
                for item in items
                if isinstance(item, dict)
                for criterion in item.get("acceptance_criteria", [])
                if isinstance(criterion, dict)
            }
            parked = {
                entry.get("criterion_id")
                for entry in plan.get("owner_parked_criteria", [])
                if isinstance(entry, dict) and entry.get("reason")
            }
            for criterion_id in mandatory_criterion_ids:
                if criterion_id not in covered and criterion_id not in parked:
                    errors.append(
                        f"mandatory criterion {criterion_id} is neither covered nor parked"
                    )
        return errors

    def _fallback_plan(self, contract: dict[str, Any]) -> dict[str, Any]:
        payload = contract["payload"]
        criteria = [
            {"criterion_id": item["criterion_id"], "rule": item["rule"]}
            for item in payload["acceptance_criteria"]
            if item.get("severity") == "MANDATORY"
        ] or [{"criterion_id": "AC-GOAL", "rule": payload["goal"]}]
        return {
            "work_packages": [
                {
                    "goal": payload["goal"],
                    "inputs": ["KIM-BOOTSTRAP/scope.json", "KIM-BOOTSTRAP/acceptance-criteria.json"],
                    "allowed_paths": ["**"],
                    "forbidden_paths": list(DEFAULT_WP_FORBIDDEN_PATHS),
                    "acceptance_criteria": criteria,
                    "verification_commands": [],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {"role": "EXECUTION", "write": True},
                }
            ]
        }

    def plan(self, run_id: str) -> list[dict[str, Any]]:
        run = self._get_run(run_id)
        if run["current-state"] != "APPROVED":
            raise InvalidTransitionError("Planning requires an APPROVED execution run")
        contract, envelope, approval = self._governing_records(run)
        mandatory_ids = [
            item["criterion_id"]
            for item in contract["payload"]["acceptance_criteria"]
            if item.get("severity") == "MANDATORY"
        ]
        plan: dict[str, Any] | None = None
        planner_meta: dict[str, Any] = {"source": "FALLBACK_DETERMINISTIC"}
        try:
            decision = self.router.route(role="PLANNING")
            package = {
                "context-package-id": new_id("ctx"),
                "context-role": "PLANNING",
                "run-id": run_id,
                "intent-id": run["intent-id"],
                "contract-revision-id": contract["contract-revision-id"],
                "contract-hash": contract["contract-hash"],
                "workspace-root": run["project-workspace"],
                "goal": contract["payload"]["goal"],
                "scope": contract["payload"]["scope"],
                "out-of-scope": contract["payload"]["out_of_scope"],
                "acceptance-criteria": contract["payload"]["acceptance_criteria"],
                "verification-plan": contract["payload"]["verification_plan"],
                "project-structure": contract["payload"]["project_structure"],
                "constraints": {
                    "allowed-path-rule": "workspace-relative globs only",
                    "forbidden-paths": DEFAULT_WP_FORBIDDEN_PATHS,
                    "max-work-packages": 12,
                },
            }
            package["package-hash"] = hash_json(package)
            result = decision.adapter.invoke(
                role=decision.adapter_role,
                context_package=package,
                output_schema=EXECUTION_PLAN_SCHEMA,
                instruction=(
                    "Decompose this approved contract into small, independently "
                    "verifiable work packages with concrete verification commands "
                    "runnable inside the workspace. Acceptance criteria are frozen "
                    "and may never be weakened: every mandatory criterion must "
                    "either be covered by at least one work package, or — only "
                    "when it genuinely cannot be verified without physical owner "
                    "input (real photographs, physical control measurements) — be "
                    "listed in owner_parked_criteria with the concrete physical "
                    "evidence the owner must supply." + VERIFICATION_COMMAND_RULE
                ),
            )
            if (
                result.ok
                and result.normalized
                and not self._plan_errors(result.normalized, mandatory_ids)
            ):
                plan = result.normalized
                planner_meta = {
                    "source": "ENGINE",
                    "engine-id": decision.engine_id,
                    "invocation-id": result.invocation_id,
                }
            else:
                planner_meta = {
                    "source": "FALLBACK_DETERMINISTIC",
                    "engine-id": decision.engine_id,
                    "rejected-reason": (
                        self._plan_errors(result.normalized, mandatory_ids)
                        if result.ok and result.normalized
                        else (result.failure or {}).get("failure-code", "ENGINE_FAILURE")
                    ),
                }
        except Exception as exc:
            planner_meta = {"source": "FALLBACK_DETERMINISTIC", "rejected-reason": str(exc)}
        if plan is None:
            plan = self._fallback_plan(contract)

        records = self._persist_plan(run, contract, envelope, plan, offset=0)
        run["planner"] = planner_meta
        run["parked-criteria"] = list(plan.get("owner_parked_criteria", []))
        run["work-packages"] = {
            record["wp-id"]: {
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
            for record in records
        }
        run["next-action"] = "EXECUTE"
        self._emit(
            run,
            "RUN_PLANNED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={"work-package-count": len(records), "planner": planner_meta},
            to_state="PLANNED",
        )
        return records

    def _persist_plan(
        self,
        run: dict[str, Any],
        contract: dict[str, Any],
        envelope: dict[str, Any],
        plan: dict[str, Any],
        *,
        offset: int,
    ) -> list[dict[str, Any]]:
        records = []
        for index, item in enumerate(plan["work_packages"], start=offset + 1):
            forbidden = list(item.get("forbidden_paths", []))
            for required in DEFAULT_WP_FORBIDDEN_PATHS:
                if required not in forbidden:
                    forbidden.append(required)
            # Plan dependencies are batch-relative indices; records store them
            # relative to the absolute work package numbering.
            dependencies = [int(dep) + offset for dep in item.get("dependencies", [])]
            item = {**item, "forbidden_paths": forbidden, "dependencies": dependencies}
            record = build_work_package(
                run=run,
                contract=contract,
                envelope=envelope,
                plan_item=item,
                wp_number=index,
            )
            self.wp_store.save(record)
            records.append(record)
            self._emit(
                run,
                "EXPERIMENTAL.WP_CREATED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={
                    "wp-id": record["wp-id"],
                    "record-hash": record["record-hash"],
                    "goal": record["goal"],
                    "dependencies": record["dependencies"],
                },
            )
        return records

    def replan_blocked(self, run_id: str) -> list[dict[str, Any]]:
        """Autonomous replanning of a blocked run's unresolved work.

        The contract and its acceptance criteria stay frozen; the plan is
        KIM OS execution metadata. Verified work packages are kept, the
        planning engine receives the blocker evidence, and the unresolved
        packages are cancelled and superseded by the validated new plan.
        Fails closed: an invalid new plan leaves the run BLOCKED.
        """

        from .workpackages import validate_wp_transition

        run = self._get_run(run_id)
        if run["current-state"] != "BLOCKED":
            raise InvalidTransitionError("Replanning requires a BLOCKED execution run")
        contract, envelope, approval = self._governing_records(run)
        states = run.get("work-packages", {})
        records = self.wp_store.list(run_id)
        verified = [
            record
            for record in records
            if states.get(record["wp-id"], {}).get("state") == "VERIFIED"
        ]
        unresolved = [
            record
            for record in records
            if states.get(record["wp-id"], {}).get("state")
            not in {"VERIFIED", "CANCELLED"}
        ]
        covered_by_verified = {
            criterion["criterion-id"]
            for record in verified
            for criterion in record["acceptance-criteria"]
        }
        parked_ids = {
            entry.get("criterion_id") for entry in run.get("parked-criteria", [])
        }
        # A change run's mandate is the owner's change, not re-earning the
        # whole frozen contract: inherited criteria are settled at verification
        # through the prior owner-accepted receipt.
        change_input = self._latest_change_input(run_id)
        if change_input is not None:
            remaining_mandatory: list[str] = []
        else:
            remaining_mandatory = [
                item["criterion_id"]
                for item in contract["payload"]["acceptance_criteria"]
                if item.get("severity") == "MANDATORY"
                and item["criterion_id"] not in covered_by_verified
                and item["criterion_id"] not in parked_ids
            ]
        decision = self.router.route(role="PLANNING")
        package = {
            "context-package-id": new_id("ctx"),
            "context-role": "PLANNING",
            "run-id": run_id,
            "intent-id": run["intent-id"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "workspace-root": run["project-workspace"],
            "goal": contract["payload"]["goal"],
            "scope": contract["payload"]["scope"],
            "out-of-scope": contract["payload"]["out_of_scope"],
            "acceptance-criteria": contract["payload"]["acceptance_criteria"],
            "verification-plan": contract["payload"]["verification_plan"],
            "replan-context": {
                "already-verified-work": [
                    {
                        "wp-id": record["wp-id"],
                        "goal": record["goal"],
                        "acceptance-criteria": record["acceptance-criteria"],
                    }
                    for record in verified
                ],
                "already-parked-criteria": run.get("parked-criteria", []),
                "blocked-evidence": [
                    {
                        "wp-id": record["wp-id"],
                        "goal": record["goal"],
                        "verification-commands": record["verification-commands"],
                        "blocker": states.get(record["wp-id"], {}).get("blocker"),
                        "attempts": [
                            {
                                "phase": attempt.get("phase"),
                                "hypothesis": attempt.get("hypothesis"),
                            }
                            for attempt in states.get(record["wp-id"], {}).get(
                                "attempts", []
                            )
                        ],
                    }
                    for record in unresolved
                ],
                "remaining-mandatory-criteria": remaining_mandatory,
            },
            "constraints": {
                "allowed-path-rule": "workspace-relative globs only",
                "forbidden-paths": DEFAULT_WP_FORBIDDEN_PATHS,
                "max-work-packages": 6 if change_input is not None else 12,
            },
        }
        if change_input is not None:
            package["planning-mode"] = "OWNER_RESULT_CHANGE"
            package["owner-change-request"] = change_input["content"]
        guidance_input = self._latest_guidance_input(run_id)
        if guidance_input is not None:
            package["owner-guidance"] = guidance_input["content"]
        package["package-hash"] = hash_json(package)
        instruction = (
            "The previous plan blocked on the evidence in replan-context. "
            "Produce a corrected plan covering ONLY the remaining work: do "
            "not repeat already-verified work packages; every verification "
            "command must be runnable inside its own work package's allowed "
            "paths; every remaining mandatory criterion must be covered or, "
            "only when physically unverifiable, listed in owner_parked_criteria. "
            "A package's allowed paths must include every runtime artifact its "
            "own work or verification commands can write (reports, outputs, "
            "caches) — never list such paths in its forbidden_paths. "
            "The frozen acceptance criteria may never be weakened."
        )
        if change_input is not None:
            instruction = (
                "The previous plan for the owner's change request (quoted in "
                "owner-change-request) blocked on the evidence in "
                "replan-context. Produce a corrected plan that implements ONLY "
                "that change. Study the blocker evidence: give every work "
                "package allowed paths wide enough for everything its work and "
                "verification commands legitimately write at runtime (for "
                "example application output folders), while never touching the "
                "forbidden paths. The frozen acceptance criteria may never be "
                "weakened."
            )
        if guidance_input is not None:
            instruction += (
                " owner-guidance is the owner's direct instruction about why "
                "the previous plan blocked and what to correct — follow it; "
                "it never widens the frozen contract or the change mandate."
            )
        instruction += VERIFICATION_COMMAND_RULE
        result = decision.adapter.invoke(
            role=decision.adapter_role,
            context_package=package,
            output_schema=EXECUTION_PLAN_SCHEMA,
            instruction=instruction,
        )
        if not result.ok or not result.normalized:
            raise InvalidTransitionError(
                "Replanning engine invocation failed; run stays BLOCKED"
            )
        errors = self._plan_errors(result.normalized, remaining_mandatory)
        if errors:
            raise InvalidTransitionError(
                "Replanning produced an invalid plan; run stays BLOCKED: "
                + "; ".join(errors)
            )
        for record in unresolved:
            state = states[record["wp-id"]]
            validate_wp_transition(state["state"], "CANCELLED")
            previous = state["state"]
            state["state"] = "CANCELLED"
            self._emit(
                run,
                "EXPERIMENTAL.WP_STATE_CHANGED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={
                    "wp-id": record["wp-id"],
                    "from": previous,
                    "to": "CANCELLED",
                    "reason": "SUPERSEDED_BY_REPLAN",
                },
            )
        new_records = self._persist_plan(
            run, contract, envelope, result.normalized, offset=len(records)
        )
        merged_parked = {
            entry.get("criterion_id"): entry for entry in run.get("parked-criteria", [])
        }
        for entry in result.normalized.get("owner_parked_criteria", []):
            merged_parked.setdefault(entry.get("criterion_id"), entry)
        run["parked-criteria"] = list(merged_parked.values())
        for record in new_records:
            states[record["wp-id"]] = {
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
        run["work-packages"] = states
        run["blocker"] = None
        run["next-action"] = "EXECUTE"
        self._emit(
            run,
            "RUN_UNBLOCKED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={
                "reason": "AUTONOMOUS_REPLAN",
                "cancelled-work-packages": [record["wp-id"] for record in unresolved],
                "new-work-packages": [record["wp-id"] for record in new_records],
                "planner-engine": decision.engine_id,
            },
            to_state="PLANNED",
        )
        return new_records

    # ------------------------------------------------------------ execution

    def _stop_requested_factory(self, run_id: str):
        def stop_requested() -> bool:
            try:
                current = self.run_store.get(run_id)
            except Exception:
                return True
            return (
                current.get("current-state") in TERMINAL_EXECUTION_STATES
                or current.get("stop-requested") is True
            )

        return stop_requested

    def execute(self, run_id: str, *, resumed: bool = False) -> dict[str, Any]:
        run = self._get_run(run_id)
        if run["current-state"] not in {"PLANNED", "BLOCKED"}:
            raise InvalidTransitionError("Execution requires a PLANNED (or recovered) run")
        contract, envelope, approval = self._governing_records(run)
        work_packages = self.wp_store.list(run_id)
        if not work_packages:
            raise InvalidTransitionError("Execution requires stored work packages")
        supervisor = ExecutionSupervisor(
            router=self.router,
            journal=_LedgerJournal(self, run),
            workspace_root=Path(run["project-workspace"]),
            stop_requested=self._stop_requested_factory(run_id),
            command_timeout_seconds=self.command_timeout_seconds,
        )
        if resumed:
            states, notes = ExecutionSupervisor.recover_states(
                work_packages, run.get("work-packages", {})
            )
            payload = {"recovery-notes": notes}
        else:
            states = ExecutionSupervisor.recover_states(
                work_packages, run.get("work-packages", {})
            )[0]
            payload = {}
        if run["current-state"] == "BLOCKED":
            self._emit(
                run,
                "RUN_UNBLOCKED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={"reason": "RESUME_AFTER_RECOVERY", **payload},
                to_state="PLANNED",
            )
            run["blocker"] = None
        self._emit(
            run,
            "EXECUTION_STARTED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={"work-package-count": len(work_packages), "resumed": resumed, **payload},
            to_state="RUNNING",
        )
        summary = supervisor.execute(
            run=run,
            contract=contract,
            envelope=envelope,
            work_packages=work_packages,
            states=states,
        )
        run["work-packages"] = states
        if summary["stopped"]:
            run["next-action"] = "NONE"
            run["ended-at"] = utc_now()
            self._emit(
                run,
                "RUN_CANCELLED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={"reason": "STOP_REQUESTED", "summary": summary["states"]},
                to_state="CANCELLED",
            )
            return {"run": self.run_store.get(run_id), "summary": summary}
        if not summary["complete"]:
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": "WORK_PACKAGES_BLOCKED_OR_FAILED",
                "blocked-from-state": "RUNNING",
                "work-packages": summary["blocked"],
                "failed": summary["failed"],
                "resolution-condition": "OWNER_DECISION_REQUIRED",
            }
            run["blocker"] = blocker
            run["next-action"] = "OWNER_DECISION_REQUIRED"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "execution-supervisor.experimental.v1"},
                payload={"blocker": blocker},
                to_state="BLOCKED",
            )
            self._write_report(run, contract, summary, verification=None, receipt=None)
            return {"run": self.run_store.get(run_id), "summary": summary}
        verification = self._verify_run(run, contract, work_packages, states)
        receipt = self._issue_execution_receipt(run, contract, envelope, verification, summary)
        report = self._write_report(run, contract, summary, verification=verification, receipt=receipt)
        run["next-action"] = "OWNER_RESULT_TEST"
        run["verification-status"] = verification["result"]
        self._emit(
            run,
            "EXPERIMENTAL.AUTONOMOUS_WORK_COMPLETE",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={
                "verification-result": verification["result"],
                "receipt-id": receipt["receipt-id"],
                "report-path": report["report-path"],
            },
            to_state="AWAITING_OWNER_RESULT_TEST",
        )
        return {
            "run": self.run_store.get(run_id),
            "summary": summary,
            "verification": verification,
            "receipt": receipt,
            "report": report,
        }

    # ---------------------------------------------------------- verification

    def _verify_run(self, run, contract, work_packages, states) -> dict[str, Any]:
        self._emit(
            run,
            "VERIFICATION_STARTED",
            actor={"type": "core", "id": "execution-verification.experimental.v1"},
            payload={"scope": "RUN", "separate-context": True},
            to_state="VERIFYING",
        )
        mandatory = [
            item
            for item in contract["payload"]["acceptance_criteria"]
            if item.get("severity") == "MANDATORY"
        ]
        # Cancelled packages were superseded by a replan; only active packages
        # carry coverage and verification obligations.
        work_packages = [
            record
            for record in work_packages
            if states.get(record["wp-id"], {}).get("state") != "CANCELLED"
        ]
        covered = {
            criterion["criterion-id"]
            for record in work_packages
            for criterion in record["acceptance-criteria"]
        }
        parked = {
            entry.get("criterion_id"): entry.get("reason", "")
            for entry in run.get("parked-criteria", [])
        }
        inherited = self._inherited_criteria(run)
        criterion_results = []
        result = "PASS"
        for item in mandatory:
            criterion_id = item["criterion_id"]
            if criterion_id in parked:
                # Not weakened, not dropped: explicitly deferred to the owner
                # result test because it needs physical owner evidence.
                criterion_results.append(
                    {
                        "criterion_id": criterion_id,
                        "result": "OWNER_EVIDENCE_REQUIRED",
                        "evidence_refs": [],
                        "notes": parked[criterion_id],
                    }
                )
                continue
            wp_ok = criterion_id in covered
            all_verified = all(
                states[record["wp-id"]]["state"] == "VERIFIED"
                for record in work_packages
                if any(c["criterion-id"] == criterion_id for c in record["acceptance-criteria"])
            )
            if not wp_ok and criterion_id in inherited:
                # An owner-accepted prior run of the same workspace under the
                # same frozen source contract already verified this criterion;
                # a change run re-verifies only its change. The inheritance is
                # bound to that run's receipt, never assumed.
                source_run_id, source_receipt_id, prior_status = inherited[criterion_id]
                criterion_results.append(
                    {
                        "criterion_id": criterion_id,
                        "result": (
                            "OWNER_EVIDENCE_REQUIRED"
                            if prior_status == "OWNER_EVIDENCE_REQUIRED"
                            else "PASS_PRIOR_RUN"
                        ),
                        "evidence_refs": [source_run_id, source_receipt_id],
                        "notes": (
                            "Verifierad och ägargodkänd i tidigare körning; "
                            "denna ändringskörning omverifierar endast ändringen."
                        ),
                    }
                )
                continue
            status = "PASS" if wp_ok and all_verified else ("INCONCLUSIVE" if not wp_ok else "FAIL")
            if status == "FAIL":
                result = "FAIL"
            elif status == "INCONCLUSIVE" and result == "PASS":
                result = "INCONCLUSIVE"
            criterion_results.append(
                {
                    "criterion_id": criterion_id,
                    "result": status,
                    "evidence_refs": [
                        record["wp-id"]
                        for record in work_packages
                        if any(c["criterion-id"] == criterion_id for c in record["acceptance-criteria"])
                    ],
                    "notes": "Covered by verified work packages" if status == "PASS" else "Coverage or verification gap",
                }
            )
        chain = self.ledger.verify(run["run-id"])
        verification = {
            "result": result if chain.valid else "FAIL",
            "criterion_results": criterion_results,
            "independence": [
                {
                    "wp-id": record["wp-id"],
                    "reviewer": states[record["wp-id"]].get("last-review", {}).get("engine-id"),
                    "executor": states[record["wp-id"]].get("assigned-engine"),
                    "independence-level": states[record["wp-id"]]
                    .get("last-review", {})
                    .get("independence-level"),
                }
                for record in work_packages
            ],
            "event-chain-valid": chain.valid,
            "verified-at": utc_now(),
        }
        self._emit(
            run,
            "VERIFICATION_COMPLETED",
            actor={"type": "core", "id": "execution-verification.experimental.v1"},
            payload={
                "result": verification["result"],
                "criterion-results": criterion_results,
                "event-chain-valid": chain.valid,
            },
        )
        return verification

    def _issue_execution_receipt(self, run, contract, envelope, verification, summary):
        chain = self.ledger.verify(run["run-id"])
        receipt = {
            "receipt-id": new_id("rcpt"),
            "receipt-version": "1.0.0-experimental-execution",
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": self.skill_id,
            "skill-version": self.skill_version,
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "execution-envelope-id": envelope["envelope-id"],
            "execution-envelope-record-hash": envelope["record-hash"],
            "experimental-approval-action-id": run["experimental-approval-action-id"],
            "bootstrap-run-id": run.get("bootstrap-run-id"),
            "bootstrap-receipt-id": run.get("bootstrap-receipt-id"),
            "verification-result": verification["result"],
            "criterion-results": verification["criterion_results"],
            "work-package-states": summary["states"],
            "owner-result-acceptance": "PENDING_OWNER_RESULT_TEST",
            "event-sequence": chain.sequence,
            "event-chain-head": chain.head_hash,
            "start": run["started-at"],
            "end": utc_now(),
            "issued-at": utc_now(),
            "mode": "EXPERIMENTAL",
            "notice": "Experimental approval — not cryptographically owner-signed",
        }
        receipt["integrity-hash"] = hash_json(receipt)
        self.receipt_store.issue(receipt)
        self._emit(
            run,
            "RECEIPT_ISSUED",
            actor={"type": "core", "id": "receipt-store.experimental.v1"},
            payload={
                "receipt-id": receipt["receipt-id"],
                "integrity-hash": receipt["integrity-hash"],
                "verification-result": receipt["verification-result"],
            },
        )
        return receipt

    # -------------------------------------------------------------- report

    def _write_report(self, run, contract, summary, *, verification, receipt):
        states = run.get("work-packages", {})
        work_packages = self.wp_store.list(run["run-id"])
        files_changed = sorted(
            {
                file
                for state in states.values()
                for file in (state.get("last-result") or {}).get("files_changed", [])
            }
        )
        repair_loops = sum(state.get("repair-loops", 0) for state in states.values())
        report = {
            "run": run["run-id"],
            "goal": contract["payload"]["goal"],
            "start": run["started-at"],
            "end": utc_now(),
            "work-packages": [
                {
                    "wp-id": record["wp-id"],
                    "goal": record["goal"],
                    "state": states.get(record["wp-id"], {}).get("state"),
                    "engine": states.get(record["wp-id"], {}).get("assigned-engine"),
                    "repair-loops": states.get(record["wp-id"], {}).get("repair-loops", 0),
                    "blocker": states.get(record["wp-id"], {}).get("blocker"),
                }
                for record in work_packages
            ],
            "files-changed": files_changed,
            "tests": [
                attempt.get("tests")
                for state in states.values()
                for attempt in state.get("attempts", [])
                if attempt.get("tests")
            ]
            + [
                state["last-tests"]
                for state in states.values()
                if state.get("last-tests")
            ],
            "reviews": [
                {
                    "wp-id": wp_id,
                    "engine": state.get("last-review", {}).get("engine-id"),
                    "independence-level": state.get("last-review", {}).get("independence-level"),
                    "result": state.get("last-review", {}).get("review", {}).get("result"),
                }
                for wp_id, state in states.items()
                if state.get("last-review")
            ],
            "repair-loops": repair_loops,
            "known-limitations": [
                "Formal owner signing NOT IMPLEMENTED",
                "Persistent governing memory DISABLED",
            ],
            "owner-decisions-parked": [
                {"wp-id": item["wp-id"], "blocker": item["blocker"]}
                for item in summary.get("blocked", [])
            ]
            + [
                {"criterion-parked": entry}
                for entry in run.get("parked-criteria", [])
            ],
            "verification-result": (verification or {}).get("result", "NOT_REACHED"),
            "receipt-id": (receipt or {}).get("receipt-id"),
            "next-owner-action": (
                (
                    "OWNER_RESULT_TEST: start the delivered project and accept, "
                    "request change, reject, or stop."
                    + (
                        " Parked criteria need your physical evidence: "
                        + "; ".join(
                            f"{entry.get('criterion_id')}: {entry.get('reason')}"
                            for entry in run.get("parked-criteria", [])
                        )
                        if run.get("parked-criteria")
                        else ""
                    )
                )
                if receipt
                else "OWNER_DECISION_REQUIRED: resolve blocked work packages."
            ),
            "mode": "EXPERIMENTAL",
        }
        report_path = self.paths.run(run["run-id"]) / "execution-report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        report["report-path"] = str(report_path)
        run["report-path"] = str(report_path)
        self.run_store.save_projection(run)
        return report

    def reverify_after_defect(self, run_id: str, reason: str) -> dict[str, Any]:
        """Re-run whole-run verification after a corrected runtime defect.

        The frozen criteria and the completed work are untouched; only the
        verification computation re-runs, through the normal PLANNED->RUNNING->
        VERIFYING path, and a new receipt is appended. The defect and reason
        are evented for audit.
        """

        run = self._get_run(run_id)
        if run["current-state"] != "AWAITING_OWNER_RESULT_TEST":
            raise InvalidTransitionError(
                "Reverification is only defined for AWAITING_OWNER_RESULT_TEST"
            )
        self._emit(
            run,
            "EXPERIMENTAL.REVERIFICATION_REQUIRED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={"reason": reason},
            to_state="PLANNED",
        )
        run["next-action"] = "EXECUTE"
        self.run_store.save_projection(run)
        return self.execute(run_id)

    # ------------------------------------------------------- owner decisions

    def stop(self, run_id: str, actor_label: str) -> dict[str, Any]:
        run = self._get_run(run_id)
        if run["current-state"] in TERMINAL_EXECUTION_STATES:
            raise InvalidTransitionError("A terminal execution run cannot be stopped")
        run["stop-requested"] = True
        self.run_store.save_projection(run)
        self._emit(
            run,
            "STOP_APPLIED",
            actor={"type": "owner", "id": hash_text(actor_label)[:16]},
            payload={"actor-label": actor_label},
        )
        run["next-action"] = "NONE"
        run["ended-at"] = utc_now()
        self._emit(
            run,
            "RUN_CANCELLED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={"reason": "OWNER_STOP"},
            to_state="CANCELLED",
        )
        return self.run_store.get(run_id)

    def owner_result_decision(
        self, run_id: str, actor_label: str, decision: str
    ) -> dict[str, Any]:
        run = self._get_run(run_id)
        if run["current-state"] != "AWAITING_OWNER_RESULT_TEST":
            raise InvalidTransitionError("Owner result decision requires AWAITING_OWNER_RESULT_TEST")
        if decision not in {"ACCEPT_RESULT", "REQUEST_CHANGE", "REJECT", "STOP"}:
            raise InvalidTransitionError(f"Unknown owner result decision: {decision}")
        self._emit(
            run,
            "EXPERIMENTAL.OWNER_RESULT_DECISION",
            actor={"type": "owner", "id": hash_text(actor_label)[:16]},
            payload={"decision": decision, "actor-label": actor_label},
        )
        if decision == "ACCEPT_RESULT":
            run["next-action"] = "NONE"
            run["ended-at"] = utc_now()
            self._emit(
                run,
                "RUN_COMPLETED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={"owner-accepted": True},
                to_state="COMPLETE",
            )
        elif decision in {"REJECT", "STOP"}:
            run["next-action"] = "NONE"
            run["ended-at"] = utc_now()
            self._emit(
                run,
                "RUN_CANCELLED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={"reason": f"OWNER_{decision}"},
                to_state="CANCELLED",
            )
        else:  # REQUEST_CHANGE -> back to planning under the same frozen contract
            run["next-action"] = "PLAN_EXECUTION_CHANGE"
            self._emit(
                run,
                "CHANGE_REQUESTED",
                actor={"type": "owner", "id": hash_text(actor_label)[:16]},
                payload={"target-state": "PLANNED", "notice": "Contract stays frozen; scope changes need a new revision"},
                to_state="PLANNED",
            )
        return self.run_store.get(run_id)

    def request_result_change(
        self, run_id: str, actor_label: str, change_text: str
    ) -> dict[str, Any]:
        """Owner change request on a delivered result, as an immutable record.

        Authority-only step: the change text becomes a hash-bound human input,
        the canonical REQUEST_CHANGE decision transitions the run back to
        PLANNED, and the pending input id is projected so a runner can plan the
        change. No engine is invoked here; planning happens in plan_change().
        """

        text = (change_text or "").strip()
        if not text:
            raise ValueError("En ändringsbegäran kräver text")
        run = self._get_run(run_id)
        if run["current-state"] != "AWAITING_OWNER_RESULT_TEST":
            raise InvalidTransitionError(
                "Owner result change requires AWAITING_OWNER_RESULT_TEST"
            )
        input_record = {
            "input-id": new_id("input"),
            "run-id": run_id,
            "captured-at": utc_now(),
            "kind": "OWNER_RESULT_CHANGE_REQUEST",
            "content": text,
            "content-hash": hash_text(text),
            "actor-label": actor_label,
        }
        self.run_store.save_human_input(run_id, input_record)
        run["pending-change-input-id"] = input_record["input-id"]
        self.run_store.save_projection(run)
        result = self.owner_result_decision(run_id, actor_label, "REQUEST_CHANGE")
        return {"run": result, "input-id": input_record["input-id"]}

    def plan_change(self, run_id: str) -> dict[str, Any]:
        """Plan additional work packages from a recorded owner change request.

        The frozen contract and its criteria are untouched; verified work
        packages are kept and reused. The planning engine turns the owner's
        change text into appended work packages. Fails closed to BLOCKED when
        no valid change plan can be produced.
        """

        run = self._get_run(run_id)
        if run["current-state"] != "PLANNED" or run.get("next-action") != "PLAN_EXECUTION_CHANGE":
            raise InvalidTransitionError(
                "Change planning requires PLANNED with a pending change request"
            )
        input_id = run.get("pending-change-input-id")
        if not input_id:
            raise InvalidTransitionError("No recorded owner change request to plan")
        change_input = self.run_store.get_human_input(run_id, input_id)
        contract, envelope, approval = self._governing_records(run)
        records = self.wp_store.list(run_id)
        states = run.get("work-packages", {})
        verified_summary = [
            {
                "wp-id": record["wp-id"],
                "goal": record["goal"],
                "acceptance-criteria": [
                    criterion["criterion-id"]
                    for criterion in record["acceptance-criteria"]
                ],
            }
            for record in records
            if states.get(record["wp-id"], {}).get("state") == "VERIFIED"
        ]
        errors: list[str] = []
        plan: dict[str, Any] | None = None
        planner_meta: dict[str, Any] = {}
        try:
            decision = self.router.route(role="PLANNING")
            package = {
                "context-package-id": new_id("ctx"),
                "context-role": "PLANNING",
                "planning-mode": "OWNER_RESULT_CHANGE",
                "run-id": run_id,
                "intent-id": run["intent-id"],
                "contract-revision-id": contract["contract-revision-id"],
                "contract-hash": contract["contract-hash"],
                "workspace-root": run["project-workspace"],
                "goal": contract["payload"]["goal"],
                "scope": contract["payload"]["scope"],
                "out-of-scope": contract["payload"]["out_of_scope"],
                "acceptance-criteria": contract["payload"]["acceptance_criteria"],
                "owner-change-request": change_input["content"],
                "verified-work-packages": verified_summary,
                "constraints": {
                    "allowed-path-rule": "workspace-relative globs only",
                    "forbidden-paths": DEFAULT_WP_FORBIDDEN_PATHS,
                    "max-work-packages": 6,
                },
            }
            package["package-hash"] = hash_json(package)
            result = decision.adapter.invoke(
                role=decision.adapter_role,
                context_package=package,
                output_schema=EXECUTION_PLAN_SCHEMA,
                instruction=(
                    "The owner tested the delivered result and requested the change "
                    "quoted in owner-change-request. The contract and its acceptance "
                    "criteria are frozen and already covered by the verified work "
                    "packages listed; do not re-plan them. Produce only the small "
                    "additional work packages that implement the requested change, "
                    "with concrete verification commands runnable inside the "
                    "workspace. If the change would require widening the contract "
                    "scope, return no work packages." + VERIFICATION_COMMAND_RULE
                ),
            )
            if result.ok and result.normalized:
                errors = self._plan_errors(result.normalized, None)
                if not errors:
                    plan = result.normalized
                    planner_meta = {
                        "source": "ENGINE",
                        "engine-id": decision.engine_id,
                        "invocation-id": result.invocation_id,
                    }
            else:
                errors = [(result.failure or {}).get("failure-code", "ENGINE_FAILURE")]
        except Exception as exc:  # fail-closed: planning problems block, never guess
            errors = [str(exc)]
        if plan is None:
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": "CHANGE_PLAN_REJECTED",
                "blocked-from-state": "PLANNED",
                "change-input-id": input_id,
                "errors": errors,
                "resolution-condition": "OWNER_DECISION_REQUIRED",
            }
            run["blocker"] = blocker
            run["next-action"] = "OWNER_DECISION_REQUIRED"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "project-execute.experimental.v1"},
                payload={"blocker": blocker},
                to_state="BLOCKED",
            )
            return {"run": self.run_store.get(run_id), "new-work-packages": []}
        new_records = self._persist_plan(
            run, contract, envelope, plan, offset=len(records)
        )
        merged_parked = {
            entry.get("criterion_id"): entry for entry in run.get("parked-criteria", [])
        }
        for entry in plan.get("owner_parked_criteria", []):
            merged_parked.setdefault(entry.get("criterion_id"), entry)
        run["parked-criteria"] = list(merged_parked.values())
        for record in new_records:
            states[record["wp-id"]] = {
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
        run["work-packages"] = states
        run["pending-change-input-id"] = None
        run["next-action"] = "EXECUTE"
        self._emit(
            run,
            "RUN_PLANNED",
            actor={"type": "core", "id": "project-execute.experimental.v1"},
            payload={
                "planning-mode": "OWNER_RESULT_CHANGE",
                "change-input-id": input_id,
                "work-package-count": len(new_records),
                "planner": planner_meta,
            },
        )
        return {"run": self.run_store.get(run_id), "new-work-packages": new_records}

    # -------------------------------------------------------------- resume

    def resume(self, run_id: str) -> dict[str, Any]:
        """Restart recovery: verify the ledger and continue from stored truth."""

        run = self._get_run(run_id)
        chain = self.ledger.verify(run_id)
        if not chain.valid:
            raise InvalidTransitionError(f"Execution ledger invalid: {chain.error}")
        if run["current-state"] in TERMINAL_EXECUTION_STATES:
            raise InvalidTransitionError("A terminal execution run is not resumable")
        if run["current-state"] == "AWAITING_OWNER_RESULT_TEST":
            return {"run": run, "resume-type": "AWAITING_OWNER_RESULT_TEST"}
        if run["current-state"] == "APPROVED":
            return {"run": run, "resume-type": "PLAN_REQUIRED"}
        if (
            run["current-state"] == "PLANNED"
            and run.get("next-action") == "PLAN_EXECUTION_CHANGE"
        ):
            return {"run": run, "resume-type": "PLAN_CHANGE_REQUIRED"}
        if (
            run["current-state"] == "BLOCKED"
            and run.get("next-action") == "REPLAN_BLOCKED"
        ):
            return {"run": run, "resume-type": "REPLAN_BLOCKED"}
        if run["current-state"] in {"PLANNED", "RUNNING", "VERIFYING", "BLOCKED"}:
            if run["current-state"] in {"RUNNING", "VERIFYING"}:
                # The process died mid-flight; recovery re-enters through PLANNED.
                run["current-state"] = "BLOCKED"
                run["blocker"] = {
                    "blocker-id": new_id("blocker"),
                    "blocker-reason": "PROCESS_INTERRUPTED",
                    "blocked-from-state": "RUNNING",
                    "resolution-condition": "AUTOMATIC_RECOVERY",
                }
                self.run_store.save_projection(run)
            return {"run": run, "resume-type": "EXECUTE", "resumed": True}
        raise InvalidTransitionError(f"Unrecoverable execution state: {run['current-state']}")
