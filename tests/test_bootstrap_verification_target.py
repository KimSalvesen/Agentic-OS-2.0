from __future__ import annotations

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import KimRuntime  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.ui import ConsoleUI  # noqa: E402
from kim_os.verification import (  # noqa: E402
    BOOTSTRAP_VERIFICATION_TARGET,
    PROJECT_ACCEPTANCE_NOTE,
    PROJECT_ACCEPTANCE_STATUS,
)


FUTURE_PROJECT_CRITERIA = [
    {
        "criterion_id": "AC-001",
        "rule": "The future implementation contains main.py.",
        "evidence": "Future source inspection",
        "severity": "MANDATORY",
    },
    {
        "criterion_id": "AC-002",
        "rule": "The future CLI prints Hej, Ada!.",
        "evidence": "Future captured stdout and exit status",
        "severity": "MANDATORY",
    },
]


class FutureProjectCriteriaAdapter(MockAdapter):
    """Supplies product DoD criteria while asserting that verification targets bootstrap."""

    def __init__(self, verification_result: str = "PASS") -> None:
        super().__init__(verification_result)
        self.verification_contexts: list[dict] = []

    def invoke(self, *, role, context_package, output_schema, instruction):
        result = super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )
        if role == "UNDERSTANDING":
            normalized = deepcopy(result.normalized)
            normalized["acceptance_criteria"] = deepcopy(FUTURE_PROJECT_CRITERIA)
            return replace(result, normalized=normalized)
        self.verification_contexts.append(deepcopy(context_package))
        extra = context_package["extra"]
        if extra["verification-target"] != BOOTSTRAP_VERIFICATION_TARGET:
            return replace(
                result,
                normalized={
                    "result": "INCONCLUSIVE",
                    "criterion_results": [],
                    "findings": ["Wrong verification target"],
                },
            )
        if extra["project-acceptance-criteria-status"] != PROJECT_ACCEPTANCE_STATUS:
            return replace(
                result,
                normalized={
                    "result": "INCONCLUSIVE",
                    "criterion_results": [],
                    "findings": ["Project criteria were not deferred"],
                },
            )
        return result


class BootstrapVerificationTargetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = Path(__file__).resolve().parents[1]

    def tearDown(self) -> None:
        self.temp.cleanup()

    def runtime(self, adapter=None) -> KimRuntime:
        return KimRuntime.create(
            self.repo,
            state_root=self.base / "state",
            adapter=adapter or FutureProjectCriteriaAdapter(),
        )

    def intent(self, name: str = "bootstrap-target") -> dict:
        return {
            "project-purpose": "Create a future local Python greeting CLI",
            "requested-workspace": str(self.base / name),
            "constraints": ["local only", "standard library"],
            "actor-label": "test-owner",
            "project-name": name,
        }

    def completed(self, adapter=None, name: str = "bootstrap-target"):
        runtime = self.runtime(adapter)
        contract = runtime.create_project_run(self.intent(name))
        run_id = contract["run-id"]
        runtime.approve_and_run(run_id, "test-owner")
        outcome = runtime.execute_confirmed(run_id)
        return runtime, contract, outcome

    @staticmethod
    def criteria_by_id(results: list[dict]) -> dict[str, dict]:
        return {item["criterion-id"]: item for item in results}

    def local_checks(self, runtime: KimRuntime, run_id: str, *, event_chain=True):
        run = runtime.run_store.get(run_id)
        contract = runtime.run_store.get_contract(run_id, run["approved-contract-revision-id"])
        package = Path(run["project-workspace"]) / "KIM-BOOTSTRAP"
        manifest = json.loads((package / "bootstrap-manifest.json").read_text(encoding="utf-8"))
        checkpoint = runtime.checkpoint_store.get(run_id, run["latest-verified-checkpoint-id"])
        approval = runtime._approval_for_run(run)
        envelope = runtime.run_store.get_execution_envelope(
            run_id, checkpoint["execution-envelope"]["envelope-id"]
        )
        chain = runtime.ledger.verify(run_id)
        chain_record = (
            {"valid": chain.valid, "sequence": chain.sequence, "head-hash": chain.head_hash}
            if event_chain
            else None
        )
        return runtime.verifier.local_checks(
            run=run,
            contract=contract,
            manifest=manifest,
            checkpoint=checkpoint,
            approval=approval,
            execution_envelope=envelope,
            approval_records=runtime.approval_store.list_actions(run_id),
            event_chain=chain_record,
        )

    def test_valid_package_passes_and_future_project_criteria_are_not_evaluated(self):
        adapter = FutureProjectCriteriaAdapter("PASS")
        runtime, contract, outcome = self.completed(adapter)
        receipt = outcome["receipt"]

        self.assertEqual("COMPLETE", runtime.run_store.get(contract["run-id"])["current-state"])
        self.assertEqual("PASS", receipt["verification-result"])
        self.assertEqual("PASS", receipt["bootstrap-result"])
        self.assertEqual(BOOTSTRAP_VERIFICATION_TARGET, receipt["verification-target"])
        self.assertEqual("NOT_STARTED", receipt["project-implementation-status"])
        self.assertEqual(PROJECT_ACCEPTANCE_STATUS, receipt["project-acceptance-criteria-status"])
        self.assertEqual("NOT_APPLICABLE_AT_BOOTSTRAP", receipt["owner-result-acceptance"])
        self.assertEqual(
            ["NOT_EVALUATED", "NOT_EVALUATED"],
            [item["status"] for item in receipt["project-acceptance-criteria"]],
        )
        self.assertTrue(
            all(item["note"] == PROJECT_ACCEPTANCE_NOTE for item in receipt["project-acceptance-criteria"])
        )
        self.assertFalse(
            any(item["criterion-id"].startswith("AC-") for item in receipt["criterion-results"])
        )
        self.assertEqual("INDEPENDENCE_LEVEL_1", receipt["verifier"]["independence-level"])
        self.assertEqual(1, len(adapter.verification_contexts))

    def test_project_criteria_are_preserved_as_handoff_requirements(self):
        _, contract, outcome = self.completed()
        package = Path(outcome["run"]["project-workspace"]) / "KIM-BOOTSTRAP"
        criteria_artifact = json.loads((package / "acceptance-criteria.json").read_text(encoding="utf-8"))
        handoff = json.loads((package / "handoff.json").read_text(encoding="utf-8"))

        self.assertEqual(contract["payload"]["acceptance_criteria"], criteria_artifact["content"])
        self.assertEqual(FUTURE_PROJECT_CRITERIA, criteria_artifact["content"])
        self.assertIn("acceptance-criteria.json", handoff["content"]["artifact-index"])

    def test_missing_mandatory_artifact_is_fail(self):
        runtime, contract, outcome = self.completed()
        package = Path(outcome["run"]["project-workspace"]) / "KIM-BOOTSTRAP"
        (package / "assumptions.json").unlink()

        criteria = self.criteria_by_id(self.local_checks(runtime, contract["run-id"]))
        self.assertEqual("FAIL", criteria["V-OUTPUTS"]["result"])
        self.assertEqual("FAIL", criteria["V-SCHEMA"]["result"])

    def test_tampered_artifact_is_fail(self):
        runtime, contract, outcome = self.completed()
        package = Path(outcome["run"]["project-workspace"]) / "KIM-BOOTSTRAP"
        assumptions = package / "assumptions.json"
        record = json.loads(assumptions.read_text(encoding="utf-8"))
        record["content"].append({"tampered": True})
        assumptions.write_text(json.dumps(record), encoding="utf-8")

        criteria = self.criteria_by_id(self.local_checks(runtime, contract["run-id"]))
        self.assertEqual("FAIL", criteria["V-SCHEMA"]["result"])
        self.assertEqual("FAIL", criteria["V-HASHES"]["result"])

    def test_missing_required_provenance_is_inconclusive(self):
        runtime, contract, _ = self.completed()
        criteria = self.criteria_by_id(
            self.local_checks(runtime, contract["run-id"], event_chain=False)
        )
        self.assertEqual("INCONCLUSIVE", criteria["V-PROVENANCE"]["result"])

    def test_receipt_cannot_be_read_as_project_completion(self):
        _, _, outcome = self.completed()
        rendered = ConsoleUI.render_receipt(outcome["receipt"])
        self.assertIn("Verification target: BOOTSTRAP_PACKAGE", rendered)
        self.assertIn("Bootstrap result: PASS", rendered)
        self.assertIn("Project implementation status: NOT_STARTED", rendered)
        self.assertIn("Project acceptance criteria: NOT_EVALUATED", rendered)
        self.assertIn("Owner result acceptance: NOT_APPLICABLE_AT_BOOTSTRAP", rendered)

    def test_checkpoint_recovery_reuses_artifacts_and_preserves_immutable_prefix(self):
        adapter = FutureProjectCriteriaAdapter("INCONCLUSIVE")
        runtime, contract, first = self.completed(adapter, "recovery")
        run_id = contract["run-id"]
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])

        intent_path = runtime.paths.run(run_id) / "intent.json"
        contract_path = runtime.paths.run(run_id) / "contracts" / "revision-0001.json"
        ledger_path = runtime.paths.events / f"{run_id}.jsonl"
        package = Path(first["run"]["project-workspace"]) / "KIM-BOOTSTRAP"
        intent_before = intent_path.read_bytes()
        contract_before = contract_path.read_bytes()
        ledger_prefix = ledger_path.read_bytes()
        artifact_bytes = {path.name: path.read_bytes() for path in package.iterdir()}
        approval_count = len(runtime.approval_store.list_actions(run_id))
        envelope_id = runtime.run_store.get(run_id)["execution-envelope-id"]
        old_checkpoints = {
            path.name: path.read_bytes()
            for path in (runtime.paths.checkpoints / run_id).iterdir()
        }

        adapter.verification_result = "PASS"
        resumed = runtime.resume_run(run_id)
        self.assertEqual("CHECKPOINT_RESUME", resumed["resume-type"])
        second = runtime.execute_confirmed(run_id, allow_owned_resume=True)

        self.assertEqual("COMPLETE", runtime.run_store.get(run_id)["current-state"])
        self.assertEqual("PASS", second["receipt"]["bootstrap-result"])
        self.assertEqual(PROJECT_ACCEPTANCE_STATUS, second["receipt"]["project-acceptance-criteria-status"])
        self.assertEqual(approval_count, len(runtime.approval_store.list_actions(run_id)))
        terminal_run = runtime.run_store.get(run_id)
        self.assertIsNone(terminal_run["execution-envelope-id"])
        self.assertEqual(envelope_id, terminal_run["last-execution-envelope-id"])
        self.assertEqual("TERMINATED", terminal_run["execution-envelope-effective-status"])
        self.assertEqual(intent_before, intent_path.read_bytes())
        self.assertEqual(contract_before, contract_path.read_bytes())
        self.assertTrue(ledger_path.read_bytes().startswith(ledger_prefix))
        self.assertEqual(artifact_bytes, {path.name: path.read_bytes() for path in package.iterdir()})
        self.assertEqual(
            old_checkpoints,
            {
                name: (runtime.paths.checkpoints / run_id / name).read_bytes()
                for name in old_checkpoints
            },
        )
        appended_types = [
            event["event-type"]
            for event in runtime.ledger.read(run_id)
            if event["sequence"] > len(ledger_prefix.splitlines())
        ]
        self.assertIn("RESUME_REQUESTED", appended_types)
        self.assertIn("RUN_RESUMED", appended_types)
        self.assertIn("RUN_COMPLETED", appended_types)
        self.assertNotIn("EXPERIMENTAL.OWNER_ACTION_RECORDED", appended_types)
        self.assertNotIn("CONTRACT_REVISION_CREATED", appended_types)


class MainMenuInputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(__file__).resolve().parents[1]
        self.runtime = KimRuntime.create(
            self.repo,
            state_root=Path(self.temp.name) / "state",
            adapter=MockAdapter(),
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_blank_main_menu_input_is_ignored(self):
        output: list[str] = []
        answers = iter(["", "", "0"])
        self.assertEqual(
            0,
            ConsoleUI(
                self.runtime,
                input_fn=lambda _: next(answers),
                output_fn=output.append,
            ).run(),
        )
        self.assertNotIn("Ogiltigt val.", output)

    def test_nonempty_invalid_main_menu_input_is_reported(self):
        output: list[str] = []
        answers = iter(["fel", "0"])
        self.assertEqual(
            0,
            ConsoleUI(
                self.runtime,
                input_fn=lambda _: next(answers),
                output_fn=output.append,
            ).run(),
        )
        self.assertEqual(1, output.count("Ogiltigt val."))
