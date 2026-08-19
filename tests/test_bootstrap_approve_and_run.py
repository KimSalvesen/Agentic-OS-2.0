from __future__ import annotations

import sys
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import (  # noqa: E402
    CONTINUE_CURRENT_STATE,
    RESUME_NOT_RESUMABLE,
    KimRuntime,
)
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.errors import ExistingProjectError, InvalidTransitionError  # noqa: E402
from kim_os.ui import ConsoleUI  # noqa: E402


class LegacyUnderstandingAdapter(MockAdapter):
    """Models the persisted r1 shape that exposed technical/default and gate questions."""

    def __init__(self, *, real_blocking: bool = False) -> None:
        super().__init__()
        self.real_blocking = real_blocking

    def invoke(self, *, role, context_package, output_schema, instruction):
        result = super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )
        if role != "UNDERSTANDING":
            return result
        normalized = deepcopy(result.normalized)
        normalized["decisive_questions"] = [
            {
                "question_id": "DQ-001",
                "question": "Hur ska namnet anges till CLI:t?",
                "blocking": False,
                "affected_decisions": ["CLI syntax"],
            },
            {
                "question_id": "DQ-002",
                "question": "Hur ska tomt namn hanteras?",
                "blocking": False,
                "affected_decisions": ["CLI error behavior"],
            },
            {
                "question_id": "DQ-003",
                "question": "Vilken minimal filstruktur ska användas?",
                "blocking": False,
                "affected_decisions": ["internal layout"],
            },
        ]
        normalized["reversible_defaults"] = [
            {
                "default_id": "RD-001",
                "affected_question_id": "DQ-001",
                "value": "positionsargument",
                "rationale": "Enkelt CLI-standardval",
                "rollback": "Byt CLI-parser i en senare revision",
                "selection_status": "AVAILABLE",
            },
            {
                "default_id": "RD-002",
                "affected_question_id": "DQ-002",
                "value": "trimma input; saknat/tomt namn ger tydligt CLI-fel och exit code 2",
                "rationale": "Förutsägbart och säkert",
                "rollback": "Ändra felpolicy i en senare revision",
                "selection_status": "AVAILABLE",
            },
            {
                "default_id": "RD-003",
                "affected_question_id": "DQ-003",
                "value": "main.py + tests/ + README.md; endast Python-standardbibliotek",
                "rationale": "Minimal reversibel struktur",
                "rollback": "Flytta filer i en senare revision",
                "selection_status": "AVAILABLE",
            },
        ]
        if self.real_blocking:
            normalized["decisive_questions"].append(
                {
                    "question_id": "DQ-BUSINESS",
                    "question": "Ska produktbeteendet vara A eller B?",
                    "blocking": True,
                    "affected_decisions": ["important product behavior"],
                }
            )
        else:
            normalized["decisive_questions"].append(
                {
                    "question_id": "DQ-004",
                    "question": (
                        "Will a later context explicitly authorize workspace writes and local execution?"
                    ),
                    "blocking": True,
                    "affected_decisions": ["workspace write authority"],
                }
            )
            normalized["reversible_defaults"].append(
                {
                    "default_id": "RD-004",
                    "affected_question_id": "DQ-004",
                    "value": "No workspace write",
                    "rationale": "Default deny",
                    "rollback": "Use the later system gate",
                    "selection_status": "AVAILABLE",
                }
            )
        normalized["future_system_gates"] = []
        return replace(result, normalized=normalized)


class InterruptOnceUnderstandingAdapter(MockAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.interrupted = False

    def invoke(self, *, role, context_package, output_schema, instruction):
        if role == "UNDERSTANDING" and not self.interrupted:
            self.interrupted = True
            raise KeyboardInterrupt
        return super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )


class InterruptRevisedUnderstandingAdapter(MockAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.understanding_invocations = 0

    def invoke(self, *, role, context_package, output_schema, instruction):
        if role == "UNDERSTANDING":
            self.understanding_invocations += 1
            if self.understanding_invocations == 2:
                raise KeyboardInterrupt
        return super().invoke(
            role=role,
            context_package=context_package,
            output_schema=output_schema,
            instruction=instruction,
        )


class BootstrapApproveAndRunTests(unittest.TestCase):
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
            adapter=adapter or MockAdapter(),
        )

    def intent(self, project: str = "approve-and-run") -> dict:
        return {
            "project-purpose": "Skapa ett litet lokalt Python CLI som hälsar på ett namn",
            "requested-workspace": str(self.base / project),
            "constraints": ["ingen nätverksåtkomst", "endast Python-standardbibliotek"],
            "actor-label": "test-owner",
            "project-name": project,
        }

    def legacy_understanding(self, *, real_blocking: bool = False):
        runtime = self.runtime(LegacyUnderstandingAdapter(real_blocking=real_blocking))
        with patch(
            "kim_os.core.normalize_understanding_semantics",
            side_effect=lambda payload, **_: (payload, []),
        ):
            r1 = runtime.create_project_run(self.intent("legacy-understanding"))
        return runtime, r1["run-id"], r1

    def test_understanding_is_continuable_but_resume_stays_not_resumable(self):
        runtime, run_id, _ = self.legacy_understanding()
        self.assertEqual(
            CONTINUE_CURRENT_STATE, runtime.classify_dispatch(run_id)["dispatch-type"]
        )
        self.assertEqual(RESUME_NOT_RESUMABLE, runtime.classify_resume(run_id)["resume-type"])

    def test_continue_preserves_r1_and_creates_semantically_correct_r2(self):
        runtime, run_id, r1 = self.legacy_understanding()
        r1_path = runtime.paths.run(run_id) / "contracts" / "revision-0001.json"
        before_bytes = r1_path.read_bytes()
        before_events = runtime.ledger.read(run_id)

        outcome = runtime.continue_current_state(run_id)
        r2 = outcome["contract"]

        self.assertEqual(before_bytes, r1_path.read_bytes())
        self.assertEqual(r1["contract-hash"], runtime.run_store.get_contract(run_id, r1["contract-revision-id"])["contract-hash"])
        self.assertEqual(before_events, runtime.ledger.read(run_id)[: len(before_events)])
        self.assertEqual(2, r2["revision-number"])
        self.assertNotEqual(r1["contract-hash"], r2["contract-hash"])
        self.assertEqual([], r2["payload"]["decisive_questions"])
        self.assertNotIn("DQ-004", str(r2["payload"]["decisive_questions"]))
        self.assertIn("workspace", str(r2["payload"]["future_system_gates"]).casefold())
        selected = {
            item["default_id"]: item
            for item in r2["payload"]["reversible_defaults"]
            if item["selection_status"] == "AUTO_SELECTED"
        }
        self.assertTrue({"RD-001", "RD-002", "RD-003"} <= set(selected))
        self.assertEqual("AWAITING_OWNER_APPROVAL", outcome["run"]["current-state"])
        self.assertEqual([], runtime.approval_store.list_actions(run_id))
        self.assertFalse(Path(outcome["run"]["project-workspace"]).exists())
        event_types = [event["event-type"] for event in runtime.ledger.read(run_id)]
        self.assertIn("UNDERSTANDING_SEMANTIC_CORRECTION_RECORDED", event_types)

    def test_active_run_selection_opens_continue_and_renders_owner_view(self):
        runtime, run_id, _ = self.legacy_understanding()
        output: list[str] = []
        answers = iter(["1", "1", "b"])
        ConsoleUI(runtime, input_fn=lambda _: next(answers), output_fn=output.append).show_active_runs()
        rendered = "\n".join(output)
        self.assertIn(run_id, rendered)
        self.assertIn("[1] Fortsätt", rendered)
        self.assertIn("Continue type: CONTINUE_CURRENT_STATE", rendered)
        self.assertIn("FÖRSTÅELSE — legacy-understanding", rendered)
        self.assertIn("GODKÄNN OCH KÖR", rendered)
        self.assertIn("FRAMTIDA SYSTEMGATES", rendered)

    def test_real_blocking_question_is_not_skipped_or_approvable(self):
        runtime, run_id, r1 = self.legacy_understanding(real_blocking=True)
        outcome = runtime.continue_current_state(run_id)
        self.assertEqual(r1["contract-revision-id"], outcome["contract"]["parent-revision-id"])
        self.assertIn(
            "DQ-BUSINESS",
            {item["question_id"] for item in outcome["contract"]["payload"]["decisive_questions"]},
        )
        self.assertTrue(outcome["requires-human-input"])
        with self.assertRaises(InvalidTransitionError):
            runtime.approve_and_run(run_id, "test-owner")
        self.assertEqual([], runtime.approval_store.list_actions(run_id))

    def test_request_change_records_input_and_creates_immutable_revision(self):
        runtime = self.runtime()
        r1 = runtime.create_project_run(self.intent("change"))
        run_id = r1["run-id"]
        r1_path = runtime.paths.run(run_id) / "contracts" / "revision-0001.json"
        before = r1_path.read_bytes()
        r2 = runtime.request_change(run_id, "test-owner", "Ändra hälsningen till versaler")
        self.assertEqual(before, r1_path.read_bytes())
        self.assertEqual(2, r2["revision-number"])
        self.assertNotEqual(r1["contract-hash"], r2["contract-hash"])
        self.assertEqual("REQUEST_CHANGE", runtime.approval_store.list_actions(run_id)[-1]["action"])
        self.assertTrue(list((runtime.paths.run(run_id) / "inputs").glob("*.json")))
        self.assertIn("HUMAN_INPUT_RECORDED", [e["event-type"] for e in runtime.ledger.read(run_id)])

    def test_pending_change_revision_resumes_from_recorded_input_idempotently(self):
        adapter = InterruptRevisedUnderstandingAdapter()
        runtime = self.runtime(adapter)
        r1 = runtime.create_project_run(self.intent("resume-change"))
        run_id = r1["run-id"]
        r1_path = runtime.paths.run(run_id) / "contracts" / "revision-0001.json"
        r1_before = r1_path.read_bytes()
        change = "Behåll målet men skjut upp toleransbeslutet till den slutliga bedömningen."

        with self.assertRaises(KeyboardInterrupt):
            runtime.request_change(run_id, "test-owner", change)

        interrupted_events = runtime.ledger.read(run_id)
        interrupted_prefix = (runtime.paths.events / f"{run_id}.jsonl").read_bytes()
        interrupted_types = [event["event-type"] for event in interrupted_events]
        approvals_before = runtime.approval_store.list_actions(run_id)
        self.assertEqual("ADAPTER_SELECTED", interrupted_events[-1]["event-type"])
        self.assertEqual("GENERATE_REVISED_CONTRACT", runtime.run_store.get(run_id)["next-action"])
        self.assertEqual(
            CONTINUE_CURRENT_STATE,
            runtime.classify_dispatch(run_id)["dispatch-type"],
        )

        outcome = runtime.continue_current_state(run_id)
        r2 = outcome["contract"]
        events_after = runtime.ledger.read(run_id)
        self.assertEqual(interrupted_events, events_after[: len(interrupted_events)])
        self.assertTrue(
            (runtime.paths.events / f"{run_id}.jsonl").read_bytes().startswith(interrupted_prefix)
        )
        self.assertEqual(r1_before, r1_path.read_bytes())
        self.assertEqual(2, r2["revision-number"])
        self.assertEqual(r1["contract-revision-id"], r2["parent-revision-id"])
        self.assertEqual(change, r2["change-reason"])
        self.assertEqual(1, len(r2["human-input-refs"]))
        self.assertEqual(2, len(runtime.run_store.list_contracts(run_id)))
        self.assertEqual(
            interrupted_types.count("HUMAN_INPUT_RECORDED"),
            [event["event-type"] for event in events_after].count("HUMAN_INPUT_RECORDED"),
        )
        self.assertEqual(
            interrupted_types.count("CHANGE_REQUESTED"),
            [event["event-type"] for event in events_after].count("CHANGE_REQUESTED"),
        )
        self.assertEqual(approvals_before, runtime.approval_store.list_actions(run_id))
        self.assertEqual("AWAITING_OWNER_APPROVAL", outcome["run"]["current-state"])
        self.assertEqual("EXPERIMENTAL_CONTRACT_DECISION", outcome["run"]["next-action"])

        repeated = runtime.continue_current_state(run_id)
        self.assertEqual(r2["contract-revision-id"], repeated["contract"]["contract-revision-id"])
        self.assertEqual(2, len(runtime.run_store.list_contracts(run_id)))
        self.assertEqual(events_after, runtime.ledger.read(run_id))
        self.assertEqual(3, adapter.understanding_invocations)

    def test_changed_workspace_is_bound_only_through_a_new_revision(self):
        runtime = self.runtime()
        r1 = runtime.create_project_run(self.intent("old-root"))
        run_id = r1["run-id"]
        r1_path = runtime.paths.run(run_id) / "contracts" / "revision-0001.json"
        before = r1_path.read_bytes()
        new_root = self.base / "new-root"
        r2 = runtime.change_workspace_proposal(run_id, "test-owner", str(new_root))
        self.assertEqual(before, r1_path.read_bytes())
        self.assertEqual(str(new_root), r2["payload"]["workspace_root"])
        self.assertEqual(str(new_root), runtime.run_store.get(run_id)["project-workspace"])
        self.assertEqual(r1["contract-revision-id"], r2["parent-revision-id"])

    def test_non_empty_target_is_refused_before_approve_and_run_action(self):
        runtime = self.runtime()
        contract = runtime.create_project_run(self.intent("occupied-after-understanding"))
        target = self.base / "occupied-after-understanding"
        target.mkdir()
        (target / "existing.txt").write_text("preserve", encoding="utf-8")
        with self.assertRaises(ExistingProjectError) as raised:
            runtime.approve_and_run(contract["run-id"], "test-owner")
        self.assertIn("existerande projekt", str(raised.exception).casefold())
        self.assertEqual([], runtime.approval_store.list_actions(contract["run-id"]))

    def test_approve_and_run_is_one_bound_owner_gate_and_executes_without_more_input(self):
        runtime = self.runtime()
        contract = runtime.create_project_run(self.intent("single-gate"))
        run_id = contract["run-id"]
        output: list[str] = []
        calls: list[str] = []

        def only_approval(prompt: str) -> str:
            calls.append(prompt)
            if len(calls) > 1:
                raise AssertionError("unexpected owner interaction after GODKÄNN OCH KÖR")
            return "1"

        ConsoleUI(runtime, input_fn=only_approval, output_fn=output.append)._decision_loop(
            run_id, "test-owner", contract
        )
        actions = runtime.approval_store.list_actions(run_id)
        self.assertEqual(1, len(actions))
        action = actions[0]
        self.assertEqual("APPROVE_AND_RUN", action["action"])
        self.assertEqual(run_id, action["run-id"])
        self.assertEqual(contract["intent-id"], action["intent-id"])
        self.assertEqual(contract["contract-revision-id"], action["exact-revision"])
        self.assertEqual(contract["contract-hash"], action["exact-hash"])
        self.assertEqual(str(self.base / "single-gate"), action["scope"]["approved-workspace-root"])
        self.assertEqual("STANDARD", action["scope"]["risk-class"])
        self.assertEqual(
            "EXPERIMENTAL_SAFE_LOCAL_BOOTSTRAP",
            action["scope"]["runtime-safety-profile"],
        )
        self.assertIn("push", action["scope"]["denied-actions"])
        terminal_run = runtime.run_store.get(run_id)
        envelope_id = terminal_run["last-execution-envelope-id"]
        envelope = runtime.run_store.get_execution_envelope(run_id, envelope_id)
        self.assertEqual("PREAUTHORIZED_EXECUTION_ENVELOPE", envelope["envelope-type"])
        self.assertEqual(run_id, envelope["run-id"])
        self.assertEqual(contract["contract-revision-id"], envelope["contract-revision-id"])
        self.assertEqual(contract["contract-hash"], envelope["contract-hash"])
        self.assertEqual(str(self.base / "single-gate"), envelope["approved-workspace-root"])
        self.assertEqual(action["action-id"], envelope["owner-approval-action-id"])
        profile = runtime.adapter.execution_profile()
        self.assertFalse(profile["engine-may-broaden-authority"])
        self.assertEqual(envelope_id, profile["execution-envelope-id"])
        profile["allowed-action-classes"].append("remote-push")
        self.assertNotIn("remote-push", runtime.adapter.execution_profile()["allowed-action-classes"])
        self.assertEqual(1, len(calls))
        self.assertEqual("COMPLETE", terminal_run["current-state"])
        self.assertIsNone(terminal_run["execution-envelope-id"])
        self.assertEqual("TERMINATED", terminal_run["execution-envelope-effective-status"])
        self.assertTrue((self.base / "single-gate" / "KIM-BOOTSTRAP").is_dir())

    def test_execution_envelope_preauthorizes_normal_local_loops_without_new_owner_action(self):
        runtime = self.runtime()
        contract = runtime.create_project_run(self.intent("envelope-local"))
        run_id = contract["run-id"]
        runtime.approve_and_run(run_id, "test-owner")
        before = runtime.approval_store.list_actions(run_id)
        for action_class in (
            "workspace-write-approved-set",
            "approved-local-subprocess",
            "local-build-test-lint-format-static-analysis",
            "runtime-owned-artifact-repair",
            "test-fix-test-loop",
        ):
            self.assertEqual(
                "ALLOW",
                runtime.authorize_execution_action(run_id, action_class)["decision"],
            )
        self.assertEqual(before, runtime.approval_store.list_actions(run_id))

    def test_execution_envelope_denies_scope_expansion_and_is_revoked_on_change(self):
        runtime = self.runtime()
        contract = runtime.create_project_run(self.intent("envelope-deny"))
        run_id = contract["run-id"]
        runtime.approve_and_run(run_id, "test-owner")
        for action_class in (
            "remote-push",
            "fusion-write-or-apply",
            "machine-movement",
            "unknown-expanded-capability",
        ):
            self.assertEqual(
                "DENY",
                runtime.authorize_execution_action(run_id, action_class)["decision"],
            )

        runtime.request_change(run_id, "test-owner", "Flytta projektroten i nästa revision")
        changed = runtime.run_store.get(run_id)
        self.assertIsNone(changed["execution-envelope-id"])
        with self.assertRaises(InvalidTransitionError):
            runtime.authorize_execution_action(run_id, "workspace-read")
        self.assertIn(
            "PREAUTHORIZED_EXECUTION_ENVELOPE_REVOKED",
            [event["event-type"] for event in runtime.ledger.read(run_id)],
        )

    def test_cancelled_run_cannot_reuse_execution_envelope(self):
        runtime = self.runtime()
        contract = runtime.create_project_run(self.intent("envelope-cancel"))
        run_id = contract["run-id"]
        runtime.approve_and_run(run_id, "test-owner")
        runtime.cancel_run(run_id, "test-owner")
        with self.assertRaises(InvalidTransitionError):
            runtime.authorize_execution_action(run_id, "workspace-read")

    def test_pending_approvals_exclude_understanding_next_action(self):
        runtime, run_id, _ = self.legacy_understanding()
        self.assertIn(run_id, {run["run-id"] for run in runtime.active_runs()})
        self.assertNotIn(run_id, {item["run"]["run-id"] for item in runtime.pending_decisions()})

    def test_reject_and_cancel_are_safe_and_do_not_create_revisions(self):
        reject_runtime = self.runtime()
        reject_contract = reject_runtime.create_project_run(self.intent("reject"))
        reject_runtime.reject_contract(reject_contract["run-id"], "test-owner")
        self.assertEqual(1, len(reject_runtime.run_store.list_contracts(reject_contract["run-id"])))
        self.assertEqual("BLOCKED", reject_runtime.run_store.get(reject_contract["run-id"])["current-state"])

        cancel_runtime = KimRuntime.create(
            self.repo, state_root=self.base / "cancel-state", adapter=MockAdapter()
        )
        cancel_contract = cancel_runtime.create_project_run(self.intent("cancel"))
        cancel_runtime.cancel_run(cancel_contract["run-id"], "test-owner")
        self.assertEqual("CANCELLED", cancel_runtime.run_store.get(cancel_contract["run-id"])["current-state"])

    def test_multiline_paste_stays_in_one_field(self):
        runtime = self.runtime()
        answers = iter(["rad ett", "", "rad två", "KLAR", "nästa fält"])
        ui = ConsoleUI(runtime, input_fn=lambda _: next(answers), output_fn=lambda _: None)
        self.assertEqual("rad ett\n\nrad två", ui._ask_multiline("Text"))
        self.assertEqual("nästa fält", ui._ask_optional("Nästa"))

    def test_keyboard_interrupt_is_reported_without_traceback(self):
        runtime = self.runtime()
        output: list[str] = []

        def interrupted(_: str) -> str:
            raise KeyboardInterrupt

        ui = ConsoleUI(runtime, input_fn=interrupted, output_fn=output.append)
        self.assertEqual(130, ui.run())
        self.assertIn("Åtgärden avbröts. Ingen run skapades.", output)
        output.clear()
        ui.current_run_id = "run-safe-pause"
        self.assertEqual(130, ui.run())
        self.assertIn("Körningen pausades säkert. Run-id: run-safe-pause", output)

    def test_interrupted_initial_understanding_has_a_safe_continue_path(self):
        runtime = self.runtime(InterruptOnceUnderstandingAdapter())
        with self.assertRaises(KeyboardInterrupt):
            runtime.create_project_run(self.intent("interrupted-understanding"))
        run = runtime.run_store.list()[0]
        self.assertEqual("UNDERSTANDING", run["current-state"])
        self.assertEqual("START_UNDERSTANDING", run["next-action"])
        self.assertEqual(
            CONTINUE_CURRENT_STATE,
            runtime.classify_dispatch(run["run-id"])["dispatch-type"],
        )
        outcome = runtime.continue_current_state(run["run-id"])
        self.assertEqual("AWAITING_OWNER_APPROVAL", outcome["run"]["current-state"])
        self.assertEqual(1, outcome["contract"]["revision-number"])


if __name__ == "__main__":
    unittest.main()
