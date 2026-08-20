"""Experimental orchestration core for intent-to-receipt project bootstrap runs."""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable

from .checkpoints import CheckpointManager
from .contracts import (
    UNDERSTANDING_SCHEMA,
    blocking_questions,
    build_context_package,
    normalize_understanding_semantics,
    validate_understanding,
)
from .engines import CodexAdapter, EngineAdapter, EngineRegistry, MockAdapter
from .errors import (
    CheckpointValidationError,
    EngineInvocationError,
    ExistingProjectError,
    InvalidTransitionError,
    RecordIntegrityError,
    WorkspaceBoundaryError,
)
from .events import EventLedger
from .registry import NavigationManifest, SkillRegistry
from .settings import SettingsStore
from .skills import ProjectBootstrapSkill
from .state import RuntimePaths
from .stores import (
    DisabledMemoryStore,
    FileApprovalStore,
    FileCheckpointStore,
    FileReceiptStore,
    FileRunStore,
)
from .util import contract_hash, hash_json, hash_text, new_id, normalize_path, utc_now
from .verification import BootstrapVerifier


TERMINAL_STATES = {"COMPLETE", "FAILED", "CANCELLED", "SUPERSEDED"}
RESUME_PRE_EXECUTION_UNBLOCK = "PRE_EXECUTION_UNBLOCK"
RESUME_CHECKPOINT = "CHECKPOINT_RESUME"
RESUME_NOT_RESUMABLE = "NOT_RESUMABLE"
CONTINUE_CURRENT_STATE = "CONTINUE_CURRENT_STATE"
STANDARD_EXECUTION_ACTIONS = (
    "workspace-read",
    "workspace-write-approved-set",
    "workspace-create-directory-approved-set",
    "runtime-owned-artifact-repair",
    "local-build-test-lint-format-static-analysis",
    "approved-local-subprocess",
    "approved-local-project-tool",
    "git-read",
    "git-local-commit-if-contracted",
    "test-fix-test-loop",
    "selected-engine-adapter-use",
)
FORBIDDEN_EXECUTION_ACTIONS = (
    "write-outside-approved-root",
    "push",
    "remote-push",
    "remote-mutation",
    "pull-request-or-merge",
    "deploy-or-release",
    "deploy",
    "publication",
    "external-account",
    "payment-or-purchase",
    "unapproved-cloud-service",
    "credential-or-secret-change",
    "system-wide-install-or-configuration",
    "persistent-policy-or-memory-elevation",
    "fusion-write-or-apply",
    "nc-transfer",
    "cnc-control",
    "machine-movement",
    "production-start",
    "irreversible-external-action",
)
RUN_ID_PATTERN = re.compile(r"run-[A-Za-z0-9][A-Za-z0-9-]*\Z")
SAFE_PRE_EXECUTION_TARGETS = {
    "INTENT_REGISTERED": "UNDERSTANDING",
    "UNDERSTANDING": "UNDERSTANDING",
    "AWAITING_OWNER_APPROVAL": "AWAITING_OWNER_APPROVAL",
    "APPROVED": "APPROVED",
    "PLANNED": "APPROVED",
}
ENGINE_RESOLUTION_GUARDS = {
    "UNDERSTANDING_ADAPTER",
    "CONTRACT_SCHEMA",
    "ENGINE_CAPABILITY",
}
NON_RECOVERABLE_BLOCKERS = {
    "OWNER_REJECTED_REVISION",
    "WORKSPACE_WRITE_REJECTED",
    "WORKSPACE_BOUNDARY_DENIED",
}
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"INTENT_REGISTERED", "CANCELLED"},
    "INTENT_REGISTERED": {"UNDERSTANDING", "BLOCKED", "CANCELLED", "SUPERSEDED"},
    "UNDERSTANDING": {"AWAITING_OWNER_APPROVAL", "BLOCKED", "CANCELLED", "SUPERSEDED"},
    "AWAITING_OWNER_APPROVAL": {"APPROVED", "UNDERSTANDING", "BLOCKED", "CANCELLED", "SUPERSEDED"},
    "APPROVED": {"PLANNED", "UNDERSTANDING", "BLOCKED", "CANCELLED", "SUPERSEDED"},
    "PLANNED": {"RUNNING", "UNDERSTANDING", "BLOCKED", "CANCELLED", "SUPERSEDED"},
    "RUNNING": {"VERIFYING", "FAILED", "BLOCKED", "CANCELLED"},
    "VERIFYING": {"COMPLETE", "VERIFICATION_FAILED", "FAILED", "BLOCKED", "CANCELLED"},
    "VERIFICATION_FAILED": {"PLANNED", "UNDERSTANDING", "FAILED", "BLOCKED", "CANCELLED", "SUPERSEDED"},
    "BLOCKED": {"UNDERSTANDING", "AWAITING_OWNER_APPROVAL", "APPROVED", "PLANNED", "FAILED", "CANCELLED", "SUPERSEDED"},
    "COMPLETE": set(),
    "FAILED": set(),
    "CANCELLED": set(),
    "SUPERSEDED": set(),
}


class KimRuntime:
    def __init__(
        self,
        *,
        repo_root: Path,
        paths: RuntimePaths,
        adapter: EngineAdapter,
        engine_id: str,
    ) -> None:
        self.repo_root = repo_root.resolve(strict=False)
        self.paths = paths
        self.run_store = FileRunStore(paths)
        self.approval_store = FileApprovalStore(paths)
        self.receipt_store = FileReceiptStore(paths)
        self.checkpoint_store = FileCheckpointStore(paths)
        self.memory_store = DisabledMemoryStore()
        self.ledger = EventLedger(paths)
        self.skill_registry = SkillRegistry()
        self.navigation_manifest = NavigationManifest()
        self.settings = SettingsStore(paths)
        self.adapter = adapter
        self.engine_id = engine_id
        self.engines = EngineRegistry({engine_id: adapter})
        self.skill = ProjectBootstrapSkill(self.repo_root, paths.root)
        self.checkpoints = CheckpointManager(
            self.run_store,
            self.approval_store,
            self.checkpoint_store,
            self.ledger,
        )
        self.verifier = BootstrapVerifier(adapter)
        self._progress_observer: Callable[[dict[str, Any]], None] | None = None

    def set_progress_observer(
        self, observer: Callable[[dict[str, Any]], None] | None
    ) -> Callable[[dict[str, Any]], None] | None:
        """Install an ephemeral observer; no progress notification is persisted."""

        previous = self._progress_observer
        self._progress_observer = observer
        return previous

    def _notify_progress(
        self,
        phase: str,
        run: dict[str, Any],
        *,
        context_id: str | None = None,
    ) -> None:
        observer = self._progress_observer
        if observer is None:
            return
        try:
            observer(
                {
                    "phase": phase,
                    "run-id": run.get("run-id"),
                    "state": run.get("current-state"),
                    "engine": self.engine_id,
                    "context-id": context_id,
                }
            )
        except Exception:
            # UI observability must never change runtime semantics.
            return

    @classmethod
    def create(
        cls,
        repo_root: Path,
        *,
        state_root: Path | None = None,
        adapter: EngineAdapter | None = None,
        use_mock: bool = False,
        mock_verification_result: str = "PASS",
    ) -> "KimRuntime":
        paths = RuntimePaths.create(state_root)
        if adapter is not None:
            selected = adapter
            engine_id = adapter.detect().engine_id
        elif use_mock:
            selected = MockAdapter(mock_verification_result)
            engine_id = "mock"
        else:
            selected = CodexAdapter(paths, repo_root)
            engine_id = "codex"
        return cls(repo_root=repo_root, paths=paths, adapter=selected, engine_id=engine_id)

    def _save_event_projection(self, run: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        run["event-cursor"] = event["sequence"]
        run["event-chain-head"] = event["event-hash"]
        run["last-event"] = event["event-type"]
        run["updated-at"] = event["timestamp"]
        if event.get("to-state"):
            run["current-state"] = event["to-state"]
        self.run_store.save_projection(run)
        return event

    def _emit(
        self,
        run: dict[str, Any],
        event_type: str,
        *,
        actor: dict[str, str],
        payload: dict[str, Any],
        to_state: str | None = None,
        causation_id: str | None = None,
        contract_revision_id: str | None = None,
        artifact_refs: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        current = run["current-state"]
        if to_state and to_state != current:
            if to_state not in ALLOWED_TRANSITIONS.get(current, set()):
                raise InvalidTransitionError(f"Forbidden transition: {current} -> {to_state}")
        event = self.ledger.append(
            run_id=run["run-id"],
            intent_id=run["intent-id"],
            event_type=event_type,
            actor=actor,
            payload=payload,
            causation_id=causation_id,
            from_state=current,
            to_state=to_state,
            contract_revision_id=contract_revision_id or run.get("contract-revision-id"),
            artifact_refs=artifact_refs,
        )
        return self._save_event_projection(run, event)

    def create_project_run(self, intent_content: dict[str, Any]) -> dict[str, Any]:
        required = {"project-purpose", "requested-workspace", "constraints", "actor-label"}
        missing = sorted(required - set(intent_content))
        if missing:
            raise ValueError(f"Missing intent fields: {', '.join(missing)}")
        workspace = normalize_path(str(intent_content["requested-workspace"]))
        existing_project = bool(intent_content.get("existing-project"))
        self.skill.validate_workspace(workspace, existing_project=existing_project)
        intent_id = new_id("intent")
        run_id = new_id("run")
        skill = self.skill_registry.get("project.bootstrap.v1")
        content = deepcopy(intent_content)
        content["normalized-workspace"] = str(workspace)
        content["existing-project"] = existing_project
        if existing_project:
            # Read-only inventory of what already exists, recorded in the
            # immutable intent so UNDERSTANDING grounds the contract in it.
            content["workspace-inventory"] = self.skill.workspace_inventory(workspace)
        content.setdefault("project-name", workspace.name)
        content.setdefault("known-constraints", content.get("constraints", []))
        content.setdefault("risk-level", "STANDARD")
        content.setdefault("desired-engine", self.engine_id)
        content.setdefault("technical-environment", "Not specified")
        content.setdefault("additional-context", "")
        content.setdefault("git-init-requested", False)
        if content["desired-engine"] != self.engine_id:
            raise ValueError(
                f"Engine {content['desired-engine']} has no implemented v0.1 adapter; use {self.engine_id}"
            )
        intent = {
            "intent-id": intent_id,
            "run-id": run_id,
            "record-version": "1.0.0-experimental",
            "content": content,
            "content-hash": hash_json(content),
            "recorded-at": utc_now(),
            "mode": "EXPERIMENTAL",
        }
        intent["record-hash"] = hash_json(intent)
        now = utc_now()
        run: dict[str, Any] = {
            "run-id": run_id,
            "intent-id": intent_id,
            "skill-id": skill["skill-id"],
            "skill-version": skill["skill-version"],
            "skill-contract-hash": skill["contract-hash"],
            "skill-definition-status": skill["definition-status"],
            "runtime-skill-status": skill["runtime-status"],
            "mode": "EXPERIMENTAL",
            "current-state": "DRAFT",
            "project-name": content["project-name"],
            "project-workspace": str(workspace),
            "existing-project": existing_project,
            "engine": self.engine_id,
            "contract-revision-id": None,
            "approved-contract-revision-id": None,
            "experimental-approval-action-id": None,
            "execution-envelope-id": None,
            "last-execution-envelope-id": None,
            "execution-envelope-effective-status": "INACTIVE",
            "understanding-producer": {
                "adapter-id": None,
                "adapter-version": None,
                "engine-identity": None,
                "context-package-id": None,
            },
            "executor": None,
            "verifier": None,
            "event-cursor": 0,
            "event-chain-head": "GENESIS",
            "latest-verified-checkpoint-id": None,
            "verification-status": "NOT_STARTED",
            "artifacts": [],
            "blocker": None,
            "next-action": "REGISTER_INTENT",
            "created-at": now,
            "updated-at": now,
            "started-at": now,
            "ended-at": None,
            "formal-owner-signing": "NOT IMPLEMENTED",
            "persistent-governing-memory": "DISABLED",
        }
        self.run_store.create(run)
        self._emit(
            run,
            "RUN_DRAFTED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            payload={"mode": "EXPERIMENTAL", "skill-contract-hash": skill["contract-hash"]},
        )
        self.run_store.save_intent(run_id, intent)
        run["next-action"] = "START_UNDERSTANDING"
        self._emit(
            run,
            "INTENT_REGISTERED",
            actor={"type": "human", "id": content["actor-label"]},
            payload={"intent-hash": intent["content-hash"], "immutable": True},
            to_state="INTENT_REGISTERED",
        )
        self._emit(
            run,
            "UNDERSTANDING_STARTED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            payload={"execution-authority": False, "mode": "EXPERIMENTAL"},
            to_state="UNDERSTANDING",
        )
        return self._generate_contract(run, parent=None, human_inputs=[], reason="Initial understanding")

    def _save_invocation_summary(self, run: dict[str, Any], result: Any) -> None:
        record = {
            "invocation-id": result.invocation_id,
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "role": result.role,
            "context-package-id": result.context_package_id,
            "ok": result.ok,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "exit-code": result.exit_code,
            "failure": result.failure,
            "provenance": result.provenance,
            "normalized-result-hash": hash_json(result.normalized) if result.normalized is not None else None,
        }
        self.run_store.save_invocation(run["run-id"], record)

    def _adapter_failure_message(self, run: dict[str, Any], result: Any, *, phase: str) -> str:
        failure = result.failure or {}
        code = failure.get("failure-code", "UNKNOWN_ADAPTER_FAILURE")
        causes = {
            "ENGINE_STDIN_NOT_UTF8": "Codex kunde inte läsa prompten som UTF-8.",
            "ENGINE_UTF8_TRANSCODE_FAILED": "UTF-8-konverteringen i Codex-adaptern misslyckades.",
            "ENGINE_NONZERO_EXIT": "Codex CLI avslutades med ett fel.",
            "ENGINE_TIMEOUT": "Codex CLI hann inte slutföra anropet inom tidsgränsen.",
            "ENGINE_LAUNCH_FAILED": "Codex CLI kunde inte startas.",
            "CAPABILITY_UNSUPPORTED": "Codex-adaptern stöder inte den begärda fasen.",
            "RESULT_NORMALIZATION_FAILED": "Codex-svaret kunde inte normaliseras till kontraktet.",
        }
        cause = causes.get(code, "Adaptern kunde inte slutföra anropet.")
        return (
            "Körningen blockerades säkert.\n"
            f"Run-id: {run['run-id']}\n"
            f"Fas: {phase}\n"
            f"Adapter: {self.adapter.adapter_id}\n"
            f"Orsak: {cause} ({code})\n"
            "Run-state har sparats som BLOCKED och teknisk stderr finns kvar i invocation-evidence.\n"
            "Nästa steg: välj 'Visa aktiva körningar', åtgärda orsaken och återuppta först därefter."
        )

    def _generate_contract(
        self,
        run: dict[str, Any],
        *,
        parent: dict[str, Any] | None,
        human_inputs: list[dict[str, Any]],
        reason: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        if run["current-state"] != "UNDERSTANDING":
            raise InvalidTransitionError("Contract generation requires UNDERSTANDING state")
        intent = self.run_store.get_intent(run["run-id"])
        capability = self.adapter.detect()
        selection_payload = {
            "selection-role": "UNDERSTANDING",
            "adapter-id": self.adapter.adapter_id,
            "adapter-version": self.adapter.adapter_version,
            "engine-identity": {
                "engine-family": capability.engine_id,
                "client-version": capability.client_version,
                "model-id": "UNKNOWN",
                "model-version": "UNKNOWN",
            },
            "formal-authority": False,
        }
        selection = self._emit(
            run,
            "ADAPTER_SELECTED",
            actor={"type": "core", "id": "engine-registry.experimental.v1"},
            payload=selection_payload,
        )
        context = build_context_package(
            role="UNDERSTANDING",
            run=run,
            intent=intent,
            adapter_id=self.adapter.adapter_id,
            adapter_version=self.adapter.adapter_version,
            supplemental_inputs=human_inputs,
            contract=parent,
            extra={
                "selection-event-id": selection["event-id"],
                "previous-contract": parent,
                "revision-reason": reason,
            },
        )
        self._notify_progress(
            "UNDERSTANDING", run, context_id=context["context-package-id"]
        )
        result = self.adapter.invoke(
            role="UNDERSTANDING",
            context_package=context,
            output_schema=UNDERSTANDING_SCHEMA,
            instruction=(
                "Create one complete proposed understanding contract for a new project. Ask a decisive question "
                "only when the answer changes the goal, scope, important product behavior, safety/risk, acceptance "
                "criteria, or an irreversible owner choice. Select safe reversible technical defaults without asking "
                "the owner. Never turn workspace-write authority, execution approval, memory elevation, policy "
                "activation, or verification authority into a project question; list those as future_system_gates. "
                "Include the exact normalized workspace root, keep high-risk or external actions out of scope, do not "
                "claim owner authority, and use supplemental inputs exactly when present. "
                "The owner reads this contract in Swedish: write all owner-facing text (goal, scope, out_of_scope, "
                "acceptance criteria rules, risks, questions, assumptions, default rationales) in Swedish; keep "
                "identifiers, paths and commands as-is."
            ),
        )
        self._save_invocation_summary(run, result)
        if not result.ok or result.normalized is None:
            failure_code = (result.failure or {}).get(
                "failure-code", "UNDERSTANDING_ADAPTER_FAILED"
            )
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": failure_code,
                "blocked-from-state": "UNDERSTANDING",
                "blocked-at-event-cursor": run["event-cursor"] + 1,
                "execution-started": False,
                "verified-checkpoint-id": None,
                "missing-or-failed-guard": "UNDERSTANDING_ADAPTER",
                "resolution-condition": "A compatible engine invocation must succeed",
            }
            run["blocker"] = blocker
            run["next-action"] = "RESOLVE_ENGINE_FAILURE"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                payload={"blocker": blocker, "failure": result.failure},
                to_state="BLOCKED",
            )
            raise EngineInvocationError(
                self._adapter_failure_message(run, result, phase="UNDERSTANDING")
            )
        normalized, semantic_corrections = normalize_understanding_semantics(
            result.normalized,
            workspace_root=run["project-workspace"],
            inherited_payload=parent["payload"] if parent else None,
        )
        errors = validate_understanding(normalized)
        if errors:
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": "UNDERSTANDING_SCHEMA_INVALID",
                "blocked-from-state": "UNDERSTANDING",
                "blocked-at-event-cursor": run["event-cursor"] + 1,
                "execution-started": False,
                "verified-checkpoint-id": None,
                "missing-or-failed-guard": "CONTRACT_SCHEMA",
                "resolution-condition": "Engine must return a complete normalized contract",
            }
            run["blocker"] = blocker
            run["next-action"] = "RESOLVE_ENGINE_FAILURE"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "contract-normalizer.experimental.v1"},
                payload={"blocker": blocker, "errors": errors},
                to_state="BLOCKED",
            )
            raise EngineInvocationError("; ".join(errors))

        number = (parent["revision-number"] + 1) if parent else 1
        contract_id = revision_id or f"contract-{run['run-id']}-r{number}"
        record: dict[str, Any] = {
            "contract-revision-id": contract_id,
            "revision-number": number,
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": run["skill-id"],
            "skill-version": run["skill-version"],
            "parent-revision-id": parent["contract-revision-id"] if parent else None,
            "change-reason": reason,
            "producer": result.provenance,
            "created-at": utc_now(),
            "human-input-refs": [
                {"input-id": item["input-id"], "content-hash": item["content-hash"]}
                for item in human_inputs
            ],
            "payload": normalized,
            "semantic-corrections": semantic_corrections,
            "status": "PROPOSED",
            "mode": "EXPERIMENTAL",
        }
        record["contract-hash"] = contract_hash(record)
        record["record-hash"] = hash_json(record)
        self.run_store.save_contract(run["run-id"], record)
        run["contract-revision-id"] = contract_id
        # Persist the recovery instruction in the same projection update as the
        # immutable creation event.  This removes the former crash window where
        # the ledger proved that a revision existed while the projection still
        # said START_UNDERSTANDING.
        run["next-action"] = "FINALIZE_CONTRACT_REVISION"
        run["understanding-producer"] = {
            "adapter-id": self.adapter.adapter_id,
            "adapter-version": self.adapter.adapter_version,
            "engine-identity": {
                "provider": result.provenance.get("provider", "UNKNOWN"),
                "engine-family": result.provenance.get("engine-family", capability.engine_id),
                "model-id": result.provenance.get("model-id", "UNKNOWN"),
                "model-version": result.provenance.get("model-version", "UNKNOWN"),
                "client-version": result.provenance.get("client-version", capability.client_version),
            },
            "context-package-id": context["context-package-id"],
        }
        created = self._emit(
            run,
            "CONTRACT_REVISION_CREATED",
            actor={"type": "adapter", "id": self.adapter.adapter_id},
            payload={
                "revision-number": number,
                "contract-hash": record["contract-hash"],
                "human-input-refs": record["human-input-refs"],
                "mode": "EXPERIMENTAL",
            },
            contract_revision_id=contract_id,
        )
        return self._finalize_contract_revision(run, record, creation_event=created)

    def _finalize_contract_revision(
        self,
        run: dict[str, Any],
        record: dict[str, Any],
        *,
        creation_event: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Project one immutable revision to its deterministic owner/system gate."""

        events = self.ledger.read(run["run-id"], verify=True)
        creation_events = [
            event
            for event in events
            if event.get("event-type") == "CONTRACT_REVISION_CREATED"
            and event.get("contract-revision-id") == record["contract-revision-id"]
            and event.get("payload", {}).get("contract-hash") == record["contract-hash"]
        ]
        if len(creation_events) != 1:
            raise InvalidTransitionError(
                "Contract finalization requires exactly one immutable creation event"
            )
        created = creation_event or creation_events[0]
        parent_id = record.get("parent-revision-id")
        if parent_id:
            links = [
                event
                for event in events
                if event.get("event-type") == "CONTRACT_REVISION_LINKED"
                and event.get("payload", {}).get("new-revision-id")
                == record["contract-revision-id"]
            ]
            if not links:
                self._emit(
                    run,
                    "CONTRACT_REVISION_LINKED",
                    actor={"type": "core", "id": "contract-store.experimental.v1"},
                    causation_id=created["event-id"],
                    payload={
                        "parent-revision-id": parent_id,
                        "new-revision-id": record["contract-revision-id"],
                        "relation": "SUPERSEDING_PROPOSAL",
                    },
                    contract_revision_id=record["contract-revision-id"],
                )
            elif len(links) != 1:
                raise InvalidTransitionError("Contract revision has duplicate link evidence")

        unresolved = blocking_questions(record["payload"])
        if unresolved:
            run["next-action"] = "ANSWER_DECISIVE_QUESTIONS"
            self.run_store.save_projection(run)
        else:
            existing_requests = [
                event
                for event in self.ledger.read(run["run-id"], verify=True)
                if event.get("event-type") == "EXPERIMENTAL.APPROVAL_REQUESTED"
                and event.get("contract-revision-id") == record["contract-revision-id"]
                and event.get("payload", {}).get("exact-hash") == record["contract-hash"]
            ]
            if existing_requests:
                if len(existing_requests) != 1:
                    raise InvalidTransitionError("Contract revision has duplicate approval requests")
                return record
            run["next-action"] = "EXPERIMENTAL_CONTRACT_DECISION"
            self._emit(
                run,
                "EXPERIMENTAL.APPROVAL_REQUESTED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                payload={
                    "subject": record["contract-revision-id"],
                    "exact-hash": record["contract-hash"],
                    "formal-gate": "NOT_IMPLEMENTED",
                    "notice": "Experimental approval — not cryptographically owner-signed",
                },
                to_state="AWAITING_OWNER_APPROVAL",
                contract_revision_id=record["contract-revision-id"],
            )
            self._notify_progress("WAITING_FOR_OWNER", run)
        return record

    def _human_input(
        self,
        run: dict[str, Any],
        *,
        actor_label: str,
        content: str,
        target_revision_id: str,
        question_id: str | None,
        causation_id: str,
    ) -> dict[str, Any]:
        input_record = {
            "input-id": new_id("input"),
            "actor-identity": actor_label,
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "received-at": utc_now(),
            "source-context-id": "kim-os-launcher.experimental.v0.1",
            "question-id": question_id,
            "content": content,
            "content-hash": hash_text(content),
            "causation-or-reference-id": causation_id,
            "used-by-contract-revision-id": target_revision_id,
            "mode": "EXPERIMENTAL",
        }
        self.run_store.save_human_input(run["run-id"], input_record)
        self._emit(
            run,
            "HUMAN_INPUT_RECORDED",
            actor={"type": "human", "id": actor_label},
            payload={
                "input-id": input_record["input-id"],
                "content-hash": input_record["content-hash"],
                "used-by-contract-revision-id": target_revision_id,
            },
        )
        return input_record

    def answer_decisive_questions(
        self, run_id: str, actor_label: str, answers: dict[str, str]
    ) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] != "UNDERSTANDING":
            raise InvalidTransitionError("Decisive input is accepted only in UNDERSTANDING")
        parent = self.run_store.get_contract(run_id)
        questions = {item["question_id"] for item in blocking_questions(parent["payload"])}
        if not questions or questions - set(answers):
            raise ValueError("Every blocking decisive question needs an explicit answer")
        target = f"contract-{run_id}-r{parent['revision-number'] + 1}"
        human_inputs = [
            self._human_input(
                run,
                actor_label=actor_label,
                content=answer,
                target_revision_id=target,
                question_id=question_id,
                causation_id=parent["contract-revision-id"],
            )
            for question_id, answer in answers.items()
        ]
        return self._generate_contract(
            run,
            parent=parent,
            human_inputs=human_inputs,
            reason="Explicit answers to decisive questions",
            revision_id=target,
        )

    def _owner_action(
        self,
        *,
        run: dict[str, Any],
        actor_label: str,
        action: str,
        subject: dict[str, Any],
        exact_revision: str,
        exact_hash: str,
        scope: dict[str, Any],
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "action-id": new_id("xoa"),
            "record-type": "EXPERIMENTAL_OWNER_ACTION",
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "actor-label": actor_label,
            "action": action,
            "subject": subject,
            "exact-revision": exact_revision,
            "exact-hash": exact_hash,
            "timestamp": utc_now(),
            "scope": scope,
            "provenance": provenance
            or {
                "source": "KIM OS Launcher v0.1",
                "capture": "explicit local UI action",
            },
            "mode": "EXPERIMENTAL",
            "formal-owner-signing": "NOT IMPLEMENTED",
            "notice": "Experimental approval — not cryptographically owner-signed",
        }
        record["record-hash"] = hash_json(record)
        self.approval_store.append_action(record)
        self._emit(
            run,
            "EXPERIMENTAL.OWNER_ACTION_RECORDED",
            actor={"type": "human", "id": actor_label},
            payload={
                "action-id": record["action-id"],
                "action": action,
                "subject": subject,
                "exact-revision": exact_revision,
                "exact-hash": exact_hash,
                "mode": "EXPERIMENTAL",
                "formal-owner-signing": "NOT IMPLEMENTED",
            },
        )
        return record

    def approve_contract(self, run_id: str, actor_label: str) -> dict[str, Any]:
        """Legacy two-step experimental approval retained for persisted v0.1 runs."""

        run = self.run_store.get(run_id)
        if run["current-state"] != "AWAITING_OWNER_APPROVAL":
            raise InvalidTransitionError("APPROVE requires AWAITING_OWNER_APPROVAL")
        contract = self.run_store.get_contract(run_id, run["contract-revision-id"])
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="APPROVE",
            subject={"type": "UNDERSTANDING_CONTRACT", "id": contract["contract-revision-id"]},
            exact_revision=contract["contract-revision-id"],
            exact_hash=contract["contract-hash"],
            scope={"type": "run", "id": run_id, "operation": "project.bootstrap.v1"},
        )
        run["approved-contract-revision-id"] = contract["contract-revision-id"]
        run["experimental-approval-action-id"] = action["action-id"]
        run["next-action"] = "CONFIRM_WORKSPACE_WRITE"
        self._emit(
            run,
            "EXPERIMENTAL.APPROVAL_ACCEPTED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=action["action-id"],
            payload={
                "action-id": action["action-id"],
                "contract-revision-id": contract["contract-revision-id"],
                "contract-hash": contract["contract-hash"],
                "formal-gate": "NOT IMPLEMENTED",
            },
            to_state="APPROVED",
        )
        return action

    def approve_and_run(
        self, run_id: str, actor_label: str, *, git_init: bool = False
    ) -> dict[str, Any]:
        """Record the single bootstrap owner gate for the exact proposed contract and root."""

        run, intent, events = self._verified_resume_records(run_id)
        if run["current-state"] != "AWAITING_OWNER_APPROVAL":
            raise InvalidTransitionError("APPROVE_AND_RUN requires AWAITING_OWNER_APPROVAL")
        contract = self._verified_current_contract(run, events)
        if blocking_questions(contract["payload"]):
            raise InvalidTransitionError(
                "APPROVE_AND_RUN is refused while blocking decisive questions remain"
            )
        target = self.skill.validate_workspace(
            Path(run["project-workspace"]),
            existing_project=bool(run.get("existing-project")),
        )
        normalized_target = str(target)
        if contract["payload"].get("workspace_root") != normalized_target:
            raise InvalidTransitionError(
                "APPROVE_AND_RUN workspace does not match the exact contract revision"
            )
        envelope_id = new_id("envelope")
        scope = {
            "type": "approved_autonomous_bootstrap_window",
            "id": run_id,
            "operation": "project.bootstrap.v1",
            "approved-workspace-root": normalized_target,
            "write-set": [f"{ProjectBootstrapSkill.package_name}/"],
            "execution-envelope-id": envelope_id,
            "normal-actions": list(STANDARD_EXECUTION_ACTIONS),
            "denied-actions": list(FORBIDDEN_EXECUTION_ACTIONS),
            "risk-class": intent["content"].get("risk-level", "STANDARD"),
            "runtime-safety-profile": "EXPERIMENTAL_SAFE_LOCAL_BOOTSTRAP",
        }
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="APPROVE_AND_RUN",
            subject={"type": "UNDERSTANDING_CONTRACT", "id": contract["contract-revision-id"]},
            exact_revision=contract["contract-revision-id"],
            exact_hash=contract["contract-hash"],
            scope=scope,
        )
        run["approved-contract-revision-id"] = contract["contract-revision-id"]
        run["experimental-approval-action-id"] = action["action-id"]
        envelope = {
            "envelope-id": envelope_id,
            "envelope-type": "PREAUTHORIZED_EXECUTION_ENVELOPE",
            "run-id": run_id,
            "intent-id": run["intent-id"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "approved-workspace-root": normalized_target,
            "write-set": scope["write-set"],
            "risk-class": scope["risk-class"],
            "allowed-action-classes": list(STANDARD_EXECUTION_ACTIONS),
            "forbidden-action-classes": list(FORBIDDEN_EXECUTION_ACTIONS),
            "owner-approval-action-id": action["action-id"],
            "workspace-confirmation-action-id": action["action-id"],
            "execution-lifetime": {
                "starts-at": "APPROVAL_ACCEPTED",
                "ends-at": "RUN_TERMINAL_OR_REVOKED",
            },
            "os-elevation": {
                "status": "NOT_REQUIRED_BY_CURRENT_RUNTIME_PLAN",
                "scope": None,
            },
            "status": "ACTIVE",
            "created-at": utc_now(),
        }
        envelope["record-hash"] = hash_json(envelope)
        self.run_store.save_execution_envelope(run_id, envelope)
        run["execution-envelope-id"] = envelope_id
        run["last-execution-envelope-id"] = envelope_id
        run["execution-envelope-effective-status"] = "ACTIVE"
        self.adapter.configure_execution_profile(envelope)
        # The one action binds both the contract and its exact local write boundary.
        run["workspace-confirmation-action-id"] = action["action-id"]
        run["git-init-confirmed"] = git_init
        run["next-action"] = "EXECUTE_BOOTSTRAP"
        self._emit(
            run,
            "PREAUTHORIZED_EXECUTION_ENVELOPE_ACTIVATED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=action["action-id"],
            payload={
                "execution-envelope-id": envelope_id,
                "execution-envelope-record-hash": envelope["record-hash"],
                "owner-approval-action-id": action["action-id"],
                "workspace-confirmation-action-id": action["action-id"],
                "intent-id": run["intent-id"],
                "contract-revision-id": contract["contract-revision-id"],
                "contract-hash": contract["contract-hash"],
                "approved-workspace-root": normalized_target,
                "risk-class": scope["risk-class"],
            },
        )
        self._emit(
            run,
            "EXPERIMENTAL.APPROVAL_ACCEPTED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=action["action-id"],
            payload={
                "action-id": action["action-id"],
                "action": "APPROVE_AND_RUN",
                "contract-revision-id": contract["contract-revision-id"],
                "contract-hash": contract["contract-hash"],
                "approved-workspace-root": normalized_target,
                "risk-class": scope["risk-class"],
                "formal-gate": "NOT IMPLEMENTED",
            },
            to_state="APPROVED",
        )
        return action

    def request_change(
        self,
        run_id: str,
        actor_label: str,
        change_instruction: str,
        *,
        proposed_workspace: Path | None = None,
    ) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] not in {
            "UNDERSTANDING",
            "AWAITING_OWNER_APPROVAL",
            "APPROVED",
            "PLANNED",
            "VERIFICATION_FAILED",
        }:
            raise InvalidTransitionError("REQUEST_CHANGE is not valid in the current state")
        parent = self.run_store.get_contract(run_id, run["contract-revision-id"])
        target = f"contract-{run_id}-r{parent['revision-number'] + 1}"
        input_record = self._human_input(
            run,
            actor_label=actor_label,
            content=change_instruction,
            target_revision_id=target,
            question_id=None,
            causation_id=parent["contract-revision-id"],
        )
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="REQUEST_CHANGE",
            subject={"type": "UNDERSTANDING_CONTRACT", "id": parent["contract-revision-id"]},
            exact_revision=parent["contract-revision-id"],
            exact_hash=parent["contract-hash"],
            scope={"type": "single_action", "id": parent["contract-revision-id"]},
            provenance={
                "source": "KIM OS Launcher v0.1",
                "change-reason-input-id": input_record["input-id"],
            },
        )
        if run.get("experimental-approval-action-id"):
            self._emit(
                run,
                "EXPERIMENTAL.APPROVAL_INVALIDATED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                causation_id=action["action-id"],
                payload={"invalidated-action-id": run["experimental-approval-action-id"]},
            )
            run["experimental-approval-action-id"] = None
            run["approved-contract-revision-id"] = None
            run["workspace-confirmation-action-id"] = None
        if run.get("execution-envelope-id"):
            self._deactivate_execution_envelope(
                run,
                status="REVOKED",
                reason="CONTRACT_REVISION_REQUESTED",
                causation_id=action["action-id"],
            )
        previous_workspace = run["project-workspace"]
        if proposed_workspace is not None:
            run["project-workspace"] = str(proposed_workspace)
            run["project-name"] = proposed_workspace.name
        self._emit(
            run,
            "CHANGE_REQUESTED",
            actor={"type": "human", "id": actor_label},
            causation_id=action["action-id"],
            payload={
                "decision-value": "REQUEST_CHANGE",
                "mode": "EXPERIMENTAL",
                "subject-contract-revision-id": parent["contract-revision-id"],
                "subject-contract-hash": parent["contract-hash"],
                "change-reason-input-id": input_record["input-id"],
                "requested-new-revision-id": target,
                "previous-workspace-root": previous_workspace,
                "proposed-workspace-root": run["project-workspace"],
            },
            to_state="UNDERSTANDING",
        )
        run["next-action"] = "GENERATE_REVISED_CONTRACT"
        return self._generate_contract(
            run,
            parent=parent,
            human_inputs=[input_record],
            reason=change_instruction,
            revision_id=target,
        )

    def reject_contract(self, run_id: str, actor_label: str) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] not in {"UNDERSTANDING", "AWAITING_OWNER_APPROVAL"}:
            raise InvalidTransitionError("REJECT requires an active UNDERSTANDING contract")
        contract = self.run_store.get_contract(run_id, run["contract-revision-id"])
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="REJECT",
            subject={"type": "UNDERSTANDING_CONTRACT", "id": contract["contract-revision-id"]},
            exact_revision=contract["contract-revision-id"],
            exact_hash=contract["contract-hash"],
            scope={"type": "single_action", "id": contract["contract-revision-id"]},
        )
        blocker = {
            "blocker-id": new_id("blocker"),
            "blocker-reason": "OWNER_REJECTED_REVISION",
            "blocked-from-state": run["current-state"],
            "blocked-at-event-cursor": run["event-cursor"] + 2,
            "execution-started": False,
            "verified-checkpoint-id": None,
            "missing-or-failed-guard": "EXPERIMENTAL_CONTRACT_ACCEPTANCE",
            "resolution-condition": "Explicit CANCEL or SUPERSEDE only",
        }
        run["blocker"] = blocker
        run["next-action"] = "CANCEL_OR_SUPERSEDE"
        self._notify_progress("BLOCKED", run)
        self._emit(
            run,
            "APPROVAL_REJECTED",
            actor={"type": "human", "id": actor_label},
            causation_id=action["action-id"],
            payload={"mode": "EXPERIMENTAL", "formal-approval": False, "action-id": action["action-id"]},
        )
        self._emit(
            run,
            "RUN_BLOCKED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=action["action-id"],
            payload={"blocker": blocker},
            to_state="BLOCKED",
        )
        return action

    def cancel_run(self, run_id: str, actor_label: str, reason: str = "Owner cancelled") -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] in TERMINAL_STATES:
            raise InvalidTransitionError("A terminal run cannot be cancelled")
        contract = None
        try:
            contract = self.run_store.get_contract(run_id, run.get("contract-revision-id"))
        except FileNotFoundError:
            pass
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="CANCEL",
            subject={"type": "RUN", "id": run_id},
            exact_revision=contract["contract-revision-id"] if contract else "NO_CONTRACT",
            exact_hash=contract["contract-hash"] if contract else hash_json({"run-id": run_id}),
            scope={"type": "run", "id": run_id},
            provenance={"source": "KIM OS Launcher v0.1", "reason": reason},
        )
        self._emit(
            run,
            "RUN_CANCEL_REQUESTED",
            actor={"type": "human", "id": actor_label},
            causation_id=action["action-id"],
            payload={"reason": reason, "mode": "EXPERIMENTAL"},
        )
        if run.get("execution-envelope-id"):
            self._deactivate_execution_envelope(
                run,
                status="REVOKED",
                reason="RUN_CANCELLED",
                causation_id=action["action-id"],
            )
        run["next-action"] = "NONE"
        run["ended-at"] = utc_now()
        self._emit(
            run,
            "RUN_CANCELLED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=action["action-id"],
            payload={"safe-stop-outcome": "No new execution step will start"},
            to_state="CANCELLED",
        )
        return action

    def confirm_workspace(
        self, run_id: str, actor_label: str, *, git_init: bool = False
    ) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] != "APPROVED":
            raise InvalidTransitionError("Workspace confirmation requires APPROVED state")
        target = self.skill.validate_workspace(
            Path(run["project-workspace"]),
            existing_project=bool(run.get("existing-project")),
        )
        contract = self.run_store.get_contract(run_id, run["approved-contract-revision-id"])
        approval = self._approval_for_run(run)
        intent = self.run_store.get_intent(run_id)
        envelope_id = new_id("envelope")
        risk_class = intent["content"].get("risk-level", "STANDARD")
        proposal = {
            "workspace-root": str(target),
            "write-set": [f"{ProjectBootstrapSkill.package_name}/"],
            "git-init": git_init,
            "git-remote": False,
            "push": False,
            "contract-hash": contract["contract-hash"],
            "execution-envelope-id": envelope_id,
            "normal-actions": list(STANDARD_EXECUTION_ACTIONS),
            "denied-actions": list(FORBIDDEN_EXECUTION_ACTIONS),
            "risk-class": risk_class,
        }
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="CONFIRM_WORKSPACE_WRITE",
            subject={"type": "WORKSPACE_WRITE_PROPOSAL", "id": str(target)},
            exact_revision=contract["contract-revision-id"],
            exact_hash=hash_json(proposal),
            scope={
                "type": "single_action",
                "id": str(target),
                "write-set": proposal["write-set"],
                "execution-envelope-id": envelope_id,
                "normal-actions": proposal["normal-actions"],
                "denied-actions": proposal["denied-actions"],
                "risk-class": risk_class,
            },
            provenance={"source": "KIM OS Launcher v0.1", "proposal": proposal},
        )
        envelope = {
            "envelope-id": envelope_id,
            "envelope-type": "PREAUTHORIZED_EXECUTION_ENVELOPE",
            "run-id": run_id,
            "intent-id": run["intent-id"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "approved-workspace-root": str(target),
            "write-set": proposal["write-set"],
            "risk-class": risk_class,
            "allowed-action-classes": list(STANDARD_EXECUTION_ACTIONS),
            "forbidden-action-classes": list(FORBIDDEN_EXECUTION_ACTIONS),
            "owner-approval-action-id": approval["action-id"],
            "workspace-confirmation-action-id": action["action-id"],
            "execution-lifetime": {
                "starts-at": "WORKSPACE_CONFIRMATION_ACCEPTED",
                "ends-at": "RUN_TERMINAL_OR_REVOKED",
            },
            "os-elevation": {
                "status": "NOT_REQUIRED_BY_CURRENT_RUNTIME_PLAN",
                "scope": None,
            },
            "status": "ACTIVE",
            "created-at": utc_now(),
        }
        envelope["record-hash"] = hash_json(envelope)
        self.run_store.save_execution_envelope(run_id, envelope)
        run["workspace-confirmation-action-id"] = action["action-id"]
        run["execution-envelope-id"] = envelope_id
        run["last-execution-envelope-id"] = envelope_id
        run["execution-envelope-effective-status"] = "ACTIVE"
        self.adapter.configure_execution_profile(envelope)
        run["git-init-confirmed"] = git_init
        run["next-action"] = "EXECUTE_BOOTSTRAP"
        self._emit(
            run,
            "PREAUTHORIZED_EXECUTION_ENVELOPE_ACTIVATED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=action["action-id"],
            payload={
                "execution-envelope-id": envelope_id,
                "execution-envelope-record-hash": envelope["record-hash"],
                "owner-approval-action-id": approval["action-id"],
                "workspace-confirmation-action-id": action["action-id"],
                "intent-id": run["intent-id"],
                "contract-revision-id": contract["contract-revision-id"],
                "contract-hash": contract["contract-hash"],
                "approved-workspace-root": str(target),
                "risk-class": risk_class,
            },
        )
        return action

    def change_workspace_proposal(
        self, run_id: str, actor_label: str, requested_workspace: str
    ) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] not in {
            "UNDERSTANDING",
            "AWAITING_OWNER_APPROVAL",
            "APPROVED",
        }:
            raise InvalidTransitionError("Workspace proposal change requires a proposed contract")
        normalized = self.skill.validate_workspace(normalize_path(requested_workspace))
        return self.request_change(
            run_id,
            actor_label,
            f"Change the project workspace proposal to this exact normalized path: {normalized}",
            proposed_workspace=normalized,
        )

    def reject_workspace_proposal(self, run_id: str, actor_label: str) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] != "APPROVED":
            raise InvalidTransitionError("Workspace proposal rejection requires APPROVED state")
        contract = self.run_store.get_contract(run_id, run["approved-contract-revision-id"])
        subject_material = {
            "workspace-root": run["project-workspace"],
            "contract-hash": contract["contract-hash"],
        }
        action = self._owner_action(
            run=run,
            actor_label=actor_label,
            action="REJECT",
            subject={"type": "WORKSPACE_WRITE_PROPOSAL", "id": run["project-workspace"]},
            exact_revision=contract["contract-revision-id"],
            exact_hash=hash_json(subject_material),
            scope={"type": "single_action", "id": run["project-workspace"]},
        )
        blocker = {
            "blocker-id": new_id("blocker"),
            "blocker-reason": "WORKSPACE_WRITE_REJECTED",
            "blocked-from-state": "APPROVED",
            "blocked-at-event-cursor": run["event-cursor"] + 1,
            "execution-started": False,
            "verified-checkpoint-id": None,
            "missing-or-failed-guard": "WORKSPACE_WRITE_CONFIRMATION",
            "resolution-condition": "Explicit CANCEL or SUPERSEDE",
        }
        run["blocker"] = blocker
        run["next-action"] = "CANCEL_OR_SUPERSEDE"
        self._emit(
            run,
            "RUN_BLOCKED",
            actor={"type": "core", "id": "workspace-guard.experimental.v1"},
            causation_id=action["action-id"],
            payload={"blocker": blocker},
            to_state="BLOCKED",
        )
        return action

    def _approval_for_run(self, run: dict[str, Any]) -> dict[str, Any]:
        action_id = run.get("experimental-approval-action-id")
        for action in self.approval_store.list_actions(run["run-id"]):
            if action["action-id"] == action_id and action["action"] in {
                "APPROVE",
                "APPROVE_AND_RUN",
            }:
                return action
        raise InvalidTransitionError("Exact experimental approval action is missing")

    def _deactivate_execution_envelope(
        self,
        run: dict[str, Any],
        *,
        status: str,
        reason: str,
        causation_id: str | None = None,
    ) -> None:
        if status not in {"REVOKED", "TERMINATED"}:
            raise ValueError(f"Unsupported envelope lifecycle status: {status}")
        envelope_id = run.get("execution-envelope-id")
        if not envelope_id:
            return
        event_type = (
            "PREAUTHORIZED_EXECUTION_ENVELOPE_REVOKED"
            if status == "REVOKED"
            else "PREAUTHORIZED_EXECUTION_ENVELOPE_TERMINATED"
        )
        run["last-execution-envelope-id"] = envelope_id
        run["execution-envelope-id"] = None
        run["execution-envelope-effective-status"] = status
        self._emit(
            run,
            event_type,
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=causation_id,
            payload={"execution-envelope-id": envelope_id, "reason": reason},
        )

    def _execution_envelope_status_at(
        self, run_id: str, envelope_id: str, *, event_sequence: int | None = None
    ) -> str:
        events = self.ledger.read(run_id, verify=True)
        if event_sequence is not None:
            events = [event for event in events if event["sequence"] <= event_sequence]
        lifecycle = [
            event
            for event in events
            if event.get("payload", {}).get("execution-envelope-id") == envelope_id
            and event.get("event-type")
            in {
                "PREAUTHORIZED_EXECUTION_ENVELOPE_ACTIVATED",
                "PREAUTHORIZED_EXECUTION_ENVELOPE_REVOKED",
                "PREAUTHORIZED_EXECUTION_ENVELOPE_TERMINATED",
            }
        ]
        activations = [
            event
            for event in lifecycle
            if event.get("event-type") == "PREAUTHORIZED_EXECUTION_ENVELOPE_ACTIVATED"
        ]
        if len(activations) != 1:
            raise InvalidTransitionError(
                "Execution envelope requires exactly one immutable activation event"
            )
        status = "ACTIVE"
        for event in lifecycle:
            if event["event-type"] == "PREAUTHORIZED_EXECUTION_ENVELOPE_REVOKED":
                status = "REVOKED"
            elif event["event-type"] == "PREAUTHORIZED_EXECUTION_ENVELOPE_TERMINATED":
                status = "TERMINATED"
        return status

    def effective_execution_envelope(
        self, run_id: str, envelope_id: str
    ) -> dict[str, Any]:
        envelope = self.run_store.get_execution_envelope(run_id, envelope_id)
        return {
            **envelope,
            "effective-status": self._execution_envelope_status_at(run_id, envelope_id),
        }

    def _verified_execution_envelope(
        self,
        run: dict[str, Any],
        contract: dict[str, Any],
        approval: dict[str, Any],
        *,
        envelope_id: str | None = None,
        event_sequence: int | None = None,
        require_adapter_profile: bool = False,
    ) -> dict[str, Any]:
        envelope_id = envelope_id or run.get("execution-envelope-id")
        if not envelope_id:
            raise InvalidTransitionError("No active preauthorized execution envelope")
        if event_sequence is None and run["current-state"] in TERMINAL_STATES:
            raise InvalidTransitionError("A terminal run cannot have an active execution envelope")
        envelope = self.run_store.get_execution_envelope(run["run-id"], envelope_id)
        persisted_approvals = [
            action
            for action in self.approval_store.list_actions(run["run-id"])
            if action.get("action-id") == approval.get("action-id")
        ]
        if len(persisted_approvals) != 1 or persisted_approvals[0] != approval:
            raise InvalidTransitionError("Execution envelope approval record was substituted")
        intent = self.run_store.get_intent(run["run-id"])
        expected_risk = approval.get("scope", {}).get(
            "risk-class", intent["content"].get("risk-level", "STANDARD")
        )
        expected = {
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "approved-workspace-root": run["project-workspace"],
            "owner-approval-action-id": approval["action-id"],
            "workspace-confirmation-action-id": run.get("workspace-confirmation-action-id"),
            "risk-class": expected_risk,
        }
        if any(envelope.get(key) != value for key, value in expected.items()):
            raise InvalidTransitionError("Execution envelope binding mismatch")
        if (
            approval.get("run-id") != run["run-id"]
            or approval.get("intent-id") != run["intent-id"]
            or approval.get("exact-revision") != contract["contract-revision-id"]
            or approval.get("exact-hash") != contract["contract-hash"]
            or approval.get("mode") != "EXPERIMENTAL"
        ):
            raise InvalidTransitionError("Execution envelope approval binding mismatch")
        scope = approval.get("scope", {})
        if approval.get("action") == "APPROVE_AND_RUN" and (
            scope.get("execution-envelope-id") != envelope_id
            or scope.get("approved-workspace-root") != run["project-workspace"]
            or scope.get("write-set") != [f"{ProjectBootstrapSkill.package_name}/"]
            or scope.get("normal-actions") != list(STANDARD_EXECUTION_ACTIONS)
            or scope.get("denied-actions") != list(FORBIDDEN_EXECUTION_ACTIONS)
        ):
            raise InvalidTransitionError("Execution envelope owner-approved scope mismatch")
        if approval.get("action") == "APPROVE":
            workspace_actions = [
                action
                for action in self.approval_store.list_actions(run["run-id"])
                if action.get("action-id") == run.get("workspace-confirmation-action-id")
                and action.get("action") == "CONFIRM_WORKSPACE_WRITE"
            ]
            if len(workspace_actions) != 1:
                raise InvalidTransitionError("Execution envelope workspace action is missing")
            workspace_action = workspace_actions[0]
            proposal = workspace_action.get("provenance", {}).get("proposal", {})
            if (
                workspace_action.get("run-id") != run["run-id"]
                or workspace_action.get("intent-id") != run["intent-id"]
                or workspace_action.get("exact-revision")
                != contract["contract-revision-id"]
                or proposal.get("execution-envelope-id") != envelope_id
                or proposal.get("workspace-root") != run["project-workspace"]
                or proposal.get("write-set")
                != [f"{ProjectBootstrapSkill.package_name}/"]
                or proposal.get("normal-actions") != list(STANDARD_EXECUTION_ACTIONS)
                or proposal.get("denied-actions") != list(FORBIDDEN_EXECUTION_ACTIONS)
                or proposal.get("risk-class") != expected_risk
            ):
                raise InvalidTransitionError(
                    "Execution envelope workspace approval binding mismatch"
                )
        if (
            envelope.get("envelope-type") != "PREAUTHORIZED_EXECUTION_ENVELOPE"
            or envelope.get("status") != "ACTIVE"
            or envelope.get("allowed-action-classes") != list(STANDARD_EXECUTION_ACTIONS)
            or envelope.get("forbidden-action-classes") != list(FORBIDDEN_EXECUTION_ACTIONS)
            or envelope.get("write-set") != [f"{ProjectBootstrapSkill.package_name}/"]
            or envelope.get("execution-lifetime")
            != {
                "starts-at": (
                    "APPROVAL_ACCEPTED"
                    if approval.get("action") == "APPROVE_AND_RUN"
                    else "WORKSPACE_CONFIRMATION_ACCEPTED"
                ),
                "ends-at": "RUN_TERMINAL_OR_REVOKED",
            }
        ):
            raise InvalidTransitionError("Execution envelope scope is not canonical")
        activation = [
            event
            for event in self.ledger.read(run["run-id"], verify=True)
            if event.get("event-type") == "PREAUTHORIZED_EXECUTION_ENVELOPE_ACTIVATED"
            and event.get("payload", {}).get("execution-envelope-id") == envelope_id
        ]
        if (
            len(activation) != 1
            or activation[0].get("payload", {}).get("execution-envelope-record-hash")
            != envelope["record-hash"]
            or activation[0].get("payload", {}).get("owner-approval-action-id")
            != approval["action-id"]
            or activation[0].get("payload", {}).get("workspace-confirmation-action-id")
            != run.get("workspace-confirmation-action-id")
        ):
            raise InvalidTransitionError("Execution envelope activation binding mismatch")
        if self._execution_envelope_status_at(
            run["run-id"], envelope_id, event_sequence=event_sequence
        ) != "ACTIVE":
            raise InvalidTransitionError("Execution envelope is not effectively ACTIVE")
        if event_sequence is None and (
            run.get("execution-envelope-id") != envelope_id
            or run.get("execution-envelope-effective-status", "ACTIVE") != "ACTIVE"
        ):
            raise InvalidTransitionError("Execution envelope projection is not ACTIVE")
        if require_adapter_profile:
            expected_profile = {
                "authority": "KIM_OS",
                "execution-envelope-id": envelope["envelope-id"],
                "execution-envelope-record-hash": envelope["record-hash"],
                "run-id": envelope["run-id"],
                "intent-id": envelope["intent-id"],
                "contract-revision-id": envelope["contract-revision-id"],
                "contract-hash": envelope["contract-hash"],
                "approved-workspace-root": envelope["approved-workspace-root"],
                "write-set": envelope["write-set"],
                "risk-class": envelope["risk-class"],
                "allowed-action-classes": envelope["allowed-action-classes"],
                "forbidden-action-classes": envelope["forbidden-action-classes"],
                "engine-may-broaden-authority": False,
                "engine-approval-policy": "NO_SECOND_OWNER_LOOP_WITHIN_ENVELOPE",
            }
            if self.adapter.execution_profile() != expected_profile:
                raise InvalidTransitionError("Engine adapter execution profile broadened or mismatched")
        return envelope

    def authorize_execution_action(self, run_id: str, action_class: str) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        contract = self.run_store.get_contract(run_id, run.get("approved-contract-revision-id"))
        approval = self._approval_for_run(run)
        envelope = self._verified_execution_envelope(run, contract, approval)
        if action_class in envelope["forbidden-action-classes"]:
            return {"decision": "DENY", "reason": "SEPARATE_OWNER_GATE_REQUIRED", "envelope": envelope}
        if action_class not in envelope["allowed-action-classes"]:
            return {"decision": "DENY", "reason": "OUTSIDE_APPROVED_ENVELOPE", "envelope": envelope}
        return {"decision": "ALLOW", "reason": "PREAUTHORIZED_EXECUTION_ENVELOPE", "envelope": envelope}

    def _manifest_artifacts(self, run: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
        workspace = Path(run["project-workspace"])
        return [
            {
                **item,
                "absolute-path": str((workspace / item["relative-path"]).resolve(strict=False)),
            }
            for item in manifest["artifacts"]
        ]

    def _create_checkpoint(
        self,
        run: dict[str, Any],
        contract: dict[str, Any],
        artifacts: list[dict[str, Any]],
        verification_status: str,
    ) -> dict[str, Any]:
        approval = self._approval_for_run(run)
        envelope = self._verified_execution_envelope(
            run, contract, approval, require_adapter_profile=True
        )
        checkpoint = self.checkpoints.create_verified(
            run=run,
            contract=contract,
            execution_envelope=envelope,
            artifacts=artifacts,
            verification_status=verification_status,
        )
        checkpoint = self.checkpoints.validate(
            run["run-id"], checkpoint["checkpoint-id"]
        )
        created = self._emit(
            run,
            "CHECKPOINT_CREATED",
            actor={"type": "core", "id": "checkpoint-manager.experimental.v1"},
            payload={"checkpoint-id": checkpoint["checkpoint-id"], "checkpoint-hash": checkpoint["checkpoint-hash"]},
        )
        self._emit(
            run,
            "CHECKPOINT_VERIFIED",
            actor={"type": "core", "id": "checkpoint-manager.experimental.v1"},
            causation_id=created["event-id"],
            payload={"checkpoint-id": checkpoint["checkpoint-id"], "integrity": "PASS"},
        )
        run["latest-verified-checkpoint-id"] = checkpoint["checkpoint-id"]
        self.run_store.save_projection(run)
        return checkpoint

    def _block_post_execution_integrity_failure(
        self,
        run: dict[str, Any],
        exc: Exception,
        *,
        guard: str = "POST_EXECUTION_CHECKPOINT_INTEGRITY",
    ) -> None:
        """Persist a safe non-transient outcome after workspace writes."""

        if run.get("current-state") == "BLOCKED":
            return
        run["latest-verified-checkpoint-id"] = None
        blocker = {
            "blocker-id": new_id("blocker"),
            "blocker-reason": "POST_EXECUTION_INTEGRITY_FAILURE",
            "blocked-from-state": run["current-state"],
            "blocked-at-event-cursor": run["event-cursor"] + 2,
            "execution-started": True,
            "verified-checkpoint-id": None,
            "missing-or-failed-guard": guard,
            "resolution-condition": (
                "Preserve workspace evidence and CANCEL or SUPERSEDE; checkpoint resume is refused"
            ),
            "error-type": type(exc).__name__,
            "error": str(exc),
        }
        run["blocker"] = blocker
        run["next-action"] = "CANCEL_OR_SUPERSEDE"
        failure_event = (
            "CHECKPOINT_REJECTED"
            if guard == "POST_EXECUTION_CHECKPOINT_INTEGRITY"
            else "EXECUTION_GUARD_FAILED"
        )
        rejected = self._emit(
            run,
            failure_event,
            actor={"type": "core", "id": "checkpoint-manager.experimental.v1"},
            payload={"reason": str(exc), "guard": guard, "post-write": True},
        )
        self._emit(
            run,
            "RUN_BLOCKED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=rejected["event-id"],
            payload={"blocker": blocker},
            to_state="BLOCKED",
        )

    def execute_confirmed(self, run_id: str, *, allow_owned_resume: bool = False) -> dict[str, Any]:
        run = self.run_store.get(run_id)
        if run["current-state"] not in {"APPROVED", "PLANNED"}:
            raise InvalidTransitionError("Execution requires APPROVED or resumed PLANNED state")
        if not run.get("workspace-confirmation-action-id"):
            raise InvalidTransitionError("Workspace write is not explicitly confirmed")
        contract = self.run_store.get_contract(run_id, run["approved-contract-revision-id"])
        approval = self._approval_for_run(run)
        if approval["exact-hash"] != contract["contract-hash"]:
            raise InvalidTransitionError("Experimental approval hash does not match contract")
        if approval["action"] == "APPROVE_AND_RUN":
            scope = approval.get("scope", {})
            approved_root = scope.get("approved-workspace-root")
            if approved_root != run["project-workspace"]:
                raise InvalidTransitionError("Approved workspace root does not match the run projection")
            if scope.get("write-set") != [f"{ProjectBootstrapSkill.package_name}/"]:
                raise InvalidTransitionError("APPROVE_AND_RUN write scope is not the canonical bootstrap set")
            if run.get("workspace-confirmation-action-id") != approval["action-id"]:
                raise InvalidTransitionError("Single-gate workspace binding is inconsistent")
        envelope = self._verified_execution_envelope(run, contract, approval)
        self.adapter.configure_execution_profile(envelope)
        self._verified_execution_envelope(
            run, contract, approval, require_adapter_profile=True
        )
        if run["current-state"] == "APPROVED":
            run["executor"] = {
                "adapter-id": "core.project-bootstrap.experimental.v1",
                "adapter-version": "0.1.0",
                "engine-identity": run["understanding-producer"]["engine-identity"],
                "content-source-adapter-id": run["understanding-producer"]["adapter-id"],
            }
            capability = self.adapter.detect()
            run["verifier"] = {
                "adapter-id": self.adapter.adapter_id,
                "adapter-version": self.adapter.adapter_version,
                "engine-identity": {
                    "engine-family": capability.engine_id,
                    "model-id": "UNKNOWN",
                    "model-version": "UNKNOWN",
                    "client-version": capability.client_version,
                },
                "verification-context-id": None,
                "independence-level": "INDEPENDENCE_LEVEL_1",
            }
            self._emit(
                run,
                "ADAPTER_SELECTED",
                actor={"type": "core", "id": "engine-registry.experimental.v1"},
                payload={"selection-role": "EXECUTION", **run["executor"]},
            )
            self._emit(
                run,
                "VERIFIER_SELECTED",
                actor={"type": "core", "id": "engine-registry.experimental.v1"},
                payload={
                    "selection-role": "VERIFICATION",
                    **run["verifier"],
                    "independence-note": "Separate context; Level 2+ is not claimed",
                },
            )
            run["next-action"] = "EXECUTE_BOOTSTRAP"
            self._emit(
                run,
                "RUN_PLANNED",
                actor={"type": "core", "id": "core.project-bootstrap.experimental.v1"},
                payload={"workspace-root": run["project-workspace"], "git-init": run.get("git-init-confirmed", False)},
                to_state="PLANNED",
            )
        self._create_checkpoint(run, contract, [], "NOT_STARTED")
        self._emit(
            run,
            "AUTHORITY_REVALIDATED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            payload={
                "experimental-approval-action-id": approval["action-id"],
                "workspace-confirmation-action-id": run["workspace-confirmation-action-id"],
                "formal-authority": "NOT_IMPLEMENTED",
            },
        )
        self._emit(
            run,
            "EXECUTION_STARTED",
            actor={"type": "core", "id": "core.project-bootstrap.experimental.v1"},
            payload={"write-boundary": run["project-workspace"], "mode": "EXPERIMENTAL"},
            to_state="RUNNING",
        )
        try:
            manifest = self.skill.write_package(
                run=run,
                contract=contract,
                approval=approval,
                git_init=bool(run.get("git-init-confirmed")),
                allow_owned_resume=allow_owned_resume,
                existing_project=bool(run.get("existing-project")),
            )
        except (ExistingProjectError, WorkspaceBoundaryError) as exc:
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": "WORKSPACE_BOUNDARY_DENIED",
                "blocked-from-state": "RUNNING",
                "blocked-at-event-cursor": run["event-cursor"] + 1,
                "execution-started": True,
                "verified-checkpoint-id": run.get("latest-verified-checkpoint-id"),
                "missing-or-failed-guard": "WORKSPACE_BOUNDARY",
                "resolution-condition": "Select a new empty workspace in a future linked run",
            }
            run["blocker"] = blocker
            run["next-action"] = "CANCEL_OR_SUPERSEDE"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "workspace-guard.experimental.v1"},
                payload={"blocker": blocker, "error": str(exc)},
                to_state="BLOCKED",
            )
            raise
        try:
            envelope = self._verified_execution_envelope(
                run, contract, approval, require_adapter_profile=True
            )
        except (InvalidTransitionError, RecordIntegrityError) as exc:
            self._block_post_execution_integrity_failure(
                run, exc, guard="PREAUTHORIZED_EXECUTION_ENVELOPE_INTEGRITY"
            )
            raise
        artifacts = self._manifest_artifacts(run, manifest)
        run["artifacts"] = artifacts
        run["next-action"] = "VERIFY"
        self._emit(
            run,
            "EXECUTION_FINISHED",
            actor={"type": "core", "id": "core.project-bootstrap.experimental.v1"},
            payload={"manifest-hash": manifest["manifest-hash"], "artifact-count": len(artifacts)},
            artifact_refs=[{"id": item["artifact-id"], "hash": item["sha256"]} for item in artifacts],
        )
        try:
            checkpoint = self._create_checkpoint(run, contract, artifacts, "NOT_STARTED")
        except Exception as exc:
            self._block_post_execution_integrity_failure(run, exc)
            if isinstance(exc, CheckpointValidationError):
                raise
            raise CheckpointValidationError(
                f"Post-execution checkpoint creation failed: {exc}"
            ) from exc
        run["verification-status"] = "RUNNING"
        self._emit(
            run,
            "VERIFICATION_STARTED",
            actor={"type": "core", "id": "verification-orchestrator.experimental.v1"},
            payload={"checkpoint-id": checkpoint["checkpoint-id"], "separate-context": True},
            to_state="VERIFYING",
        )
        intent = self.run_store.get_intent(run_id)
        chain = self.ledger.verify(run_id)
        self._notify_progress("VERIFYING", run)
        verification = self.verifier.verify(
            run=run,
            intent=intent,
            contract=contract,
            manifest=manifest,
            checkpoint=checkpoint,
            approval=approval,
            approval_records=self.approval_store.list_actions(run_id),
            event_chain={
                "valid": chain.valid,
                "sequence": chain.sequence,
                "head-hash": chain.head_hash,
            },
            execution_envelope=envelope,
        )
        try:
            envelope = self._verified_execution_envelope(
                run, contract, approval, require_adapter_profile=True
            )
        except (InvalidTransitionError, RecordIntegrityError) as exc:
            self._block_post_execution_integrity_failure(
                run, exc, guard="PREAUTHORIZED_EXECUTION_ENVELOPE_INTEGRITY"
            )
            raise
        run["verification-status"] = verification["result"]
        run["verifier"] = verification["verifier"]
        self._emit(
            run,
            "VERIFICATION_COMPLETED",
            actor={"type": "verifier", "id": self.adapter.adapter_id},
            payload={
                "result": verification["result"],
                "verification-target": verification["verification-target"],
                "bootstrap-result": verification["bootstrap-result"],
                "project-implementation-status": verification["project-implementation-status"],
                "project-acceptance-criteria-status": verification[
                    "project-acceptance-criteria-status"
                ],
                "criterion-results": verification["criterion-results"],
                "independence-level": verification["verifier"]["independence-level"],
            },
        )
        try:
            receipt = self._issue_receipt(
                run, contract, checkpoint, verification, manifest, approval, envelope
            )
        except (
            InvalidTransitionError,
            RecordIntegrityError,
            CheckpointValidationError,
            OSError,
            ValueError,
        ) as exc:
            self._block_post_execution_integrity_failure(
                run, exc, guard="RECEIPT_GOVERNING_BINDINGS"
            )
            raise
        if verification["result"] == "PASS":
            run["next-action"] = "NONE"
            run["ended-at"] = utc_now()
            self._deactivate_execution_envelope(
                run,
                status="TERMINATED",
                reason="RUN_COMPLETED",
                causation_id=receipt["receipt-id"],
            )
            self._emit(
                run,
                "RUN_COMPLETED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                payload={"receipt-id": receipt["receipt-id"], "mode": "EXPERIMENTAL"},
                to_state="COMPLETE",
            )
        elif verification["result"] == "FAIL":
            run["next-action"] = "REVIEW_VERIFICATION_FAILURE"
            self._emit(
                run,
                "VERIFICATION_FAILED",
                actor={"type": "core", "id": "verification-orchestrator.experimental.v1"},
                payload={"receipt-id": receipt["receipt-id"], "failure-code": "ACCEPTANCE_NOT_MET"},
                to_state="VERIFICATION_FAILED",
            )
        else:
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": "VERIFICATION_INCONCLUSIVE",
                "blocked-from-state": "VERIFYING",
                "blocked-at-event-cursor": run["event-cursor"] + 1,
                "execution-started": True,
                "verified-checkpoint-id": checkpoint["checkpoint-id"],
                "missing-or-failed-guard": "VERIFICATION_EVIDENCE",
                "resolution-condition": "Provide sufficient immutable verification evidence",
            }
            run["blocker"] = blocker
            run["next-action"] = "RESOLVE_VERIFICATION_EVIDENCE"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "verification-orchestrator.experimental.v1"},
                payload={"blocker": blocker, "receipt-id": receipt["receipt-id"]},
                to_state="BLOCKED",
            )
        return {"run": self.run_store.get(run_id), "manifest": manifest, "receipt": receipt}

    def _issue_receipt(
        self,
        run: dict[str, Any],
        contract: dict[str, Any],
        checkpoint: dict[str, Any],
        verification: dict[str, Any],
        manifest: dict[str, Any],
        approval: dict[str, Any],
        execution_envelope: dict[str, Any],
    ) -> dict[str, Any]:
        # Receipt issuance is a fresh authority/integrity boundary.  A prior
        # execution-start check is not sufficient because immutable evidence
        # may have been substituted or broadened after workspace writes.
        execution_envelope = self._verified_execution_envelope(
            run,
            contract,
            approval,
            envelope_id=execution_envelope["envelope-id"],
            require_adapter_profile=True,
        )
        self.checkpoints.validate(run["run-id"], checkpoint["checkpoint-id"])
        chain = self.ledger.verify(run["run-id"])
        receipt: dict[str, Any] = {
            "receipt-id": new_id("rcpt"),
            "receipt-version": "1.0.0-experimental",
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": run["skill-id"],
            "skill-version": run["skill-version"],
            "skill-contract-hash": run["skill-contract-hash"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "experimental-approval-action-id": approval["action-id"],
            "experimental-approval-record-hash": approval["record-hash"],
            "execution-envelope-id": execution_envelope["envelope-id"],
            "execution-envelope-record-hash": execution_envelope["record-hash"],
            "execution-envelope-status-at-verification": "ACTIVE",
            "execution-envelope-approved-workspace-root": execution_envelope[
                "approved-workspace-root"
            ],
            "execution-envelope-risk-class": execution_envelope["risk-class"],
            "executor": run["executor"],
            "verifier": verification["verifier"],
            "verification-result": verification["result"],
            "verification-target": verification["verification-target"],
            "bootstrap-result": verification["bootstrap-result"],
            "project-implementation-status": verification["project-implementation-status"],
            "project-acceptance-criteria-status": verification[
                "project-acceptance-criteria-status"
            ],
            "project-acceptance-criteria": verification["project-acceptance-criteria"],
            "owner-result-acceptance": verification["owner-result-acceptance"],
            "criterion-results": verification["criterion-results"],
            "artifact-hashes": run["artifacts"],
            "bootstrap-manifest-hash": manifest["manifest-hash"],
            "checkpoint-id": checkpoint["checkpoint-id"],
            "checkpoint-hash": checkpoint["checkpoint-hash"],
            "event-sequence": chain.sequence,
            "event-chain-head": chain.head_hash,
            "findings": verification["findings"],
            "start": run["started-at"],
            "end": utc_now(),
            "issued-at": utc_now(),
            "mode": "EXPERIMENTAL",
            "formal-owner-signing": "NOT IMPLEMENTED",
            "persistent-governing-memory": "DISABLED",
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
                "verification-target": receipt["verification-target"],
                "project-acceptance-criteria-status": receipt[
                    "project-acceptance-criteria-status"
                ],
            },
        )
        return receipt

    def validate_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """Revalidate every governing binding named by a v0.1 receipt."""

        supplied = receipt.get("integrity-hash")
        material = {key: value for key, value in receipt.items() if key != "integrity-hash"}
        if supplied != hash_json(material):
            raise RecordIntegrityError("Receipt integrity hash mismatch")
        run_id = receipt.get("run-id")
        run = self.run_store.get(run_id)
        intent = self.run_store.get_intent(run_id)
        if intent.get("intent-id") != receipt.get("intent-id"):
            raise InvalidTransitionError("Receipt intent binding mismatch")
        contract = self.run_store.get_contract(run_id, receipt.get("contract-revision-id"))
        if contract.get("contract-hash") != receipt.get("contract-hash"):
            raise InvalidTransitionError("Receipt contract binding mismatch")
        approvals = [
            action
            for action in self.approval_store.list_actions(run_id)
            if action.get("action-id") == receipt.get("experimental-approval-action-id")
        ]
        if len(approvals) != 1:
            raise InvalidTransitionError("Receipt approval action is missing or ambiguous")
        approval = approvals[0]
        if approval.get("record-hash") != receipt.get("experimental-approval-record-hash"):
            raise InvalidTransitionError("Receipt approval record hash mismatch")
        envelope = self._verified_execution_envelope(
            run,
            contract,
            approval,
            envelope_id=receipt.get("execution-envelope-id"),
            event_sequence=receipt.get("event-sequence"),
        )
        if (
            envelope.get("record-hash")
            != receipt.get("execution-envelope-record-hash")
            or receipt.get("execution-envelope-status-at-verification") != "ACTIVE"
            or envelope.get("approved-workspace-root")
            != receipt.get("execution-envelope-approved-workspace-root")
            or envelope.get("risk-class") != receipt.get("execution-envelope-risk-class")
        ):
            raise InvalidTransitionError("Receipt execution envelope binding mismatch")
        events = self.ledger.read(run_id, verify=True)
        sequence = receipt.get("event-sequence")
        if (
            not isinstance(sequence, int)
            or sequence < 1
            or sequence > len(events)
            or events[sequence - 1].get("event-hash") != receipt.get("event-chain-head")
        ):
            raise InvalidTransitionError("Receipt event-chain prefix binding mismatch")
        issuance = [
            event
            for event in events
            if event.get("event-type") == "RECEIPT_ISSUED"
            and event.get("payload", {}).get("receipt-id") == receipt.get("receipt-id")
            and event.get("payload", {}).get("integrity-hash")
            == receipt.get("integrity-hash")
            and event.get("sequence", 0) > sequence
        ]
        if len(issuance) != 1:
            raise InvalidTransitionError("Receipt issuance event binding is missing or ambiguous")
        checkpoint = self.checkpoints.validate(run_id, receipt.get("checkpoint-id"))
        if (
            checkpoint.get("checkpoint-hash") != receipt.get("checkpoint-hash")
            or checkpoint.get("execution-envelope", {}).get("record-hash")
            != envelope.get("record-hash")
            or checkpoint.get("artifact-hashes") != receipt.get("artifact-hashes")
        ):
            raise InvalidTransitionError("Receipt checkpoint binding mismatch")
        manifest_path = (
            Path(envelope["approved-workspace-root"])
            / ProjectBootstrapSkill.package_name
            / "bootstrap-manifest.json"
        )
        try:
            import json

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RecordIntegrityError(f"Receipt manifest is unavailable: {exc}") from exc
        manifest_material = {
            key: value for key, value in manifest.items() if key != "manifest-hash"
        }
        if (
            manifest.get("manifest-hash") != hash_json(manifest_material)
            or manifest.get("manifest-hash") != receipt.get("bootstrap-manifest-hash")
            or manifest.get("contract-hash") != contract.get("contract-hash")
            or manifest.get("workspace-root") != envelope.get("approved-workspace-root")
        ):
            raise RecordIntegrityError("Receipt manifest binding mismatch")
        return {
            "status": "PASS",
            "receipt-id": receipt["receipt-id"],
            "execution-envelope-id": envelope["envelope-id"],
            "event-sequence": sequence,
        }

    def _verified_resume_records(
        self, run_id: str
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        """Load resume authority exclusively from verified persistent records."""

        if not RUN_ID_PATTERN.fullmatch(run_id):
            raise InvalidTransitionError("Resume refused: invalid run-id")
        run = self.run_store.get(run_id)
        if run.get("run-id") != run_id:
            raise InvalidTransitionError("Resume refused: run-id does not match the run record")
        intent = self.run_store.get_intent(run_id)
        if intent.get("run-id") != run_id or intent.get("intent-id") != run.get("intent-id"):
            raise InvalidTransitionError("Resume refused: immutable intent binding mismatch")

        events = self.ledger.read(run_id, verify=True)
        if not events:
            raise InvalidTransitionError("Resume refused: the event ledger is empty")
        projected_state = "DRAFT"
        for event in events:
            if event.get("run-id") != run_id or event.get("intent-id") != run.get("intent-id"):
                raise InvalidTransitionError("Resume refused: event run/intent binding mismatch")
            if event.get("from-state") != projected_state:
                raise InvalidTransitionError("Resume refused: event state projection is inconsistent")
            target = event.get("to-state")
            if target and target != projected_state:
                if target not in ALLOWED_TRANSITIONS.get(projected_state, set()):
                    raise InvalidTransitionError("Resume refused: ledger contains a forbidden transition")
                projected_state = target
        if run.get("current-state") != projected_state:
            raise InvalidTransitionError("Resume refused: run projection does not match the event ledger")
        if run.get("event-cursor") != len(events):
            raise InvalidTransitionError("Resume refused: run event cursor does not match the ledger")
        if run.get("event-chain-head") != events[-1].get("event-hash"):
            raise InvalidTransitionError("Resume refused: run event-chain head does not match the ledger")
        if run.get("last-event") != events[-1].get("event-type"):
            raise InvalidTransitionError("Resume refused: run last-event projection is inconsistent")

        registrations = [event for event in events if event.get("event-type") == "INTENT_REGISTERED"]
        if len(registrations) != 1:
            raise InvalidTransitionError("Resume refused: exactly one immutable intent registration is required")
        if registrations[0].get("payload", {}).get("intent-hash") != intent.get("content-hash"):
            raise InvalidTransitionError("Resume refused: ledger intent hash does not match immutable intent")
        return run, intent, events

    def _verified_current_contract(
        self, run: dict[str, Any], events: list[dict[str, Any]]
    ) -> dict[str, Any]:
        revision_id = run.get("contract-revision-id")
        if not revision_id:
            raise InvalidTransitionError("Current-state continuation has no contract revision")
        contract = self.run_store.get_contract(run["run-id"], revision_id)
        if contract.get("run-id") != run["run-id"] or contract.get("intent-id") != run["intent-id"]:
            raise InvalidTransitionError("Current contract run/intent binding is inconsistent")
        creation_events = [
            event
            for event in events
            if event.get("event-type") == "CONTRACT_REVISION_CREATED"
            and event.get("contract-revision-id") == revision_id
            and event.get("payload", {}).get("contract-hash") == contract.get("contract-hash")
        ]
        if len(creation_events) != 1:
            raise InvalidTransitionError(
                "Current contract is not bound to exactly one immutable creation event"
            )
        return contract

    def _verified_pending_contract_revision(
        self, run: dict[str, Any], events: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, Any], str]:
        """Recover the immutable inputs for a pending owner-requested revision."""

        parent = self._verified_current_contract(run, events)
        requests = [event for event in events if event.get("event-type") == "CHANGE_REQUESTED"]
        if not requests:
            raise InvalidTransitionError("Pending contract revision has no recorded change request")
        request = requests[-1]
        payload = request.get("payload", {})
        target = payload.get("requested-new-revision-id")
        input_id = payload.get("change-reason-input-id")
        if (
            payload.get("subject-contract-revision-id") != parent["contract-revision-id"]
            or payload.get("subject-contract-hash") != parent["contract-hash"]
            or not target
            or not input_id
        ):
            raise InvalidTransitionError("Pending change request is not bound to the current contract")
        expected_target = f"contract-{run['run-id']}-r{parent['revision-number'] + 1}"
        if target != expected_target:
            raise InvalidTransitionError("Pending change request has an inconsistent target revision")
        created = [
            event
            for event in events
            if event.get("event-type") == "CONTRACT_REVISION_CREATED"
            and event.get("contract-revision-id") == target
        ]
        if created:
            raise InvalidTransitionError("Pending target revision already has creation evidence")
        input_record = self.run_store.get_human_input(run["run-id"], input_id)
        input_events = [
            event
            for event in events
            if event.get("event-type") == "HUMAN_INPUT_RECORDED"
            and event.get("payload", {}).get("input-id") == input_id
            and event.get("payload", {}).get("content-hash") == input_record.get("content-hash")
            and event.get("payload", {}).get("used-by-contract-revision-id") == target
        ]
        if (
            len(input_events) != 1
            or input_record.get("intent-id") != run["intent-id"]
            or input_record.get("used-by-contract-revision-id") != target
            or input_record.get("causation-or-reference-id") != parent["contract-revision-id"]
        ):
            raise InvalidTransitionError("Pending change input has inconsistent immutable evidence")
        return parent, input_record, target

    def classify_dispatch(self, run_id: str) -> dict[str, Any]:
        """Classify live continuation independently from recovery resume semantics."""

        run, _, events = self._verified_resume_records(run_id)
        state = run["current-state"]
        next_action = run.get("next-action")
        if state == "UNDERSTANDING" and next_action == "START_UNDERSTANDING":
            if run.get("contract-revision-id"):
                raise InvalidTransitionError(
                    "Current-state continuation is inconsistent: START_UNDERSTANDING already has a contract"
                )
            return {
                "dispatch-type": CONTINUE_CURRENT_STATE,
                "previous-state": state,
                "next-action": next_action,
                "reason": "The initial read-only understanding invocation was interrupted",
            }
        if state == "UNDERSTANDING" and next_action == "FINALIZE_CONTRACT_REVISION":
            self._verified_current_contract(run, events)
            return {
                "dispatch-type": CONTINUE_CURRENT_STATE,
                "previous-state": state,
                "next-action": next_action,
                "reason": "The immutable contract exists and its canonical gate projection is pending",
            }
        if state == "UNDERSTANDING" and next_action == "ANSWER_DECISIVE_QUESTIONS":
            self._verified_current_contract(run, events)
            return {
                "dispatch-type": CONTINUE_CURRENT_STATE,
                "previous-state": state,
                "next-action": next_action,
                "reason": "Live understanding requires a defined owner-facing continuation",
            }
        if state == "UNDERSTANDING" and next_action == "GENERATE_REVISED_CONTRACT":
            self._verified_pending_contract_revision(run, events)
            return {
                "dispatch-type": CONTINUE_CURRENT_STATE,
                "previous-state": state,
                "next-action": next_action,
                "reason": "The recorded owner change request has pending system work",
            }
        if state == "AWAITING_OWNER_APPROVAL" and next_action == "EXPERIMENTAL_CONTRACT_DECISION":
            self._verified_current_contract(run, events)
            return {
                "dispatch-type": CONTINUE_CURRENT_STATE,
                "previous-state": state,
                "next-action": next_action,
                "reason": "The exact proposed contract is awaiting an owner decision",
            }
        if state == "APPROVED" and next_action == "EXECUTE_BOOTSTRAP":
            self._verified_current_contract(run, events)
            return {
                "dispatch-type": CONTINUE_CURRENT_STATE,
                "previous-state": state,
                "next-action": next_action,
                "reason": "The approved bootstrap window has normal work remaining",
            }
        recovery = self.classify_resume(run_id)
        return {
            "dispatch-type": recovery["resume-type"],
            "previous-state": recovery["previous-state"],
            "next-action": next_action,
            "reason": recovery["reason"],
            "recovery": recovery,
        }

    def continue_current_state(self, run_id: str) -> dict[str, Any]:
        classification = self.classify_dispatch(run_id)
        if classification["dispatch-type"] != CONTINUE_CURRENT_STATE:
            raise InvalidTransitionError(
                f"CONTINUE_CURRENT_STATE refused: classified as {classification['dispatch-type']}"
            )
        run, _, events = self._verified_resume_records(run_id)
        contract = (
            self._verified_current_contract(run, events)
            if run.get("contract-revision-id")
            else None
        )
        if run["current-state"] == "UNDERSTANDING":
            if run.get("next-action") == "FINALIZE_CONTRACT_REVISION":
                contract = self._finalize_contract_revision(run, contract)
                run = self.run_store.get(run_id)
                return {
                    **classification,
                    "run": run,
                    "contract": contract,
                    "requires-human-input": bool(blocking_questions(contract["payload"])),
                }
            if run.get("next-action") == "GENERATE_REVISED_CONTRACT":
                parent, input_record, target = self._verified_pending_contract_revision(run, events)
                contract = self._generate_contract(
                    run,
                    parent=parent,
                    human_inputs=[input_record],
                    reason=input_record["content"],
                    revision_id=target,
                )
                run = self.run_store.get(run_id)
                return {
                    **classification,
                    "run": run,
                    "contract": contract,
                    "requires-human-input": bool(blocking_questions(contract["payload"])),
                }
            if contract is None:
                self._emit(
                    run,
                    "UNDERSTANDING_STARTED",
                    actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                    payload={
                        "execution-authority": False,
                        "mode": "EXPERIMENTAL",
                        "separate-invocation": True,
                        "continued-after-interrupt": True,
                    },
                )
                contract = self._generate_contract(
                    run,
                    parent=None,
                    human_inputs=[],
                    reason="Continue interrupted initial understanding",
                )
                run = self.run_store.get(run_id)
                return {
                    **classification,
                    "run": run,
                    "contract": contract,
                    "requires-human-input": bool(blocking_questions(contract["payload"])),
                }
            _, corrections = normalize_understanding_semantics(
                contract["payload"], workspace_root=run["project-workspace"]
            )
            if not corrections:
                return {
                    **classification,
                    "run": run,
                    "contract": contract,
                    "requires-human-input": bool(blocking_questions(contract["payload"])),
                }
            correction_event = self._emit(
                run,
                "UNDERSTANDING_SEMANTIC_CORRECTION_RECORDED",
                actor={"type": "core", "id": "understanding-boundary.experimental.v1"},
                payload={
                    "source-contract-revision-id": contract["contract-revision-id"],
                    "source-contract-hash": contract["contract-hash"],
                    "corrections": corrections,
                    "owner-action": False,
                    "free-conversation-history-used": False,
                },
                contract_revision_id=contract["contract-revision-id"],
            )
            self._emit(
                run,
                "UNDERSTANDING_STARTED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                causation_id=correction_event["event-id"],
                payload={
                    "execution-authority": False,
                    "mode": "EXPERIMENTAL",
                    "separate-invocation": True,
                    "source-contract-revision-id": contract["contract-revision-id"],
                },
            )
            contract = self._generate_contract(
                run,
                parent=contract,
                human_inputs=[],
                reason="Runtime semantic correction: project questions versus system gates",
            )
            run = self.run_store.get(run_id)
        return {
            **classification,
            "run": run,
            "contract": contract,
            "requires-human-input": bool(blocking_questions(contract["payload"])),
        }

    @staticmethod
    def _not_resumable(
        run: dict[str, Any], reason: str, blocker: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return {
            "resume-type": RESUME_NOT_RESUMABLE,
            "previous-state": run["current-state"],
            "blocked-phase": blocker.get("blocked-from-state") if blocker else None,
            "reason": blocker.get("blocker-reason") if blocker else reason,
            "refusal-reason": reason,
            "blocker": deepcopy(blocker) if blocker else None,
        }

    def classify_resume(self, run_id: str) -> dict[str, Any]:
        """Deterministically select PRE_EXECUTION_UNBLOCK, CHECKPOINT_RESUME or NOT_RESUMABLE."""

        run, _, events = self._verified_resume_records(run_id)
        state = run["current-state"]
        if state in TERMINAL_STATES:
            return self._not_resumable(run, f"{state} is terminal")

        execution_events = [event for event in events if event.get("event-type") == "EXECUTION_STARTED"]
        execution_started = bool(execution_events)
        checkpoint_records = self.checkpoint_store.list(run_id)
        verified_checkpoint_ids = {
            record.get("checkpoint-id")
            for record in checkpoint_records
            if record.get("checkpoint-status") == "VERIFIED" and record.get("checkpoint-id")
        }

        if state != "BLOCKED":
            checkpoint_id = run.get("latest-verified-checkpoint-id")
            last_resume = max(
                (event["sequence"] for event in events if event.get("event-type") == "RUN_RESUMED"),
                default=0,
            )
            last_execution = max((event["sequence"] for event in execution_events), default=0)
            if state == "PLANNED" and last_resume > last_execution:
                return self._not_resumable(run, "Run is already safely resumed to PLANNED")
            if execution_started or checkpoint_id:
                if not checkpoint_id or checkpoint_id not in verified_checkpoint_ids:
                    return self._not_resumable(
                        run, "Execution/checkpoint evidence exists but no verified checkpoint record is available"
                    )
                return {
                    "resume-type": RESUME_CHECKPOINT,
                    "previous-state": state,
                    "blocked-phase": state,
                    "reason": "PROCESS_INTERRUPTED",
                    "checkpoint-id": checkpoint_id,
                    "needs-block-record": True,
                    "blocker": None,
                }
            return self._not_resumable(run, "Current state has no defined resume path")

        blocker = run.get("blocker")
        if not isinstance(blocker, dict):
            raise InvalidTransitionError("Resume refused: BLOCKED run has no structured blocker")
        required_blocker_fields = {
            "blocker-id",
            "blocker-reason",
            "blocked-from-state",
            "execution-started",
            "verified-checkpoint-id",
            "missing-or-failed-guard",
            "resolution-condition",
        }
        if required_blocker_fields - blocker.keys():
            raise InvalidTransitionError("Resume refused: blocker record is incomplete")
        blocker_matches = [
            (index, event)
            for index, event in enumerate(events)
            if event.get("event-type") == "RUN_BLOCKED"
            and event.get("payload", {}).get("blocker") == blocker
        ]
        if not blocker_matches:
            raise InvalidTransitionError("Resume refused: blocker projection has no immutable RUN_BLOCKED event")
        blocker_index, blocker_event = blocker_matches[-1]
        if blocker_event.get("from-state") != blocker.get("blocked-from-state"):
            raise InvalidTransitionError("Resume refused: blocked-from-state does not match RUN_BLOCKED")
        blocked_cursor = blocker.get("blocked-at-event-cursor")
        if blocked_cursor is not None and blocked_cursor != blocker_event.get("sequence"):
            raise InvalidTransitionError("Resume refused: blocker event cursor is inconsistent")
        if any(
            event.get("event-type") == "RUN_UNBLOCKED"
            and event.get("payload", {}).get("blocker-id") == blocker.get("blocker-id")
            for event in events[blocker_index + 1 :]
        ):
            raise InvalidTransitionError("Resume refused: active blocker was already unblocked")
        if bool(blocker.get("execution-started")) != execution_started:
            raise InvalidTransitionError("Resume refused: execution-started conflicts with the event ledger")

        next_action = run.get("next-action")
        if not isinstance(next_action, str) or not next_action:
            raise InvalidTransitionError("Resume refused: next-action is missing")
        if (
            blocker["blocker-reason"] in NON_RECOVERABLE_BLOCKERS
            or next_action == "CANCEL_OR_SUPERSEDE"
        ):
            return self._not_resumable(run, "Blocker permits only cancellation or superseding", blocker)

        blocker_checkpoint = blocker.get("verified-checkpoint-id")
        run_checkpoint = run.get("latest-verified-checkpoint-id")
        if blocker_checkpoint and run_checkpoint and blocker_checkpoint != run_checkpoint:
            raise InvalidTransitionError("Resume refused: blocker and run checkpoint references disagree")
        checkpoint_id = blocker_checkpoint or run_checkpoint
        if execution_started or checkpoint_id:
            if not checkpoint_id or checkpoint_id not in verified_checkpoint_ids:
                return self._not_resumable(
                    run, "Post-execution resume requires an existing verified checkpoint", blocker
                )
            return {
                "resume-type": RESUME_CHECKPOINT,
                "previous-state": "BLOCKED",
                "blocked-phase": blocker["blocked-from-state"],
                "reason": blocker["blocker-reason"],
                "checkpoint-id": checkpoint_id,
                "needs-block-record": False,
                "blocker": deepcopy(blocker),
            }
        if verified_checkpoint_ids:
            raise InvalidTransitionError(
                "Resume refused: verified checkpoint files exist without canonical run/blocker references"
            )

        target = SAFE_PRE_EXECUTION_TARGETS.get(blocker["blocked-from-state"])
        if target is None:
            raise InvalidTransitionError("Resume refused: blocked-from-state has no safe pre-execution target")
        if not (
            next_action.startswith("RESOLVE_")
            or next_action in {"ANSWER_DECISIVE_QUESTIONS", "CONTINUE_SAFE_PRE_EXECUTION_PATH"}
        ):
            return self._not_resumable(run, "Blocker has no recoverable next-action", blocker)
        return {
            "resume-type": RESUME_PRE_EXECUTION_UNBLOCK,
            "previous-state": "BLOCKED",
            "blocked-phase": blocker["blocked-from-state"],
            "reason": blocker["blocker-reason"],
            "target-state": target,
            "next-action": next_action,
            "blocker": deepcopy(blocker),
        }

    def _revalidate_runtime_binding(
        self,
        *,
        run: dict[str, Any],
        intent: dict[str, Any],
        required_role: str,
    ) -> dict[str, Any]:
        skill = self.skill_registry.get(run["skill-id"])
        for key in ("skill-version", "skill-contract-hash"):
            registry_key = "contract-hash" if key == "skill-contract-hash" else key
            if run.get(key) != skill.get(registry_key):
                raise InvalidTransitionError(f"Blocker condition remains active: {key} changed")
        if skill.get("runtime-status") != "EXPERIMENTAL_ACTIVE":
            raise InvalidTransitionError("Blocker condition remains active: skill policy is not active")
        desired_engine = intent.get("content", {}).get("desired-engine")
        if run.get("engine") != desired_engine or run.get("engine") != self.engine_id:
            raise InvalidTransitionError("Blocker condition remains active: engine binding mismatch")
        adapter = self.engines.get(run["engine"])
        capability = adapter.detect()
        if capability.status != "AVAILABLE":
            raise InvalidTransitionError("Blocker condition remains active: engine is unavailable")
        if capability.implementation_status == "NOT_IMPLEMENTED":
            raise InvalidTransitionError("Blocker condition remains active: adapter is not implemented")
        if required_role not in capability.supported_roles:
            raise InvalidTransitionError(
                f"Blocker condition remains active: engine lacks {required_role} capability"
            )
        return {
            "run-id": run["run-id"],
            "intent-id": intent["intent-id"],
            "intent-content-hash": intent["content-hash"],
            "skill-id": run["skill-id"],
            "skill-version": run["skill-version"],
            "skill-contract-hash": run["skill-contract-hash"],
            "policy-status": "PASS",
            "engine-id": capability.engine_id,
            "engine-status": capability.status,
            "adapter-id": adapter.adapter_id,
            "adapter-version": adapter.adapter_version,
            "client-version": capability.client_version,
            "required-role": required_role,
            "capability-status": "SUPPORTED",
            "free-conversation-history-used": False,
        }

    def pre_execution_unblock(self, run_id: str) -> dict[str, Any]:
        classification = self.classify_resume(run_id)
        if classification["resume-type"] != RESUME_PRE_EXECUTION_UNBLOCK:
            raise InvalidTransitionError(
                f"PRE_EXECUTION_UNBLOCK refused: classified as {classification['resume-type']}"
            )
        run, intent, events = self._verified_resume_records(run_id)
        blocker = classification["blocker"]
        if blocker["missing-or-failed-guard"] not in ENGINE_RESOLUTION_GUARDS:
            raise InvalidTransitionError(
                "Blocker condition remains active: no deterministic resolver exists for this guard"
            )
        evidence = self._revalidate_runtime_binding(
            run=run, intent=intent, required_role="UNDERSTANDING"
        )
        pending_revision = None
        if blocker["blocked-from-state"] == "UNDERSTANDING" and run.get("contract-revision-id"):
            latest_request = next(
                (
                    event
                    for event in reversed(events)
                    if event.get("event-type") == "CHANGE_REQUESTED"
                ),
                None,
            )
            if latest_request is not None:
                target = latest_request.get("payload", {}).get("requested-new-revision-id")
                target_created = any(
                    event.get("event-type") == "CONTRACT_REVISION_CREATED"
                    and event.get("contract-revision-id") == target
                    for event in events
                )
                if not target_created:
                    pending_revision = self._verified_pending_contract_revision(run, events)
        evidence.update(
            {
                "blocker-id": blocker["blocker-id"],
                "blocker-reason": blocker["blocker-reason"],
                "resolution-condition": blocker["resolution-condition"],
                "resolution-status": "RESOLVED",
            }
        )
        revalidated = self._emit(
            run,
            "AUTHORITY_REVALIDATED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            payload={
                "blocker-id": blocker["blocker-id"],
                "authority-status": "NOT_APPLICABLE_PRE_APPROVAL",
                "policy-status": "PASS",
                "engine-capability-status": "PASS",
                "evidence-hash": hash_json(evidence),
            },
        )
        target_state = classification["target-state"]
        next_actions = {
            "UNDERSTANDING": "START_UNDERSTANDING",
            "AWAITING_OWNER_APPROVAL": "EXPERIMENTAL_CONTRACT_DECISION",
            "APPROVED": "CONFIRM_WORKSPACE_WRITE",
        }
        run["blocker"] = None
        run["next-action"] = (
            "GENERATE_REVISED_CONTRACT" if pending_revision else next_actions[target_state]
        )
        self._emit(
            run,
            "RUN_UNBLOCKED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=revalidated["event-id"],
            payload={
                "blocker-id": blocker["blocker-id"],
                "blocker-reason": blocker["blocker-reason"],
                "blocked-from-state": blocker["blocked-from-state"],
                "target-state": target_state,
                "resolution-evidence": evidence,
            },
            to_state=target_state,
        )

        contract = None
        if target_state == "UNDERSTANDING":
            self._emit(
                run,
                "UNDERSTANDING_STARTED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                payload={
                    "execution-authority": False,
                    "mode": "EXPERIMENTAL",
                    "unblocked-from-blocker-id": blocker["blocker-id"],
                    "separate-invocation": True,
                },
            )
            parent = pending_revision[0] if pending_revision else None
            human_inputs = [pending_revision[1]] if pending_revision else []
            revision_id = pending_revision[2] if pending_revision else None
            if parent is None and run.get("contract-revision-id"):
                parent = self.run_store.get_contract(run_id, run["contract-revision-id"])
            contract = self._generate_contract(
                run,
                parent=parent,
                human_inputs=human_inputs,
                reason=(
                    human_inputs[0]["content"]
                    if human_inputs
                    else f"Pre-execution unblock of {blocker['blocker-id']}"
                ),
                revision_id=revision_id,
            )
        return {
            **classification,
            "blocker-status": "RESOLVED",
            "run": self.run_store.get(run_id),
            "contract": contract,
        }

    def resume_checkpoint(self, run_id: str) -> dict[str, Any]:
        classification = self.classify_resume(run_id)
        if classification["resume-type"] != RESUME_CHECKPOINT:
            raise CheckpointValidationError(
                f"CHECKPOINT_RESUME refused: {classification.get('refusal-reason', classification['resume-type'])}"
            )
        run, intent, events = self._verified_resume_records(run_id)
        checkpoint_id = classification["checkpoint-id"]
        if classification.get("needs-block-record"):
            blocked_from = run["current-state"]
            blocker = {
                "blocker-id": new_id("blocker"),
                "blocker-reason": "PROCESS_INTERRUPTED",
                "blocked-from-state": blocked_from,
                "blocked-at-event-cursor": run["event-cursor"] + 1,
                "execution-started": any(
                    event.get("event-type") == "EXECUTION_STARTED" for event in events
                ),
                "verified-checkpoint-id": checkpoint_id,
                "missing-or-failed-guard": "PROCESS_CONTINUITY",
                "resolution-condition": "Verified checkpoint and current boundary validation",
            }
            run["blocker"] = blocker
            run["next-action"] = "RESUME_FROM_CHECKPOINT"
            self._emit(
                run,
                "RUN_BLOCKED",
                actor={"type": "core", "id": "kim-os.experimental.v0.1"},
                payload={"blocker": blocker},
                to_state="BLOCKED",
            )
        else:
            blocker = run["blocker"]

        requested = self._emit(
            run,
            "RESUME_REQUESTED",
            actor={"type": "human", "id": "local-resume-request"},
            payload={"checkpoint-id": checkpoint_id, "free-conversation-history-used": False},
        )
        try:
            checkpoint = self.checkpoints.validate(run_id, checkpoint_id)
            boundary_evidence = self._revalidate_runtime_binding(
                run=run, intent=intent, required_role="UNDERSTANDING"
            )
        except (
            CheckpointValidationError,
            InvalidTransitionError,
            RecordIntegrityError,
            OSError,
            ValueError,
        ) as exc:
            self._emit(
                run,
                "CHECKPOINT_REJECTED",
                actor={"type": "core", "id": "checkpoint-manager.experimental.v1"},
                causation_id=requested["event-id"],
                payload={"checkpoint-id": checkpoint_id, "reason": str(exc)},
            )
            raise CheckpointValidationError(str(exc)) from exc
        verified = self._emit(
            run,
            "CHECKPOINT_VERIFIED",
            actor={"type": "core", "id": "checkpoint-manager.experimental.v1"},
            causation_id=requested["event-id"],
            payload={"checkpoint-id": checkpoint_id, "reverification": "PASS"},
        )
        revalidated = self._emit(
            run,
            "AUTHORITY_REVALIDATED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=verified["event-id"],
            payload={
                "checkpoint-id": checkpoint_id,
                "contract-hash": checkpoint["contract-hash"],
                "approval-status": "REVALIDATED",
                "policy-status": "PASS",
                "boundary-evidence-hash": hash_json(boundary_evidence),
                "formal-authority": "NOT_IMPLEMENTED",
            },
        )
        self._emit(
            run,
            "RUN_UNBLOCKED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            causation_id=revalidated["event-id"],
            payload={
                "blocker-id": blocker["blocker-id"],
                "blocker-reason": blocker["blocker-reason"],
                "blocked-from-state": blocker["blocked-from-state"],
                "target-state": "PLANNED",
            },
        )
        run["blocker"] = None
        run["next-action"] = "EXECUTE_BOOTSTRAP"
        resumed = self._emit(
            run,
            "RUN_RESUMED",
            actor={"type": "core", "id": "kim-os.experimental.v0.1"},
            payload={"checkpoint-id": checkpoint_id, "to-state": "PLANNED"},
            to_state="PLANNED",
        )
        self._emit(
            run,
            "RUN_PLANNED",
            actor={"type": "core", "id": "core.project-bootstrap.experimental.v1"},
            causation_id=resumed["event-id"],
            payload={"resume-checkpoint-id": checkpoint_id},
        )
        return self.run_store.get(run_id)

    def resume_run(self, run_id: str) -> dict[str, Any]:
        classification = self.classify_resume(run_id)
        if classification["resume-type"] == RESUME_PRE_EXECUTION_UNBLOCK:
            return self.pre_execution_unblock(run_id)
        if classification["resume-type"] == RESUME_CHECKPOINT:
            run = self.resume_checkpoint(run_id)
            return {**classification, "blocker-status": "RESOLVED", "run": run, "contract": None}
        raise InvalidTransitionError(
            f"Resume type: {RESUME_NOT_RESUMABLE}; {classification['refusal-reason']}"
        )

    def active_runs(self) -> list[dict[str, Any]]:
        return [run for run in self.run_store.list() if run.get("current-state") not in TERMINAL_STATES]

    def pending_decisions(self) -> list[dict[str, Any]]:
        pending: list[dict[str, Any]] = []
        for run in self.run_store.list():
            if run.get("current-state") == "AWAITING_OWNER_APPROVAL":
                pending.append({"type": "UNDERSTANDING_APPROVAL", "run": run})
            elif run.get("current-state") == "APPROVED" and not run.get("workspace-confirmation-action-id"):
                pending.append({"type": "WORKSPACE_WRITE_CONFIRMATION", "run": run})
        return pending

    def receipts(self) -> list[dict[str, Any]]:
        return self.receipt_store.list()
