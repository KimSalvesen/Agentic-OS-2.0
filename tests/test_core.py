from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import KimRuntime
from kim_os.engines.mock import MockAdapter
from kim_os.errors import (
    CheckpointValidationError,
    EngineInvocationError,
    ExistingProjectError,
    ImmutableRecordError,
    InvalidTransitionError,
    MemoryElevationDisabled,
    WorkspaceBoundaryError,
)
from kim_os.registry import NavigationManifest, SkillRegistry
from kim_os.ui import ConsoleUI
from kim_os.util import hash_json, safe_child


class InterruptingAdapter(MockAdapter):
    def invoke(self, *, role, context_package, output_schema, instruction):
        if role == "VERIFICATION":
            raise RuntimeError("simulated process interruption")
        return super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )


class RuntimeTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = Path(__file__).resolve().parents[1]

    def tearDown(self) -> None:
        self.temp.cleanup()

    def runtime(self, result: str = "PASS", adapter=None) -> KimRuntime:
        return KimRuntime.create(
            self.repo,
            state_root=self.base / "state",
            adapter=adapter or MockAdapter(result),
        )

    def intent(self, project: str = "project") -> dict:
        return {
            "project-purpose": "Skapa ett säkert testprojekt",
            "requested-workspace": str(self.base / project),
            "constraints": ["lokalt", "ingen remote"],
            "actor-label": "test-owner-label",
            "project-name": project,
        }

    def new_run(self, runtime: KimRuntime, project: str = "project"):
        contract = runtime.create_project_run(self.intent(project))
        return contract["run-id"], contract

    def approved(self, runtime: KimRuntime, project: str = "project"):
        run_id, contract = self.new_run(runtime, project)
        runtime.approve_contract(run_id, "test-owner-label")
        return run_id, contract

    def completed(self, result: str = "PASS", project: str = "project"):
        runtime = self.runtime(result)
        run_id, contract = self.approved(runtime, project)
        runtime.confirm_workspace(run_id, "test-owner-label", git_init=False)
        outcome = runtime.execute_confirmed(run_id)
        return runtime, run_id, contract, outcome


class RegistryAndUITests(RuntimeTestCase):
    def test_menu_rendering(self):
        rendered = ConsoleUI.render_menu()
        self.assertIn("KIM / CADCAM AGENTIC OS", rendered)
        self.assertIn("Mode: EXPERIMENTAL", rendered)
        self.assertIn("1. Starta nytt projekt", rendered)
        self.assertIn("5. Inställningar", rendered)

    def test_skill_registry_has_exactly_one_experimental_domain_skill(self):
        registry = SkillRegistry()
        self.assertEqual(1, len(registry.executable()))
        skill = registry.get("project.bootstrap.v1")
        self.assertEqual("1.0.0", skill["skill-version"])
        self.assertEqual("PROPOSED — NOT ACTIVE", skill["definition-status"])
        self.assertEqual("EXPERIMENTAL_ACTIVE", skill["runtime-status"])

    def test_navigation_manifest_contains_no_skills(self):
        actions = NavigationManifest().list()
        self.assertEqual(5, len(actions))
        self.assertTrue(all("skill-id" not in action for action in actions))
        self.assertEqual("NONE", NavigationManifest.AUTHORITY)

    def test_system_view_reads_do_not_mutate_state(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        ledger_path = runtime.paths.events / f"{run_id}.jsonl"
        before = ledger_path.read_bytes()
        runtime.active_runs()
        runtime.pending_decisions()
        runtime.receipts()
        self.assertEqual(before, ledger_path.read_bytes())

    def test_utf8_is_preserved_in_runtime_records_and_bootstrap_manifest(self):
        runtime = self.runtime()
        intent = self.intent("Kim åäö")
        intent.update(
            {
                "project-purpose": "å ä ö Å Ä Ö — förståelse och begränsningar",
                "constraints": ["Verifiering — klar", "Kim "],
                "actor-label": "Kim ÅÄÖ",
            }
        )
        contract = runtime.create_project_run(intent)
        run_id = contract["run-id"]
        runtime.approve_contract(run_id, "Kim ÅÄÖ")
        runtime.confirm_workspace(run_id, "Kim ÅÄÖ", git_init=False)
        runtime.execute_confirmed(run_id)

        text_files = [
            *runtime.paths.root.rglob("*.json"),
            *runtime.paths.root.rglob("*.jsonl"),
            *(self.base / "Kim åäö").rglob("*.json"),
        ]
        self.assertTrue(text_files)
        decoded = [path.read_bytes().decode("utf-8", errors="strict") for path in text_files]
        combined = "\n".join(decoded)
        for expected in (
            "å ä ö Å Ä Ö",
            "förståelse",
            "begränsningar",
            "Verifiering — klar",
            "Kim ",
        ):
            self.assertIn(expected, combined)
        self.assertNotIn("\\u00e5", combined)
        self.assertTrue(list((runtime.paths.run(run_id) / "contracts").glob("*.json")))
        self.assertTrue((runtime.paths.events / f"{run_id}.jsonl").is_file())
        self.assertTrue(list((runtime.paths.receipts / run_id).glob("*.json")))
        self.assertTrue(list((runtime.paths.checkpoints / run_id).glob("*.json")))
        self.assertTrue(
            ((self.base / "Kim åäö") / "KIM-BOOTSTRAP" / "bootstrap-manifest.json").is_file()
        )

    def test_adapter_failure_is_saved_blocked_and_reported_without_raw_stderr(self):
        runtime = self.runtime(adapter=MockAdapter(fail_invocation=True))
        with self.assertRaises(EngineInvocationError) as raised:
            runtime.create_project_run(self.intent("failure-project"))
        run = runtime.run_store.list()[0]
        run_id = run["run-id"]
        message = str(raised.exception)
        self.assertIn(f"Run-id: {run_id}", message)
        self.assertIn("Fas: UNDERSTANDING", message)
        self.assertIn("Adapter: adapter.mock.experimental.v1", message)
        self.assertIn("Run-state har sparats som BLOCKED", message)
        self.assertIn("Visa aktiva körningar", message)
        self.assertNotIn("mock failure", message)

        self.assertEqual("BLOCKED", run["current-state"])
        self.assertEqual("ENGINE_NONZERO_EXIT", run["blocker"]["blocker-reason"])
        self.assertFalse(run["blocker"]["execution-started"])
        self.assertEqual([], run["artifacts"])
        self.assertEqual(run["intent-id"], runtime.run_store.get_intent(run_id)["intent-id"])
        events = runtime.ledger.read(run_id)
        self.assertEqual("RUN_BLOCKED", events[-1]["event-type"])
        self.assertEqual("ENGINE_NONZERO_EXIT", events[-1]["payload"]["failure"]["failure-code"])
        evidence = list((runtime.paths.run(run_id) / "invocations").glob("*.json"))
        self.assertEqual(1, len(evidence))
        self.assertIn("mock failure", evidence[0].read_text(encoding="utf-8", errors="strict"))
        self.assertEqual(run_id, runtime.active_runs()[0]["run-id"])
        output: list[str] = []
        ConsoleUI(runtime, input_fn=lambda _: "", output_fn=output.append).show_active_runs()
        rendered = "\n".join(output)
        self.assertIn(run_id, rendered)
        self.assertIn("BLOCKED", rendered)
        self.assertIn("RESOLVE_ENGINE_FAILURE", rendered)


class ImmutabilityAndDecisionTests(RuntimeTestCase):
    def test_intent_is_immutable(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        intent = runtime.run_store.get_intent(run_id)
        with self.assertRaises(ImmutableRecordError):
            runtime.run_store.save_intent(run_id, intent)

    def test_contract_revision_is_immutable(self):
        runtime = self.runtime()
        run_id, contract = self.new_run(runtime)
        with self.assertRaises(ImmutableRecordError):
            runtime.run_store.save_contract(run_id, contract)

    def test_approve_binds_exact_revision_and_hash(self):
        runtime = self.runtime()
        run_id, contract = self.new_run(runtime)
        action = runtime.approve_contract(run_id, "actor-a")
        run = runtime.run_store.get(run_id)
        self.assertEqual("APPROVED", run["current-state"])
        self.assertEqual("EXPERIMENTAL_OWNER_ACTION", action["record-type"])
        self.assertEqual("APPROVE", action["action"])
        self.assertEqual(contract["contract-revision-id"], action["exact-revision"])
        self.assertEqual(contract["contract-hash"], action["exact-hash"])
        self.assertEqual("NOT IMPLEMENTED", action["formal-owner-signing"])

    def test_request_change_preserves_revision_one(self):
        runtime = self.runtime()
        run_id, revision_one = self.new_run(runtime)
        original_bytes = (
            runtime.paths.run(run_id) / "contracts" / "revision-0001.json"
        ).read_bytes()
        revision_two = runtime.request_change(run_id, "actor-a", "Lägg till offline-krav")
        self.assertEqual(2, revision_two["revision-number"])
        self.assertEqual(revision_one["contract-revision-id"], revision_two["parent-revision-id"])
        self.assertNotEqual(revision_one["contract-hash"], revision_two["contract-hash"])
        self.assertEqual(
            original_bytes,
            (runtime.paths.run(run_id) / "contracts" / "revision-0001.json").read_bytes(),
        )
        actions = runtime.approval_store.list_actions(run_id)
        self.assertEqual("REQUEST_CHANGE", actions[-1]["action"])
        event_types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        self.assertIn("HUMAN_INPUT_RECORDED", event_types)
        self.assertIn("CHANGE_REQUESTED", event_types)
        self.assertNotIn("APPROVAL_REJECTED", event_types)

    def test_reject_blocks_without_execution(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        runtime.reject_contract(run_id, "actor-a")
        run = runtime.run_store.get(run_id)
        self.assertEqual("BLOCKED", run["current-state"])
        self.assertEqual("OWNER_REJECTED_REVISION", run["blocker"]["blocker-reason"])
        event_types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        self.assertNotIn("EXECUTION_STARTED", event_types)
        self.assertEqual(1, len(runtime.run_store.list_contracts(run_id)))

    def test_cancel_is_terminal_and_safe(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        runtime.cancel_run(run_id, "actor-a")
        self.assertEqual("CANCELLED", runtime.run_store.get(run_id)["current-state"])
        with self.assertRaises(InvalidTransitionError):
            runtime.cancel_run(run_id, "actor-a")

    def test_workspace_reject_is_explicit_and_writes_nothing(self):
        runtime = self.runtime()
        run_id, _ = self.approved(runtime)
        action = runtime.reject_workspace_proposal(run_id, "actor-a")
        self.assertEqual("REJECT", action["action"])
        self.assertEqual("WORKSPACE_WRITE_PROPOSAL", action["subject"]["type"])
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])
        self.assertFalse((self.base / "project").exists())

    def test_workspace_change_creates_new_contract_revision(self):
        runtime = self.runtime()
        run_id, revision_one = self.approved(runtime)
        revision_two = runtime.change_workspace_proposal(
            run_id, "actor-a", str(self.base / "project-two")
        )
        self.assertEqual(2, revision_two["revision-number"])
        run = runtime.run_store.get(run_id)
        self.assertEqual(str((self.base / "project-two").resolve()), run["project-workspace"])
        self.assertEqual("AWAITING_OWNER_APPROVAL", run["current-state"])
        self.assertEqual(revision_one["contract-revision-id"], revision_two["parent-revision-id"])


class LedgerCheckpointAndResumeTests(RuntimeTestCase):
    def test_event_chain_is_append_only_and_valid(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        verification = runtime.ledger.verify(run_id)
        self.assertTrue(verification.valid)
        events = runtime.ledger.read(run_id)
        self.assertEqual(list(range(1, len(events) + 1)), [event["sequence"] for event in events])
        self.assertEqual("GENESIS", events[0]["previous-event-hash"])

    def test_event_tamper_is_detected_and_blocks_append(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        path = runtime.paths.events / f"{run_id}.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[1])
        event["payload"]["tampered"] = True
        lines[1] = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(runtime.ledger.verify(run_id).valid)
        with self.assertRaises(Exception):
            runtime.ledger.append(
                run_id=run_id,
                intent_id=runtime.run_store.get(run_id)["intent-id"],
                event_type="RUN_PROGRESS_RECORDED",
                actor={"type": "core", "id": "test"},
                payload={},
            )

    def test_pre_execution_unblock_uses_no_checkpoint_or_resume_events(self):
        adapter = MockAdapter(fail_invocation=True)
        runtime = self.runtime(adapter=adapter)
        with self.assertRaises(EngineInvocationError):
            runtime.create_project_run(self.intent())
        run = runtime.run_store.list()[0]
        adapter.fail_invocation = False
        outcome = runtime.resume_run(run["run-id"])
        self.assertIsNotNone(outcome["contract"])
        types = [event["event-type"] for event in runtime.ledger.read(run["run-id"])]
        self.assertIn("RUN_UNBLOCKED", types)
        self.assertNotIn("RESUME_REQUESTED", types)
        self.assertNotIn("CHECKPOINT_VERIFIED", types)

    def test_checkpoint_validates(self):
        runtime, run_id, _, outcome = self.completed()
        checkpoint_id = outcome["receipt"]["checkpoint-id"]
        checkpoint = runtime.checkpoints.validate(run_id, checkpoint_id)
        self.assertEqual("VERIFIED", checkpoint["checkpoint-status"])

    def test_invalid_checkpoint_is_rejected(self):
        adapter = InterruptingAdapter()
        runtime = self.runtime(adapter=adapter)
        run_id, _ = self.approved(runtime)
        runtime.confirm_workspace(run_id, "actor-a")
        with self.assertRaises(RuntimeError):
            runtime.execute_confirmed(run_id)
        run = runtime.run_store.get(run_id)
        checkpoint_id = run["latest-verified-checkpoint-id"]
        path = runtime.paths.checkpoints / run_id / f"{checkpoint_id}.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record["contract-hash"] = "0" * 64
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(CheckpointValidationError):
            runtime.resume_checkpoint(run_id)
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])
        types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        self.assertIn("CHECKPOINT_REJECTED", types)

    def test_resume_reaches_planned_only_from_verified_checkpoint(self):
        adapter = InterruptingAdapter()
        runtime = self.runtime(adapter=adapter)
        run_id, _ = self.approved(runtime)
        runtime.confirm_workspace(run_id, "actor-a")
        with self.assertRaises(RuntimeError):
            runtime.execute_confirmed(run_id)
        resumed = runtime.resume_checkpoint(run_id)
        self.assertEqual("PLANNED", resumed["current-state"])
        types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        self.assertIn("RESUME_REQUESTED", types)
        self.assertIn("RUN_RESUMED", types)

    def test_resume_without_checkpoint_is_rejected(self):
        runtime = self.runtime()
        run_id, _ = self.new_run(runtime)
        with self.assertRaises(CheckpointValidationError):
            runtime.resume_checkpoint(run_id)


class SafetyAndVerificationTests(RuntimeTestCase):
    def test_workspace_path_boundary_rejects_source_repo(self):
        runtime = self.runtime()
        with self.assertRaises(WorkspaceBoundaryError):
            runtime.skill.validate_workspace(self.repo / "unsafe-project")
        with self.assertRaises(WorkspaceBoundaryError):
            safe_child(self.base / "project", "../escape.json")

    def test_existing_non_empty_project_is_refused(self):
        target = self.base / "existing"
        target.mkdir()
        (target / "README.md").write_text("existing", encoding="utf-8")
        runtime = self.runtime()
        with self.assertRaises(ExistingProjectError):
            runtime.create_project_run(self.intent("existing"))
        self.assertEqual([], runtime.run_store.list())

    def test_memory_elevation_is_disabled(self):
        runtime = self.runtime()
        with self.assertRaises(MemoryElevationDisabled):
            runtime.memory_store.elevate({"record-type": "PROJECT_FACT"})

    def test_receipt_generation_and_integrity(self):
        runtime, run_id, contract, outcome = self.completed()
        receipt = outcome["receipt"]
        supplied = receipt["integrity-hash"]
        material = {key: value for key, value in receipt.items() if key != "integrity-hash"}
        self.assertEqual(supplied, hash_json(material))
        self.assertEqual(contract["contract-revision-id"], receipt["contract-revision-id"])
        self.assertEqual("NOT IMPLEMENTED", receipt["formal-owner-signing"])
        self.assertEqual("DISABLED", receipt["persistent-governing-memory"])
        self.assertEqual("COMPLETE", runtime.run_store.get(run_id)["current-state"])

    def test_verifier_pass(self):
        runtime, run_id, _, outcome = self.completed("PASS")
        self.assertEqual("PASS", outcome["receipt"]["verification-result"])
        self.assertEqual("COMPLETE", runtime.run_store.get(run_id)["current-state"])
        self.assertEqual(
            "INDEPENDENCE_LEVEL_1", outcome["receipt"]["verifier"]["independence-level"]
        )

    def test_verifier_fail(self):
        runtime, run_id, _, outcome = self.completed("FAIL")
        self.assertEqual("FAIL", outcome["receipt"]["verification-result"])
        self.assertEqual("VERIFICATION_FAILED", runtime.run_store.get(run_id)["current-state"])

    def test_verifier_inconclusive(self):
        runtime, run_id, _, outcome = self.completed("INCONCLUSIVE")
        self.assertEqual("INCONCLUSIVE", outcome["receipt"]["verification-result"])
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])

    def test_full_mock_e2e_produces_only_bootstrap_package(self):
        runtime, _, _, outcome = self.completed("PASS")
        target = self.base / "project"
        self.assertEqual({"KIM-BOOTSTRAP"}, {item.name for item in target.iterdir()})
        package_files = {item.name for item in (target / "KIM-BOOTSTRAP").iterdir()}
        self.assertIn("understanding-contract.json", package_files)
        self.assertIn("handoff.json", package_files)
        self.assertIn("bootstrap-manifest.json", package_files)
        self.assertEqual("PASS", outcome["receipt"]["verification-result"])

    def test_settings_reject_authority_policy_fields(self):
        runtime = self.runtime()
        with self.assertRaises(ValueError):
            runtime.settings.update({"authority-policy": "ALLOW"})
