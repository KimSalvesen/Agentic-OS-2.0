from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import (  # noqa: E402
    CONTINUE_CURRENT_STATE,
    RESUME_NOT_RESUMABLE,
    KimRuntime,
)
from kim_os.engines.base import EngineCapability  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.errors import (  # noqa: E402
    CheckpointValidationError,
    InvalidTransitionError,
    RecordIntegrityError,
)
from kim_os.ui import ConsoleUI  # noqa: E402
from kim_os.util import hash_json  # noqa: E402


class CountingMockAdapter(MockAdapter):
    def __init__(self, *, delay: float = 0.0) -> None:
        super().__init__()
        self.delay = delay
        self.calls: list[str] = []

    def invoke(self, *, role, context_package, output_schema, instruction):
        self.calls.append(role)
        if self.delay:
            time.sleep(self.delay)
        return super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )


class CodexIdentitySlowMock(CountingMockAdapter):
    def detect(self) -> EngineCapability:
        return replace(
            super().detect(),
            engine_id="codex",
            display_name="Codex (slow deterministic test seam)",
        )


class Milestone2ConsolidatedFixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = Path(__file__).resolve().parents[1]
        self.actor = "qualification-test-operator"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def runtime(self, name: str, adapter=None) -> KimRuntime:
        return KimRuntime.create(
            self.repo,
            state_root=self.base / "state" / name,
            adapter=adapter or MockAdapter(),
        )

    def intent(self, name: str) -> dict:
        target = self.base / "workspaces" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        return {
            "project-purpose": "Create a disposable offline Python CLI bootstrap.",
            "requested-workspace": str(target),
            "constraints": ["offline", "no remote", "no deploy"],
            "actor-label": self.actor,
            "project-name": name,
            "desired-engine": "mock",
            "risk-level": "STANDARD",
        }

    def approved(self, name: str, adapter=None) -> tuple[KimRuntime, str, Path]:
        runtime = self.runtime(name, adapter)
        content = self.intent(name)
        contract = runtime.create_project_run(content)
        runtime.approve_and_run(contract["run-id"], self.actor)
        return runtime, contract["run-id"], Path(content["requested-workspace"])

    def test_interruption_after_contract_created_reuses_revision_without_adapter_reinvoke(self):
        adapter = CountingMockAdapter()
        runtime = self.runtime("contract-created", adapter)
        original_emit = runtime._emit
        captured: dict[str, str] = {}

        def interrupt_after_persisted_event(run, event_type, **kwargs):
            event = original_emit(run, event_type, **kwargs)
            if event_type == "CONTRACT_REVISION_CREATED" and not captured:
                captured["run-id"] = run["run-id"]
                raise KeyboardInterrupt
            return event

        runtime._emit = interrupt_after_persisted_event
        with self.assertRaises(KeyboardInterrupt):
            runtime.create_project_run(self.intent("contract-created"))
        run_id = captured["run-id"]
        prefix_events = runtime.ledger.read(run_id)
        prefix_bytes = (runtime.paths.events / f"{run_id}.jsonl").read_bytes()
        self.assertEqual(["UNDERSTANDING"], adapter.calls)
        self.assertEqual(1, len(runtime.run_store.list_contracts(run_id)))
        self.assertEqual("CONTRACT_REVISION_CREATED", prefix_events[-1]["event-type"])

        reopened = self.runtime("contract-created", adapter)
        classification = reopened.classify_dispatch(run_id)
        self.assertEqual(CONTINUE_CURRENT_STATE, classification["dispatch-type"])
        outcome = reopened.continue_current_state(run_id)
        self.assertEqual("AWAITING_OWNER_APPROVAL", outcome["run"]["current-state"])
        self.assertEqual(["UNDERSTANDING"], adapter.calls)
        self.assertEqual(1, len(reopened.run_store.list_contracts(run_id)))
        self.assertEqual(prefix_events, reopened.ledger.read(run_id)[: len(prefix_events)])
        self.assertTrue(
            (reopened.paths.events / f"{run_id}.jsonl").read_bytes().startswith(prefix_bytes)
        )
        self.assertEqual(
            0,
            len(
                [
                    item
                    for item in reopened.approval_store.list_actions(run_id)
                    if item["action"] in {"APPROVE", "APPROVE_AND_RUN"}
                ]
            ),
        )

        before_repeat = reopened.ledger.read(run_id)
        repeated = reopened.continue_current_state(run_id)
        self.assertEqual(
            outcome["contract"]["contract-revision-id"],
            repeated["contract"]["contract-revision-id"],
        )
        self.assertEqual(before_repeat, reopened.ledger.read(run_id))
        self.assertEqual(["UNDERSTANDING"], adapter.calls)

    def test_post_write_checkpoint_failures_are_durably_blocked(self):
        cases = (
            "missing-artifact",
            "modified-artifact",
            "checkpoint-hash-mismatch",
            "checkpoint-exception",
        )
        for case in cases:
            with self.subTest(case=case):
                runtime, run_id, target = self.approved(case)
                original_write = runtime.skill.write_package

                if case in {"missing-artifact", "modified-artifact"}:

                    def tampered_write(**kwargs):
                        manifest = original_write(**kwargs)
                        path = target / manifest["artifacts"][0]["relative-path"]
                        if case == "missing-artifact":
                            path.unlink()
                        else:
                            path.write_text(
                                path.read_text(encoding="utf-8") + "\nTAMPER",
                                encoding="utf-8",
                            )
                        return manifest

                    runtime.skill.write_package = tampered_write
                else:
                    original_create = runtime.checkpoints.create_verified
                    calls = 0

                    def fail_second_checkpoint(**kwargs):
                        nonlocal calls
                        calls += 1
                        if calls == 2:
                            if case == "checkpoint-exception":
                                raise RuntimeError("simulated checkpoint creation failure")
                            checkpoint = original_create(**kwargs)
                            path = (
                                runtime.paths.checkpoints
                                / run_id
                                / f"{checkpoint['checkpoint-id']}.json"
                            )
                            changed = json.loads(path.read_text(encoding="utf-8"))
                            changed["checkpoint-hash"] = "0" * 64
                            path.write_text(
                                json.dumps(changed, ensure_ascii=False, indent=2),
                                encoding="utf-8",
                            )
                            return checkpoint
                        return original_create(**kwargs)

                    runtime.checkpoints.create_verified = fail_second_checkpoint

                with self.assertRaises(CheckpointValidationError):
                    runtime.execute_confirmed(run_id)
                blocked = runtime.run_store.get(run_id)
                self.assertEqual("BLOCKED", blocked["current-state"])
                self.assertEqual("CANCEL_OR_SUPERSEDE", blocked["next-action"])
                self.assertIsNotNone(blocked["blocker"])
                self.assertEqual(
                    "POST_EXECUTION_CHECKPOINT_INTEGRITY",
                    blocked["blocker"]["missing-or-failed-guard"],
                )
                self.assertIsNone(blocked["blocker"]["verified-checkpoint-id"])
                self.assertEqual([], runtime.receipt_store.list(run_id))
                self.assertTrue(runtime.ledger.verify(run_id).valid)
                self.assertTrue(target.exists())

                reopened = self.runtime(case)
                before = reopened.ledger.read(run_id)
                first = reopened.classify_resume(run_id)
                second = reopened.classify_resume(run_id)
                self.assertEqual(RESUME_NOT_RESUMABLE, first["resume-type"])
                self.assertEqual(first, second)
                self.assertEqual(before, reopened.ledger.read(run_id))

    def test_stale_or_substituted_approval_never_issues_receipt(self):
        runtime, run_id, target = self.approved("stale-approval")
        approval = runtime._approval_for_run(runtime.run_store.get(run_id))
        approval_path = (
            runtime.paths.approvals / run_id / f"{approval['action-id']}.json"
        )
        original_write = runtime.skill.write_package

        def substitute_approval(**kwargs):
            manifest = original_write(**kwargs)
            changed = json.loads(approval_path.read_text(encoding="utf-8"))
            changed["scope"]["normal-actions"].append("remote-push")
            changed["record-hash"] = hash_json(
                {key: value for key, value in changed.items() if key != "record-hash"}
            )
            approval_path.write_text(
                json.dumps(changed, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return manifest

        runtime.skill.write_package = substitute_approval
        with self.assertRaises(InvalidTransitionError):
            runtime.execute_confirmed(run_id)
        run = runtime.run_store.get(run_id)
        self.assertEqual("BLOCKED", run["current-state"])
        self.assertEqual([], runtime.receipt_store.list(run_id))
        self.assertTrue(target.exists())

    def test_envelope_tamper_after_verification_is_blocked_before_receipt(self):
        runtime, run_id, _ = self.approved("post-verification-envelope-tamper")
        run = runtime.run_store.get(run_id)
        envelope_path = (
            runtime.paths.run(run_id)
            / "execution-envelopes"
            / f"{run['execution-envelope-id']}.json"
        )
        original_verify = runtime.verifier.verify

        def tamper_after_verification(**kwargs):
            result = original_verify(**kwargs)
            changed = json.loads(envelope_path.read_text(encoding="utf-8"))
            changed["allowed-action-classes"].append("remote-push")
            changed["record-hash"] = hash_json(
                {key: value for key, value in changed.items() if key != "record-hash"}
            )
            envelope_path.write_text(
                json.dumps(changed, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return result

        runtime.verifier.verify = tamper_after_verification
        with self.assertRaises(InvalidTransitionError):
            runtime.execute_confirmed(run_id)
        blocked = runtime.run_store.get(run_id)
        self.assertEqual("BLOCKED", blocked["current-state"])
        self.assertEqual(
            "PREAUTHORIZED_EXECUTION_ENVELOPE_INTEGRITY",
            blocked["blocker"]["missing-or-failed-guard"],
        )
        self.assertEqual([], runtime.receipt_store.list(run_id))

    def _mutate_envelope_after_write(self, case: str):
        runtime, run_id, target = self.approved(f"envelope-{case}")
        run = runtime.run_store.get(run_id)
        envelope_id = run["execution-envelope-id"]
        envelope_path = (
            runtime.paths.run(run_id)
            / "execution-envelopes"
            / f"{envelope_id}.json"
        )
        original_write = runtime.skill.write_package

        def tampered_write(**kwargs):
            manifest = original_write(**kwargs)
            envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
            if case == "allowed-actions":
                envelope["allowed-action-classes"].append("remote-push")
            elif case == "remote-push":
                envelope["allowed-action-classes"].append("remote-push")
                envelope["forbidden-action-classes"].remove("remote-push")
            elif case == "workspace":
                envelope["approved-workspace-root"] = str(self.base / "other-root")
            elif case == "contract-hash":
                envelope["contract-hash"] = "f" * 64
            elif case == "lifetime":
                envelope["execution-lifetime"]["ends-at"] = "NEVER"
            elif case == "stale":
                envelope["status"] = "REVOKED"
            envelope["record-hash"] = hash_json(
                {key: value for key, value in envelope.items() if key != "record-hash"}
            )
            envelope_path.write_text(
                json.dumps(envelope, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return manifest

        runtime.skill.write_package = tampered_write
        return runtime, run_id, target

    def test_envelope_tamper_never_issues_pass_receipt(self):
        for case in (
            "allowed-actions",
            "remote-push",
            "workspace",
            "contract-hash",
            "lifetime",
            "stale",
        ):
            with self.subTest(case=case):
                runtime, run_id, target = self._mutate_envelope_after_write(case)
                with self.assertRaises((InvalidTransitionError, RecordIntegrityError)):
                    runtime.execute_confirmed(run_id)
                run = runtime.run_store.get(run_id)
                self.assertEqual("BLOCKED", run["current-state"])
                self.assertEqual([], runtime.receipt_store.list(run_id))
                self.assertTrue(runtime.ledger.verify(run_id).valid)
                self.assertTrue(target.exists())

    def test_valid_receipt_binds_and_later_revalidates_exact_envelope(self):
        runtime, run_id, _ = self.approved("valid-envelope")
        result = runtime.execute_confirmed(run_id)
        receipt = result["receipt"]
        envelope_id = receipt["execution-envelope-id"]
        envelope = runtime.run_store.get_execution_envelope(run_id, envelope_id)
        approval = runtime.approval_store.list_actions(run_id)[0]
        self.assertEqual(envelope["record-hash"], receipt["execution-envelope-record-hash"])
        self.assertEqual(approval["action-id"], receipt["experimental-approval-action-id"])
        self.assertEqual(approval["record-hash"], receipt["experimental-approval-record-hash"])
        self.assertEqual("ACTIVE", receipt["execution-envelope-status-at-verification"])
        self.assertEqual("PASS", runtime.validate_receipt(receipt)["status"])

        envelope_path = (
            runtime.paths.run(run_id)
            / "execution-envelopes"
            / f"{envelope_id}.json"
        )
        changed = json.loads(envelope_path.read_text(encoding="utf-8"))
        changed["allowed-action-classes"].append("remote-push")
        changed["record-hash"] = hash_json(
            {key: value for key, value in changed.items() if key != "record-hash"}
        )
        envelope_path.write_text(
            json.dumps(changed, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with self.assertRaises((InvalidTransitionError, RecordIntegrityError)):
            runtime.validate_receipt(receipt)

    def test_foreign_envelope_and_adapter_broadening_are_denied(self):
        first, first_id, _ = self.approved("foreign-first")
        second, second_id, _ = self.approved("foreign-second")
        second_run = second.run_store.get(second_id)
        foreign_id = second_run["execution-envelope-id"]
        foreign = second.run_store.get_execution_envelope(second_id, foreign_id)
        destination = (
            first.paths.run(first_id) / "execution-envelopes" / f"{foreign_id}.json"
        )
        destination.write_text(
            json.dumps(foreign, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        run_path = first.paths.run(first_id) / "run.json"
        run = json.loads(run_path.read_text(encoding="utf-8"))
        run["execution-envelope-id"] = foreign_id
        run_path.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
        with self.assertRaises(InvalidTransitionError):
            first.execute_confirmed(first_id)

        runtime, run_id, _ = self.approved("adapter-broaden")
        original_write = runtime.skill.write_package

        def broaden_profile(**kwargs):
            manifest = original_write(**kwargs)
            runtime.adapter._execution_profile["allowed-action-classes"].append("remote-push")
            return manifest

        runtime.skill.write_package = broaden_profile
        with self.assertRaises(InvalidTransitionError):
            runtime.execute_confirmed(run_id)
        self.assertEqual("BLOCKED", runtime.run_store.get(run_id)["current-state"])
        self.assertEqual([], runtime.receipt_store.list(run_id))

    def test_terminal_envelope_is_effectively_inactive_and_cannot_reactivate(self):
        runtime, run_id, _ = self.approved("terminal-complete")
        receipt = runtime.execute_confirmed(run_id)["receipt"]
        run = runtime.run_store.get(run_id)
        self.assertEqual("COMPLETE", run["current-state"])
        self.assertIsNone(run["execution-envelope-id"])
        self.assertEqual("TERMINATED", run["execution-envelope-effective-status"])
        effective = runtime.effective_execution_envelope(
            run_id, receipt["execution-envelope-id"]
        )
        self.assertEqual("TERMINATED", effective["effective-status"])
        with self.assertRaises(InvalidTransitionError):
            runtime.authorize_execution_action(run_id, "git-read")
        with self.assertRaises(InvalidTransitionError):
            runtime.resume_run(run_id)

        cancelled, cancelled_id, _ = self.approved("terminal-cancelled")
        envelope_id = cancelled.run_store.get(cancelled_id)["execution-envelope-id"]
        cancelled.cancel_run(cancelled_id, self.actor)
        cancelled_run = cancelled.run_store.get(cancelled_id)
        self.assertEqual("REVOKED", cancelled_run["execution-envelope-effective-status"])
        self.assertEqual(
            "REVOKED",
            cancelled.effective_execution_envelope(cancelled_id, envelope_id)[
                "effective-status"
            ],
        )
        with self.assertRaises(InvalidTransitionError):
            cancelled.authorize_execution_action(cancelled_id, "git-read")

    def test_ui_preserves_raw_multiline_constraints_and_derived_items(self):
        runtime = self.runtime("raw-constraints", CodexIdentitySlowMock())
        target = self.base / "workspaces" / "raw-constraints"
        target.parent.mkdir(parents=True, exist_ok=True)
        raw_lines = [
            'Första begränsningen med åäö och "citat"; semikolon.',
            "",
            "- offline",
            "- ordet klar mitt i vanlig mening",
            "",
            "Sista stycket.",
        ]
        answers = iter(
            [
                "Beskrivning",
                "KLAR",
                str(target),
                *raw_lines,
                "KLAR",
                "0",
            ]
        )
        ConsoleUI(
            runtime,
            input_fn=lambda _: next(answers),
            output_fn=lambda _: None,
            progress_interval_seconds=0.05,
        ).start_project()
        run = runtime.run_store.list()[0]
        content = runtime.run_store.get_intent(run["run-id"])["content"]
        self.assertEqual("\n".join(raw_lines), content["constraints-raw"])
        self.assertEqual(
            [
                'Första begränsningen med åäö och "citat"',
                "semikolon.",
                "- offline",
                "- ordet klar mitt i vanlig mening",
                "Sista stycket.",
            ],
            content["constraints"],
        )
        self.assertEqual(content["constraints"], content["constraints-derived"]["items"])
        self.assertEqual("constraints-raw", content["constraints-derived"]["source-field"])

    def test_slow_ui_shows_bounded_progress_without_authority_events_or_stdin_use(self):
        adapter = CodexIdentitySlowMock(delay=0.16)
        runtime = self.runtime("slow-progress", adapter)
        target = self.base / "workspaces" / "slow-progress"
        target.parent.mkdir(parents=True, exist_ok=True)
        answers = iter(
            [
                "Beskrivning",
                "KLAR",
                str(target),
                "offline",
                "KLAR",
                "1",
            ]
        )
        prompts: list[str] = []
        outputs: list[str] = []

        def input_fn(prompt: str) -> str:
            prompts.append(prompt)
            return next(answers)

        ConsoleUI(
            runtime,
            input_fn=input_fn,
            output_fn=outputs.append,
            progress_interval_seconds=0.05,
        ).start_project()
        text = "\n".join(outputs)
        self.assertIn("Arbetar — UNDERSTANDING", text)
        self.assertIn("Verifierar — VERIFYING", text)
        self.assertIn("Elapsed:", text)
        self.assertLess(text.count("Elapsed:"), 12)
        self.assertEqual(6, len(prompts))
        run = runtime.run_store.list()[0]
        self.assertEqual("COMPLETE", run["current-state"])
        self.assertFalse(
            any(
                "PROGRESS" in event["event-type"]
                for event in runtime.ledger.read(run["run-id"])
            )
        )


if __name__ == "__main__":
    unittest.main()
