"""Deterministic artifact checks plus a separate engine verification context."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .contracts import VERIFICATION_SCHEMA, build_context_package
from .engines.base import EngineAdapter
from .skills.project_bootstrap import CANONICAL_FILES, ProjectBootstrapSkill
from .util import hash_file, hash_json, is_within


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
        for output_id, file_name in CANONICAL_FILES.items():
            path = package / file_name
            if not path.is_file():
                schema_ok = False
                continue
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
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

        scope_ok = package.is_dir() and is_within(workspace, package)
        results.append(
            self._criterion(
                "V-SCOPE",
                "PASS" if scope_ok else "FAIL",
                "All declared artifacts are inside the selected workspace" if scope_ok else "Workspace boundary violation",
            )
        )

        criteria = contract["payload"].get("acceptance_criteria", [])
        traceable = bool(criteria) and all(item.get("criterion_id") and item.get("rule") for item in criteria)
        results.append(
            self._criterion(
                "V-CRITERIA",
                "PASS" if traceable else "FAIL",
                "Acceptance criteria have stable ids and measurable rules" if traceable else "Acceptance criteria are not traceable",
            )
        )

        root_names = {item.name for item in workspace.iterdir()}
        allowed_root = {ProjectBootstrapSkill.package_name, ".git"}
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
        return results

    def verify(
        self,
        *,
        run: dict[str, Any],
        intent: dict[str, Any],
        contract: dict[str, Any],
        manifest: dict[str, Any],
        checkpoint: dict[str, Any],
    ) -> dict[str, Any]:
        local = self.local_checks(run=run, contract=contract, manifest=manifest)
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
                "frozen-acceptance-criteria": contract["payload"]["acceptance_criteria"],
                "local-criterion-results": local,
                "checkpoint-id": checkpoint["checkpoint-id"],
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
                "Independently assess the bootstrap artifacts against the frozen criteria and local evidence. "
                "Return PASS only if the evidence supports every mandatory criterion, FAIL for a demonstrated "
                "violation, and INCONCLUSIVE when evidence is insufficient."
            ),
        )
        local_results = {item["result"] for item in local}
        if "FAIL" in local_results:
            overall = "FAIL"
        elif not engine.ok or engine.normalized is None:
            overall = "INCONCLUSIVE"
        else:
            engine_result = engine.normalized.get("result", "INCONCLUSIVE")
            overall = engine_result if engine_result in {"PASS", "FAIL", "INCONCLUSIVE"} else "INCONCLUSIVE"
            reported_criteria = engine.normalized.get("criterion_results", [])
            reported_results = {
                item.get("result", "INCONCLUSIVE")
                for item in reported_criteria
                if isinstance(item, dict)
            }
            if "FAIL" in reported_results:
                overall = "FAIL"
            elif not reported_criteria or "INCONCLUSIVE" in reported_results:
                overall = "INCONCLUSIVE"
        engine_criteria: list[dict[str, Any]] = []
        if engine.normalized:
            for item in engine.normalized.get("criterion_results", []):
                engine_criteria.append(
                    {
                        "criterion-id": item.get("criterion_id", "ENGINE-UNKNOWN"),
                        "result": item.get("result", "INCONCLUSIVE"),
                        "evidence-refs": item.get("evidence_refs", []),
                        "notes": item.get("notes", ""),
                    }
                )
        return {
            "result": overall,
            "criterion-results": [*local, *engine_criteria],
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
