from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import (
    RESUME_CHECKPOINT,
    RESUME_NOT_RESUMABLE,
    RESUME_PRE_EXECUTION_UNBLOCK,
    KimRuntime,
)
from kim_os.engines.base import EngineCapability, EngineResult
from kim_os.engines.mock import MockAdapter
from kim_os.errors import (
    CheckpointValidationError,
    EngineInvocationError,
    InvalidTransitionError,
    LedgerIntegrityError,
)
from kim_os.ui import ConsoleUI
from kim_os.util import new_id


FIXTURE_PATH = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "run-78db294f-00c3-400a-9129-3eccb4465109.json"
)


class ToggleCapabilityAdapter(MockAdapter):
    def __init__(self, *, fail_invocation: bool = False) -> None:
        super().__init__(fail_invocation=fail_invocation)
        self.available = True
        self.invocation_count = 0

    def detect(self) -> EngineCapability:
        capability = super().detect()
        if self.available:
            return capability
        return EngineCapability(
            capability.engine_id,
            capability.display_name,
            "UNAVAILABLE",
            capability.implementation_status,
            capability.client_version,
            capability.executable,
            (),
            "simulated unresolved engine blocker",
        )

    def invoke(self, *, role, context_package, output_schema, instruction):
        self.invocation_count += 1
        result = super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )
        if result.ok:
            return result
        failure = dict(result.failure or {})
        failure["failure-code"] = "ENGINE_UNAVAILABLE"
        return EngineResult(
            result.ok,
            result.role,
            result.invocation_id,
            result.context_package_id,
            result.normalized,
            result.stdout,
            result.stderr,
            result.exit_code,
            failure,
            result.provenance,
        )


class VerificationInterruptAdapter(MockAdapter):
    def invoke(self, *, role, context_package, output_schema, instruction):
        if role == "VERIFICATION":
            raise RuntimeError("simulated post-execution interruption")
        return super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )


class ResumeDispatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = Path(__file__).resolve().parents[1]
        self.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def runtime(self, adapter=None, result: str = "PASS") -> KimRuntime:
        return KimRuntime.create(
            self.repo,
            state_root=self.base / new_id("state"),
            adapter=adapter or MockAdapter(result),
        )

    def intent(self, project: str = "project") -> dict:
        return {
            "project-purpose": "Skapa ett säkert testprojekt med å, ä och ö",
            "requested-workspace": str(self.base / project),
            "constraints": ["local only", "no remote"],
            "actor-label": "fixture-owner",
            "project-name": project,
        }

    def utf8_blocked_fixture(self) -> tuple[KimRuntime, ToggleCapabilityAdapter, str]:
        adapter = ToggleCapabilityAdapter(fail_invocation=True)
        runtime = self.runtime(adapter)
        source_run_id = self.fixture["source-run-id"]
        used_fixture_id = False

        def fixture_ids(prefix: str) -> str:
            nonlocal used_fixture_id
            if prefix == "run" and not used_fixture_id:
                used_fixture_id = True
                return source_run_id
            return new_id(prefix)

        fixture_intent = self.fixture["intent"]
        with patch("kim_os.core.new_id", side_effect=fixture_ids):
            with self.assertRaises(EngineInvocationError):
                runtime.create_project_run(
                    {
                        "project-purpose": fixture_intent["project-purpose"],
                        "requested-workspace": str(
                            self.base / fixture_intent["requested-workspace-name"]
                        ),
                        "constraints": fixture_intent["constraints"],
                        "actor-label": fixture_intent["actor-label"],
                        "project-name": fixture_intent["project-name"],
                    }
                )
        run = runtime.run_store.get(source_run_id)
        expected = self.fixture["expected-block"]
        self.assertEqual(expected["current-state"], run["current-state"])
        self.assertEqual(expected["blocked-from-state"], run["blocker"]["blocked-from-state"])
        self.assertEqual(expected["blocker-reason"], run["blocker"]["blocker-reason"])
        self.assertEqual(expected["execution-started"], run["blocker"]["execution-started"])
        self.assertEqual(expected["verified-checkpoint-id"], run["blocker"]["verified-checkpoint-id"])
        self.assertEqual(expected["last-event"], run["last-event"])
        self.assertEqual(expected["next-action"], run["next-action"])
        self.assertEqual(expected["checkpoint-count"], len(runtime.checkpoint_store.list(source_run_id)))
        return runtime, adapter, source_run_id

    def approved_run(self, runtime: KimRuntime, project: str = "project") -> str:
        contract = runtime.create_project_run(self.intent(project))
        run_id = contract["run-id"]
        runtime.approve_contract(run_id, "fixture-owner")
        runtime.confirm_workspace(run_id, "fixture-owner")
        return run_id

    def test_utf8_fixture_pre_execution_unblocks_and_restarts_understanding(self):
        runtime, adapter, run_id = self.utf8_blocked_fixture()
        before_events = runtime.ledger.read(run_id)
        before_intent = (runtime.paths.run(run_id) / "intent.json").read_bytes()

        classification = runtime.classify_resume(run_id)
        self.assertEqual(RESUME_PRE_EXECUTION_UNBLOCK, classification["resume-type"])
        self.assertEqual("UNDERSTANDING", classification["target-state"])
        adapter.fail_invocation = False
        outcome = runtime.resume_run(run_id)

        self.assertEqual("RESOLVED", outcome["blocker-status"])
        self.assertIsNotNone(outcome["contract"])
        self.assertEqual("AWAITING_OWNER_APPROVAL", outcome["run"]["current-state"])
        self.assertEqual(before_intent, (runtime.paths.run(run_id) / "intent.json").read_bytes())
        after_events = runtime.ledger.read(run_id)
        self.assertEqual(before_events, after_events[: len(before_events)])
        self.assertEqual(1, sum(event["event-type"] == "INTENT_REGISTERED" for event in after_events))
        new_types = [event["event-type"] for event in after_events[len(before_events) :]]
        self.assertLess(new_types.index("AUTHORITY_REVALIDATED"), new_types.index("RUN_UNBLOCKED"))
        self.assertLess(new_types.index("RUN_UNBLOCKED"), new_types.index("UNDERSTANDING_STARTED"))
        self.assertLess(new_types.index("UNDERSTANDING_STARTED"), new_types.index("ADAPTER_SELECTED"))
        self.assertIn("CONTRACT_REVISION_CREATED", new_types)
        self.assertNotIn("RESUME_REQUESTED", new_types)
        self.assertNotIn("CHECKPOINT_VERIFIED", new_types)
        self.assertNotIn("RUN_RESUMED", new_types)
        self.assertEqual(1, len(runtime.run_store.list_contracts(run_id)))
        self.assertEqual(2, adapter.invocation_count)

    def test_pre_execution_blocker_still_active_remains_blocked(self):
        runtime, adapter, run_id = self.utf8_blocked_fixture()
        adapter.available = False
        before_ledger = (runtime.paths.events / f"{run_id}.jsonl").read_bytes()
        with self.assertRaisesRegex(InvalidTransitionError, "condition remains active"):
            runtime.resume_run(run_id)
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])
        self.assertEqual(before_ledger, (runtime.paths.events / f"{run_id}.jsonl").read_bytes())
        self.assertEqual([], runtime.run_store.list_contracts(run_id))

    def test_revision_adapter_failure_unblock_reuses_recorded_change(self):
        adapter = ToggleCapabilityAdapter()
        runtime = self.runtime(adapter)
        r1 = runtime.create_project_run(self.intent("revision-unblock"))
        run_id = r1["run-id"]
        change = "Skjut upp owner-beslutet men behåll övrig omfattning."
        adapter.fail_invocation = True
        with self.assertRaises(EngineInvocationError):
            runtime.request_change(run_id, "fixture-owner", change)
        before_events = runtime.ledger.read(run_id)
        before_approvals = runtime.approval_store.list_actions(run_id)

        adapter.fail_invocation = False
        outcome = runtime.resume_run(run_id)

        r2 = outcome["contract"]
        after_events = runtime.ledger.read(run_id)
        self.assertEqual(before_events, after_events[: len(before_events)])
        self.assertEqual(change, r2["change-reason"])
        self.assertEqual(1, len(r2["human-input-refs"]))
        self.assertEqual(2, len(runtime.run_store.list_contracts(run_id)))
        self.assertEqual(before_approvals, runtime.approval_store.list_actions(run_id))
        self.assertEqual(1, sum(e["event-type"] == "HUMAN_INPUT_RECORDED" for e in after_events))
        self.assertEqual(1, sum(e["event-type"] == "CHANGE_REQUESTED" for e in after_events))
        self.assertEqual("AWAITING_OWNER_APPROVAL", outcome["run"]["current-state"])

    def test_post_execution_blocked_without_checkpoint_is_refused(self):
        runtime = self.runtime(VerificationInterruptAdapter())
        run_id = self.approved_run(runtime, "post-exec-no-checkpoint")
        with self.assertRaises(RuntimeError):
            runtime.execute_confirmed(run_id)
        for path in (runtime.paths.checkpoints / run_id).glob("*.json"):
            path.unlink()
        run = runtime.run_store.get(run_id)
        run["latest-verified-checkpoint-id"] = None
        blocker = {
            "blocker-id": new_id("blocker"),
            "blocker-reason": "PROCESS_INTERRUPTED",
            "blocked-from-state": "VERIFYING",
            "blocked-at-event-cursor": run["event-cursor"] + 1,
            "execution-started": True,
            "verified-checkpoint-id": None,
            "missing-or-failed-guard": "PROCESS_CONTINUITY",
            "resolution-condition": "A verified checkpoint is required",
        }
        run["blocker"] = blocker
        run["next-action"] = "RESUME_FROM_CHECKPOINT"
        runtime._emit(
            run,
            "RUN_BLOCKED",
            actor={"type": "core", "id": "test"},
            payload={"blocker": blocker},
            to_state="BLOCKED",
        )
        classification = runtime.classify_resume(run_id)
        self.assertEqual(RESUME_NOT_RESUMABLE, classification["resume-type"])
        with self.assertRaises(InvalidTransitionError):
            runtime.resume_run(run_id)
        self.assertNotIn("RUN_RESUMED", [event["event-type"] for event in runtime.ledger.read(run_id)])

    def test_post_execution_tampered_checkpoint_is_refused(self):
        runtime = self.runtime(result="INCONCLUSIVE")
        run_id = self.approved_run(runtime, "tampered-checkpoint")
        runtime.execute_confirmed(run_id)
        run = runtime.run_store.get(run_id)
        checkpoint_id = run["latest-verified-checkpoint-id"]
        checkpoint_path = runtime.paths.checkpoints / run_id / f"{checkpoint_id}.json"
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        checkpoint["contract-hash"] = "0" * 64
        checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")

        self.assertEqual(RESUME_CHECKPOINT, runtime.classify_resume(run_id)["resume-type"])
        with self.assertRaises(CheckpointValidationError):
            runtime.resume_run(run_id)
        event_types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        self.assertIn("RESUME_REQUESTED", event_types)
        self.assertIn("CHECKPOINT_REJECTED", event_types)
        self.assertNotIn("RUN_RESUMED", event_types)
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])

    def test_post_execution_valid_checkpoint_uses_checkpoint_resume(self):
        runtime = self.runtime(result="INCONCLUSIVE")
        run_id = self.approved_run(runtime, "valid-checkpoint")
        runtime.execute_confirmed(run_id)
        classification = runtime.classify_resume(run_id)
        self.assertEqual(RESUME_CHECKPOINT, classification["resume-type"])
        outcome = runtime.resume_run(run_id)
        self.assertEqual("PLANNED", outcome["run"]["current-state"])
        event_types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        required = [
            "RESUME_REQUESTED",
            "CHECKPOINT_VERIFIED",
            "AUTHORITY_REVALIDATED",
            "RUN_UNBLOCKED",
            "RUN_RESUMED",
            "RUN_PLANNED",
        ]
        positions = [max(index for index, value in enumerate(event_types) if value == item) for item in required]
        self.assertEqual(sorted(positions), positions)
        before_duplicate = (runtime.paths.events / f"{run_id}.jsonl").read_bytes()
        with self.assertRaises(InvalidTransitionError):
            runtime.resume_run(run_id)
        self.assertEqual(
            before_duplicate,
            (runtime.paths.events / f"{run_id}.jsonl").read_bytes(),
        )

    def test_complete_failed_and_cancelled_are_not_resumable(self):
        complete_runtime = self.runtime()
        complete_id = self.approved_run(complete_runtime, "complete")
        complete_runtime.execute_confirmed(complete_id)
        self.assertEqual(
            RESUME_NOT_RESUMABLE,
            complete_runtime.classify_resume(complete_id)["resume-type"],
        )

        cancelled_runtime = self.runtime()
        contract = cancelled_runtime.create_project_run(self.intent("cancelled"))
        cancelled_runtime.cancel_run(contract["run-id"], "fixture-owner")
        self.assertEqual(
            RESUME_NOT_RESUMABLE,
            cancelled_runtime.classify_resume(contract["run-id"])["resume-type"],
        )

        failed_runtime = self.runtime()
        failed_id = self.approved_run(failed_runtime, "failed")

        def unrecoverable_write(**_):
            raise RuntimeError("simulated unrecoverable execution failure")

        failed_runtime.skill.write_package = unrecoverable_write
        with self.assertRaises(RuntimeError):
            failed_runtime.execute_confirmed(failed_id)
        failed_run = failed_runtime.run_store.get(failed_id)
        failed_runtime._emit(
            failed_run,
            "RUN_FAILED",
            actor={"type": "core", "id": "test"},
            payload={"failure-code": "TEST_UNRECOVERABLE"},
            to_state="FAILED",
        )
        self.assertEqual(
            RESUME_NOT_RESUMABLE,
            failed_runtime.classify_resume(failed_id)["resume-type"],
        )

    def test_unknown_blocked_from_state_is_refused(self):
        runtime, _, run_id = self.utf8_blocked_fixture()
        run = runtime.run_store.get(run_id)
        run["blocker"]["blocked-from-state"] = "UNKNOWN_STATE"
        runtime.run_store.save_projection(run)
        with self.assertRaisesRegex(InvalidTransitionError, "blocker projection"):
            runtime.classify_resume(run_id)

    def test_event_chain_tamper_is_refused_without_progression(self):
        runtime, _, run_id = self.utf8_blocked_fixture()
        ledger_path = runtime.paths.events / f"{run_id}.jsonl"
        lines = ledger_path.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[1])
        event["payload"]["tampered"] = True
        lines[1] = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaises(LedgerIntegrityError):
            runtime.classify_resume(run_id)
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])

    def test_duplicate_pre_execution_resume_is_idempotent_and_safe(self):
        runtime, adapter, run_id = self.utf8_blocked_fixture()
        adapter.fail_invocation = False
        runtime.resume_run(run_id)
        before_ledger = (runtime.paths.events / f"{run_id}.jsonl").read_bytes()
        before_intent = (runtime.paths.run(run_id) / "intent.json").read_bytes()
        with self.assertRaises(InvalidTransitionError):
            runtime.resume_run(run_id)
        self.assertEqual(before_ledger, (runtime.paths.events / f"{run_id}.jsonl").read_bytes())
        self.assertEqual(before_intent, (runtime.paths.run(run_id) / "intent.json").read_bytes())

    def test_launcher_displays_selected_resume_type(self):
        runtime, adapter, run_id = self.utf8_blocked_fixture()
        adapter.fail_invocation = False
        output: list[str] = []
        answers = iter(["b"])
        ConsoleUI(runtime, input_fn=lambda _: next(answers), output_fn=output.append).resume(run_id)
        rendered = "\n".join(output)
        self.assertIn("Resume type: PRE_EXECUTION_UNBLOCK", rendered)
        self.assertIn("Previous state: BLOCKED", rendered)
        self.assertIn("Blocked phase: UNDERSTANDING", rendered)
        self.assertIn("Reason: ENGINE_UNAVAILABLE", rendered)
        self.assertIn("Blocker status: RESOLVED", rendered)


if __name__ == "__main__":
    unittest.main()
