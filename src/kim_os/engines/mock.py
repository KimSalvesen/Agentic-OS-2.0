"""Deterministic adapter for tests and explicit mock demonstrations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ..util import new_id, utc_now
from .base import EngineAdapter, EngineCapability, EngineResult


class MockAdapter(EngineAdapter):
    adapter_id = "adapter.mock.experimental.v1"
    adapter_version = "0.1.0"

    def __init__(self, verification_result: str = "PASS", fail_invocation: bool = False):
        self.verification_result = verification_result
        self.fail_invocation = fail_invocation

    def detect(self) -> EngineCapability:
        return EngineCapability(
            "mock",
            "Mock (test only)",
            "AVAILABLE",
            "TEST_ONLY",
            "1.0",
            None,
            ("UNDERSTANDING", "VERIFICATION"),
        )

    def invoke(
        self,
        *,
        role: str,
        context_package: dict[str, Any],
        output_schema: dict[str, Any],
        instruction: str,
    ) -> EngineResult:
        invocation_id = new_id("inv")
        provenance = {
            "adapter-id": self.adapter_id,
            "adapter-version": self.adapter_version,
            "provider": "local-test",
            "engine-family": "mock",
            "model-id": "deterministic-mock",
            "model-version": "1.0",
            "client-version": "1.0",
            "invocation-id": invocation_id,
            "context-package-id": context_package["context-package-id"],
            "context-package-hash": context_package["package-hash"],
            "started-at": utc_now(),
            "completed-at": utc_now(),
            "usage": "NOT_AVAILABLE",
            "cost": "NOT_AVAILABLE",
        }
        if self.fail_invocation:
            return EngineResult(
                False,
                role,
                invocation_id,
                context_package["context-package-id"],
                None,
                "",
                "mock failure",
                9,
                {"failure-class": "ENGINE", "failure-code": "ENGINE_NONZERO_EXIT"},
                provenance,
            )
        intent = context_package.get("intent", {})
        if role == "UNDERSTANDING":
            goal = intent.get("project-purpose", "Skapa ett avgränsat projekt")
            normalized: dict[str, Any] = {
                "goal": goal,
                "workspace_root": intent.get("normalized-workspace", "UNKNOWN"),
                "verified_facts": [
                    {"fact": f"Begärd projektrot: {intent.get('normalized-workspace', 'UNKNOWN')}", "evidence": "immutable intent", "validation": "PASS"}
                ],
                "assumptions": [
                    {"assumption": "Projektet är nytt", "impact": "Existing-project workflow används inte", "validation_plan": "Kontrollera att target är tomt"}
                ],
                "decisive_questions": [],
                "reversible_defaults": [
                    {"default_id": "default-structure", "affected_question_id": "none", "value": "Dokument-first bootstrap", "rationale": "Ofarligt och reversibelt", "rollback": "Ta bort den nya projektroten om den endast innehåller bootstrap-paketet", "selection_status": "AUTO_SELECTED"}
                ],
                "future_system_gates": [
                    {
                        "gate_id": "EXPERIMENTAL_APPROVE_AND_RUN_WORKSPACE_SCOPE",
                        "notice": "Workspace-write kräver explicit GODKÄNN OCH KÖR för exakt revision och projektrot.",
                        "condition": "Före första bootstrap-write",
                    }
                ],
                "scope": ["Skapa KIM-BOOTSTRAP med planeringsartefakter"],
                "out_of_scope": ["Applikationskod", "Remote", "Push", "Deployment", "Persistent governing memory"],
                "risks": [
                    {"risk_id": "risk-path", "description": "Fel workspace", "likelihood": "LOW", "impact": "MEDIUM", "mitigation": "Normalisera, visa och bekräfta exact path", "residual_risk": "LOW"}
                ],
                "project_structure": [
                    {"path": "src/", "purpose": "Framtida source; skapas inte av bootstrap"},
                    {"path": "tests/", "purpose": "Framtida tester; skapas inte av bootstrap"},
                ],
                "acceptance_criteria": [
                    {"criterion_id": "AC-01", "rule": "Alla bootstrap-artefakter finns och hashmatchar", "evidence": "artifact manifest", "severity": "MANDATORY"},
                    {"criterion_id": "AC-02", "rule": "Inga filer skapas utanför project root", "evidence": "path boundary verification", "severity": "MANDATORY"},
                ],
                "verification_plan": [
                    {"step": "Verifiera schema", "method": "deterministic local check", "expected_evidence": "criterion result"},
                    {"step": "Separat context review", "method": "independent adapter invocation", "expected_evidence": "normalized verifier result"},
                ],
            }
        else:
            normalized = {
                "result": self.verification_result,
                "criterion_results": [
                    {
                        "criterion_id": "ENGINE-REVIEW",
                        "result": self.verification_result,
                        "evidence_refs": ["canonical verification context"],
                        "notes": "Deterministic mock verifier",
                    }
                ],
                "findings": [],
            }
        return EngineResult(
            True,
            role,
            invocation_id,
            context_package["context-package-id"],
            deepcopy(normalized),
            "",
            "",
            0,
            None,
            provenance,
        )
