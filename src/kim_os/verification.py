"""Deterministic artifact checks plus a separate engine verification context."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .contracts import VERIFICATION_SCHEMA, blocking_questions, build_context_package
from .engines.base import EngineAdapter
from .skills.project_bootstrap import CANONICAL_FILES, ProjectBootstrapSkill
from .util import hash_file, hash_json, is_within


BOOTSTRAP_VERIFICATION_TARGET = "BOOTSTRAP_PACKAGE"
PROJECT_IMPLEMENTATION_STATUS = "NOT_STARTED"
PROJECT_ACCEPTANCE_STATUS = "NOT_EVALUATED"
PROJECT_ACCEPTANCE_NOTE = (
    "Future project execution criterion — not evaluated by project.bootstrap.v1."
)


class BootstrapVerifier:
    def __init__(self, adapter: EngineAdapter):
        self.adapter = adapter

    @staticmethod
    def _criterion(
        criterion_id: str,
        result: str,
        notes: str,
        evidence: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "criterion-id": criterion_id,
            "result": result,
            "evidence-refs": evidence or [],
            "notes": notes,
        }

    def local_checks(
        self,
        *,
        run: dict[str, Any],
        contract: dict[str, Any],
        manifest: dict[str, Any],
        checkpoint: dict[str, Any],
        approval: dict[str, Any],
        execution_envelope: dict[str, Any],
        approval_records: list[dict[str, Any]],
        event_chain: dict[str, Any] | None,
        intent: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        workspace = Path(run["project-workspace"]).resolve(strict=False)
        package = workspace / ProjectBootstrapSkill.package_name
        results: list[dict[str, Any]] = []
        expected_files = set(CANONICAL_FILES.values()) | {"bootstrap-manifest.json"}
        actual_files = {path.name for path in package.iterdir()} if package.is_dir() else set()
        results.append(
            self._criterion(
                "V-OUTPUTS",
                "PASS" if expected_files <= actual_files else "FAIL",
                "All required outputs exist" if expected_files <= actual_files else f"Missing: {sorted(expected_files - actual_files)}",
                [str(package)],
            )
        )

        schema_ok = True
        schema_notes: list[str] = []
        artifact_contract_bindings_ok = True
        artifact_records: dict[str, dict[str, Any]] = {}
        for output_id, file_name in CANONICAL_FILES.items():
            path = package / file_name
            if not path.is_file():
                schema_ok = False
                continue
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                artifact_records[output_id] = record
                required = {
                    "artifact-id",
                    "artifact-version",
                    "output-id",
                    "run-id",
                    "intent-id",
                    "skill-id",
                    "skill-version",
                    "contract-revision-id",
                    "producer",
                    "source-refs",
                    "content",
                    "content-hash",
                    "mode",
                }
                if not required <= set(record) or record.get("output-id") != output_id:
                    schema_ok = False
                    schema_notes.append(file_name)
                if (
                    record.get("run-id") != run["run-id"]
                    or record.get("intent-id") != run["intent-id"]
                    or record.get("contract-revision-id") != contract["contract-revision-id"]
                ):
                    artifact_contract_bindings_ok = False
                if record.get("content-hash") != hash_json(record.get("content")):
                    schema_ok = False
                    schema_notes.append(f"{file_name}:content-hash")
            except (OSError, json.JSONDecodeError, TypeError):
                schema_ok = False
                schema_notes.append(file_name)
        results.append(
            self._criterion(
                "V-SCHEMA",
                "PASS" if schema_ok else "FAIL",
                "Canonical artifact envelopes are complete" if schema_ok else f"Invalid: {schema_notes}",
            )
        )

        unresolved = blocking_questions(contract["payload"])
        questions_record = artifact_records.get("decisive-questions", {})
        questions_match = questions_record.get("content") == contract["payload"].get(
            "decisive_questions", []
        )
        questions_ok = not unresolved and questions_match
        results.append(
            self._criterion(
                "V-QUESTIONS",
                "PASS" if questions_ok else "FAIL",
                (
                    "Decisive-question artifact matches the approved contract and no blocking questions remain"
                    if questions_ok
                    else f"Unresolved or inconsistent decisive questions: {[item.get('question_id') for item in unresolved]}"
                ),
                [str(package / CANONICAL_FILES["decisive-questions"])],
            )
        )

        contract_match = (
            manifest.get("contract-revision-id") == contract["contract-revision-id"]
            and manifest.get("contract-hash") == contract["contract-hash"]
            and artifact_contract_bindings_ok
        )
        results.append(
            self._criterion(
                "V-CONTRACT",
                "PASS" if contract_match else "FAIL",
                "Manifest binds the approved experimental contract revision" if contract_match else "Contract binding mismatch",
            )
        )

        manifest_artifacts = manifest.get("artifacts", [])
        manifest_outputs = {
            item.get("output-id"): item.get("relative-path")
            for item in manifest_artifacts
            if isinstance(item, dict)
        }
        expected_manifest_outputs = {
            output_id: f"{ProjectBootstrapSkill.package_name}/{file_name}"
            for output_id, file_name in CANONICAL_FILES.items()
        }
        manifest_complete = (
            len(manifest_artifacts) == len(CANONICAL_FILES)
            and manifest_outputs == expected_manifest_outputs
        )
        results.append(
            self._criterion(
                "V-MANIFEST",
                "PASS" if manifest_complete else "FAIL",
                (
                    "Manifest declares every canonical bootstrap artifact exactly once"
                    if manifest_complete
                    else "Manifest artifact set is incomplete, duplicated, or non-canonical"
                ),
            )
        )

        declared_paths = [
            (workspace / item.get("relative-path", "")).resolve(strict=False)
            for item in manifest_artifacts
            if isinstance(item, dict)
        ]
        scope_ok = (
            package.is_dir()
            and is_within(workspace, package)
            and all(is_within(workspace, path) and is_within(package, path) for path in declared_paths)
        )
        results.append(
            self._criterion(
                "V-SCOPE",
                "PASS" if scope_ok else "FAIL",
                "All declared artifacts are inside the selected workspace" if scope_ok else "Workspace boundary violation",
            )
        )

        criteria = contract["payload"].get("acceptance_criteria", [])
        criteria_record = artifact_records.get("acceptance-criteria", {})
        traceable = (
            bool(criteria)
            and all(item.get("criterion_id") and item.get("rule") for item in criteria)
            and criteria_record.get("content") == criteria
        )
        results.append(
            self._criterion(
                "V-CRITERIA",
                "PASS" if traceable else "FAIL",
                "Acceptance criteria have stable ids and measurable rules" if traceable else "Acceptance criteria are not traceable",
            )
        )

        handoff = artifact_records.get("handoff", {}).get("content", {})
        handoff_index = set(handoff.get("artifact-index", [])) if isinstance(handoff, dict) else set()
        handoff_ok = set(CANONICAL_FILES.values()) <= handoff_index
        results.append(
            self._criterion(
                "V-HANDOFF",
                "PASS" if handoff_ok else "FAIL",
                (
                    "Handoff references every bootstrap artifact, including frozen project acceptance criteria"
                    if handoff_ok
                    else "Handoff does not reference the complete bootstrap artifact set"
                ),
                [str(package / CANONICAL_FILES["handoff"])],
            )
        )

        root_names = {item.name for item in workspace.iterdir()}
        allowed_root = {ProjectBootstrapSkill.package_name, ".git"}
        if (intent or {}).get("content", {}).get("existing-project"):
            # Continue-on-existing: everything recorded in the immutable
            # intent's workspace inventory is declared pre-existing content.
            # The criterion still holds — the bootstrap itself may add
            # nothing at the root beyond the package.
            inventory = intent["content"].get("workspace-inventory", {})
            allowed_root |= {
                str(entry.get("name"))
                for entry in inventory.get("top-level", [])
                if entry.get("name")
            }
        forbidden_absent = root_names <= allowed_root and actual_files == expected_files
        results.append(
            self._criterion(
                "V-FORBIDDEN",
                "PASS" if forbidden_absent else "FAIL",
                "No undeclared files were created" if forbidden_absent else f"Unexpected entries: {sorted(root_names - allowed_root)} / {sorted(actual_files - expected_files)}",
            )
        )

        hashes_ok = True
        hash_evidence: list[str] = []
        for artifact in manifest.get("artifacts", []):
            path = workspace / artifact["relative-path"]
            hash_evidence.append(str(path))
            if not path.is_file() or hash_file(path) != artifact.get("sha256"):
                hashes_ok = False
        material = {key: value for key, value in manifest.items() if key != "manifest-hash"}
        if manifest.get("manifest-hash") != hash_json(material):
            hashes_ok = False
        results.append(
            self._criterion(
                "V-HASHES",
                "PASS" if hashes_ok else "FAIL",
                "Artifact and manifest hashes match" if hashes_ok else "Artifact or manifest hash mismatch",
                hash_evidence,
            )
        )

        workspace_text = str(workspace)
        contract_workspace = contract["payload"].get("workspace_root")
        manifest_workspace = manifest.get("workspace-root")
        workspace_action = next(
            (
                item
                for item in approval_records
                if item.get("action-id") == run.get("workspace-confirmation-action-id")
            ),
            None,
        )
        if approval.get("action") == "APPROVE_AND_RUN":
            approved_workspace = approval.get("scope", {}).get("approved-workspace-root")
        else:
            approved_workspace = (
                workspace_action.get("provenance", {}).get("proposal", {}).get("workspace-root")
                if workspace_action
                else None
            )
        workspace_ok = all(
            value == workspace_text
            for value in (
                run.get("project-workspace"),
                contract_workspace,
                manifest_workspace,
                approved_workspace,
            )
        )
        results.append(
            self._criterion(
                "V-WORKSPACE",
                "PASS" if workspace_ok else "FAIL",
                (
                    "Run, approved contract, approval evidence, and manifest bind the exact workspace root"
                    if workspace_ok
                    else "Workspace root binding differs across run, contract, approval, or manifest"
                ),
                [workspace_text],
            )
        )

        approval_ok = (
            approval.get("run-id") == run.get("run-id")
            and approval.get("intent-id") == run.get("intent-id")
            and approval.get("exact-revision") == contract.get("contract-revision-id")
            and approval.get("exact-hash") == contract.get("contract-hash")
            and approval.get("action-id") == run.get("experimental-approval-action-id")
            and workspace_action is not None
        )
        results.append(
            self._criterion(
                "V-APPROVAL",
                "PASS" if approval_ok else "FAIL",
                (
                    "Experimental approval is bound to the exact run, intent, contract, and workspace action"
                    if approval_ok
                    else "Approval provenance or contract/workspace binding is inconsistent"
                ),
                [approval.get("action-id", "MISSING")],
            )
        )

        envelope_material = {
            key: value
            for key, value in execution_envelope.items()
            if key != "record-hash"
        }
        checkpoint_envelope = checkpoint.get("execution-envelope", {})
        scope = approval.get("scope", {})
        envelope_ok = (
            execution_envelope.get("record-hash") == hash_json(envelope_material)
            and execution_envelope.get("envelope-type")
            == "PREAUTHORIZED_EXECUTION_ENVELOPE"
            and execution_envelope.get("status") == "ACTIVE"
            and execution_envelope.get("run-id") == run.get("run-id")
            and execution_envelope.get("intent-id") == run.get("intent-id")
            and execution_envelope.get("contract-revision-id")
            == contract.get("contract-revision-id")
            and execution_envelope.get("contract-hash") == contract.get("contract-hash")
            and execution_envelope.get("approved-workspace-root") == workspace_text
            and execution_envelope.get("owner-approval-action-id")
            == approval.get("action-id")
            and execution_envelope.get("workspace-confirmation-action-id")
            == run.get("workspace-confirmation-action-id")
            and checkpoint.get("approval-status", {}).get("record-hash")
            == approval.get("record-hash")
            and checkpoint_envelope.get("envelope-id")
            == execution_envelope.get("envelope-id")
            and checkpoint_envelope.get("record-hash")
            == execution_envelope.get("record-hash")
            and checkpoint_envelope.get("status-at-checkpoint") == "ACTIVE"
            and not (
                set(execution_envelope.get("allowed-action-classes", []))
                & set(execution_envelope.get("forbidden-action-classes", []))
            )
            and (
                approval.get("action") != "APPROVE_AND_RUN"
                or (
                    scope.get("execution-envelope-id")
                    == execution_envelope.get("envelope-id")
                    and scope.get("normal-actions")
                    == execution_envelope.get("allowed-action-classes")
                    and scope.get("denied-actions")
                    == execution_envelope.get("forbidden-action-classes")
                )
            )
        )
        results.append(
            self._criterion(
                "V-ENVELOPE",
                "PASS" if envelope_ok else "FAIL",
                (
                    "Verification binds the exact active owner-approved execution envelope"
                    if envelope_ok
                    else "Execution envelope integrity, scope, or governing binding mismatch"
                ),
                [execution_envelope.get("envelope-id", "MISSING")],
            )
        )

        denied = set(approval.get("scope", {}).get("denied-actions", []))
        required_denials = {"write-outside-approved-root", "push", "remote-mutation", "deploy"}
        bounded_executor = run.get("executor", {}).get("adapter-id") == "core.project-bootstrap.experimental.v1"
        side_effects_ok = (
            scope_ok
            and forbidden_absent
            and bounded_executor
            and (approval.get("action") != "APPROVE_AND_RUN" or required_denials <= denied)
        )
        results.append(
            self._criterion(
                "V-SIDE-EFFECTS",
                "PASS" if side_effects_ok else "FAIL",
                (
                    "Bounded bootstrap executor produced only declared local outputs; external mutations remain denied"
                    if side_effects_ok
                    else "Bootstrap boundary or external-side-effect denial evidence is incomplete"
                ),
                [str(package)],
            )
        )

        if event_chain is None:
            provenance_result = "INCONCLUSIVE"
            provenance_notes = "Event-chain evidence was not supplied"
        else:
            provenance_ok = (
                event_chain.get("valid") is True
                and event_chain.get("sequence") == run.get("event-cursor")
                and event_chain.get("head-hash") == run.get("event-chain-head")
                and checkpoint.get("checkpoint-status") == "VERIFIED"
                and checkpoint.get("run-id") == run.get("run-id")
                and checkpoint.get("intent-id") == run.get("intent-id")
                and checkpoint.get("contract-revision-id") == contract.get("contract-revision-id")
                and checkpoint.get("contract-hash") == contract.get("contract-hash")
            )
            provenance_result = "PASS" if provenance_ok else "FAIL"
            provenance_notes = (
                "Event chain, checkpoint, run, intent, and approved contract provenance are consistent"
                if provenance_ok
                else "Event-chain or checkpoint provenance is inconsistent"
            )
        results.append(
            self._criterion(
                "V-PROVENANCE",
                provenance_result,
                provenance_notes,
                [checkpoint.get("checkpoint-id", "MISSING")],
            )
        )
        return results

    def verify(
        self,
        *,
        run: dict[str, Any],
        intent: dict[str, Any],
        contract: dict[str, Any],
        manifest: dict[str, Any],
        checkpoint: dict[str, Any],
        approval: dict[str, Any],
        execution_envelope: dict[str, Any],
        approval_records: list[dict[str, Any]],
        event_chain: dict[str, Any],
    ) -> dict[str, Any]:
        local = self.local_checks(
            run=run,
            contract=contract,
            manifest=manifest,
            checkpoint=checkpoint,
            approval=approval,
            execution_envelope=execution_envelope,
            approval_records=approval_records,
            event_chain=event_chain,
            intent=intent,
        )
        artifact_inputs = [
            {
                "artifact-id": item["artifact-id"],
                "output-id": item["output-id"],
                "sha256": item["sha256"],
                "content-hash": item["content-hash"],
            }
            for item in manifest["artifacts"]
        ]
        workspace = Path(run["project-workspace"]).resolve(strict=False)
        artifact_evidence: dict[str, Any] = {}
        for item in manifest["artifacts"]:
            path = (workspace / item["relative-path"]).resolve(strict=False)
            if path.is_file() and is_within(workspace, path):
                try:
                    artifact_evidence[item["output-id"]] = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    artifact_evidence[item["output-id"]] = {"evidence-error": "Unreadable JSON artifact"}
        context = build_context_package(
            role="VERIFICATION",
            run=run,
            intent=intent,
            adapter_id=self.adapter.adapter_id,
            adapter_version=self.adapter.adapter_version,
            artifact_inputs=artifact_inputs,
            contract=contract,
            extra={
                "verification-target": BOOTSTRAP_VERIFICATION_TARGET,
                "bootstrap-completion-criteria": local,
                "project-acceptance-criteria": contract["payload"]["acceptance_criteria"],
                "project-acceptance-criteria-status": PROJECT_ACCEPTANCE_STATUS,
                "project-acceptance-criteria-note": PROJECT_ACCEPTANCE_NOTE,
                "checkpoint-id": checkpoint["checkpoint-id"],
                "execution-envelope": execution_envelope,
                "manifest": manifest,
                "artifact-evidence": artifact_evidence,
                "verification-boundary": "Review evidence only; do not change artifacts or authority.",
            },
        )
        engine = self.adapter.invoke(
            role="VERIFICATION",
            context_package=context,
            output_schema=VERIFICATION_SCHEMA,
            instruction=(
                "Independently assess project.bootstrap.v1 only against the supplied bootstrap completion "
                "criteria and bootstrap package evidence. The project acceptance criteria describe a future "
                "implementation: preserve them as handoff requirements but do not evaluate them, report them "
                "PASS/FAIL, or let them affect the bootstrap result. Return PASS only when the bootstrap package "
                "evidence supports completion, FAIL for a demonstrated bootstrap violation, and INCONCLUSIVE "
                "when required bootstrap evidence is insufficient."
            ),
        )
        project_criterion_ids = {
            item["criterion_id"] for item in contract["payload"]["acceptance_criteria"]
        }
        reported_bootstrap_criteria = []
        if engine.normalized:
            reported_bootstrap_criteria = [
                item
                for item in engine.normalized.get("criterion_results", [])
                if isinstance(item, dict)
                and item.get("criterion_id") not in project_criterion_ids
            ]
        review_result = "INCONCLUSIVE"
        if engine.ok and engine.normalized and reported_bootstrap_criteria:
            engine_result = engine.normalized.get("result", "INCONCLUSIVE")
            reported_results = {
                item.get("result", "INCONCLUSIVE") for item in reported_bootstrap_criteria
            }
            if "FAIL" in reported_results:
                review_result = "FAIL"
            elif "INCONCLUSIVE" in reported_results:
                review_result = "INCONCLUSIVE"
            else:
                review_result = engine_result
        if review_result not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            review_result = "INCONCLUSIVE"
        local_results = {item["result"] for item in local}
        if "FAIL" in local_results or review_result == "FAIL":
            overall = "FAIL"
        elif "INCONCLUSIVE" in local_results or review_result == "INCONCLUSIVE":
            overall = "INCONCLUSIVE"
        else:
            overall = "PASS"
        review_notes = "Independent bootstrap-package review"
        if engine.normalized and engine.normalized.get("findings"):
            review_notes = "; ".join(str(item) for item in engine.normalized["findings"])
        independent_review = self._criterion(
            "V-INDEPENDENT-REVIEW",
            review_result,
            review_notes,
            [
                context["context-package-id"],
                engine.invocation_id,
            ],
        )
        return {
            "result": overall,
            "verification-target": BOOTSTRAP_VERIFICATION_TARGET,
            "bootstrap-result": overall,
            "criterion-results": [*local, independent_review],
            "project-implementation-status": PROJECT_IMPLEMENTATION_STATUS,
            "project-acceptance-criteria-status": PROJECT_ACCEPTANCE_STATUS,
            "project-acceptance-criteria": [
                {
                    "criterion-id": item["criterion_id"],
                    "status": PROJECT_ACCEPTANCE_STATUS,
                    "severity": item.get("severity", "UNKNOWN"),
                    "note": PROJECT_ACCEPTANCE_NOTE,
                }
                for item in contract["payload"]["acceptance_criteria"]
            ],
            "owner-result-acceptance": "NOT_APPLICABLE_AT_BOOTSTRAP",
            "findings": engine.normalized.get("findings", []) if engine.normalized else [engine.failure],
            "verifier": {
                "adapter-id": self.adapter.adapter_id,
                "adapter-version": self.adapter.adapter_version,
                "engine-identity": {
                    "provider": engine.provenance.get("provider", "UNKNOWN"),
                    "engine-family": engine.provenance.get("engine-family", "UNKNOWN"),
                    "model-id": engine.provenance.get("model-id", "UNKNOWN"),
                    "model-version": engine.provenance.get("model-version", "UNKNOWN"),
                    "client-version": engine.provenance.get("client-version", "UNKNOWN"),
                },
                "verification-context-id": context["context-package-id"],
                "invocation-id": engine.invocation_id,
                "independence-level": "INDEPENDENCE_LEVEL_1",
                "independence-note": "Separate context, same adapter family; Level 2+ is not claimed.",
            },
            "engine-failure": engine.failure,
        }
