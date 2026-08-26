"""Unit tests for the pure Command Center view models (no Qt required)."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.gui import viewmodels as vm  # noqa: E402

NOW = datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc)


def bootstrap_run(**overrides):
    run = {
        "run-id": "run-boot-1",
        "skill-id": "project.bootstrap.v1",
        "project-name": "Demo",
        "project-workspace": r"C:\proj\Demo",
        "current-state": "AWAITING_OWNER_APPROVAL",
        "next-action": "AWAIT_OWNER_APPROVAL",
        "last-event": "UNDERSTANDING_READY",
        "started-at": "2026-08-19T10:00:00.000Z",
        "updated-at": "2026-08-19T11:00:00.000Z",
        "ended-at": None,
    }
    run.update(overrides)
    return run


def execution_run(**overrides):
    run = {
        "run-id": "run-exec-1",
        "skill-id": "project.execute.v1",
        "project-workspace": r"C:\proj\Demo",
        "current-state": "RUNNING",
        "next-action": "EXECUTE",
        "last-event": "EXECUTION_STARTED",
        "started-at": "2026-08-19T10:00:00.000Z",
        "updated-at": "2026-08-19T11:30:00.000Z",
        "ended-at": None,
        "work-packages": {},
        "parked-criteria": [],
        "blocker": None,
    }
    run.update(overrides)
    return run


def wp_state(wp_id, state, **overrides):
    entry = {
        "wp-id": wp_id,
        "state": state,
        "attempts": [],
        "repair-loops": 0,
        "blocker": None,
        "assigned-engine": None,
        "started-at": None,
        "ended-at": None,
    }
    entry.update(overrides)
    return entry


class FormattingTests(unittest.TestCase):
    def test_elapsed_between_timestamps(self):
        self.assertEqual(
            "02:30:00",
            vm.format_elapsed(
                "2026-08-19T08:00:00.000Z", "2026-08-19T10:30:00.000Z"
            ),
        )

    def test_elapsed_open_ended_uses_now(self):
        self.assertEqual(
            "01:00:00", vm.format_elapsed("2026-08-19T11:00:00.000Z", None, now=NOW)
        )

    def test_elapsed_handles_missing_start(self):
        self.assertEqual("—", vm.format_elapsed(None))

    def test_age_scales_units(self):
        self.assertEqual("30 s", vm.format_age("2026-08-19T11:59:30.000Z", now=NOW))
        self.assertEqual("30 min", vm.format_age("2026-08-19T11:30:00.000Z", now=NOW))
        self.assertEqual("2 h", vm.format_age("2026-08-19T10:00:00.000Z", now=NOW))

    def test_project_name_falls_back_to_workspace_basename(self):
        self.assertEqual(
            "MyProj",
            vm.project_name_of({"project-workspace": r"C:\somewhere\MyProj"}),
        )


class WorkPackageVMTests(unittest.TestCase):
    def test_symbols_and_tones(self):
        cases = {
            "VERIFIED": ("✓", vm.TONE_OK),
            "RUNNING": ("●", vm.TONE_WORKING),
            "QUEUED": ("○", vm.TONE_IDLE),
            "BLOCKED": ("⚠", vm.TONE_WAITING),
            "FAILED": ("✗", vm.TONE_ERROR),
            "CANCELLED": ("⊘", vm.TONE_IDLE),
        }
        for state, (symbol, tone) in cases.items():
            with self.subTest(state=state):
                wp = vm.wp_vm(wp_state("wp-run-x-001", state), None)
                self.assertEqual(symbol, wp.symbol)
                self.assertEqual(tone, wp.tone)

    def test_number_and_record_fields(self):
        record = {
            "goal": "Bygg modulen",
            "allowed-paths": ["src/**"],
            "verification-commands": ["python -m pytest"],
        }
        wp = vm.wp_vm(wp_state("wp-run-abc-013", "VERIFIED"), record)
        self.assertEqual("WP-013", wp.number)
        self.assertEqual("Bygg modulen", wp.goal)
        self.assertEqual(("src/**",), wp.allowed_paths)

    def test_blocker_reason_translated(self):
        wp = vm.wp_vm(
            wp_state(
                "wp-run-x-002",
                "BLOCKED",
                blocker={"blocker-reason": "REPAIR_LOOP_BUDGET_EXHAUSTED"},
            ),
            None,
        )
        self.assertIn("Reparationsbudgeten", wp.blocker_label)


class RunVMTests(unittest.TestCase):
    def test_bootstrap_states_map_to_swedish_and_tone(self):
        run = vm.run_vm(bootstrap_run())
        self.assertEqual("BOOTSTRAP", run.kind)
        self.assertEqual("Väntar på ditt godkännande", run.state_label)
        self.assertEqual(vm.TONE_WAITING, run.tone)
        self.assertTrue(run.is_active)

    def test_execution_awaiting_owner(self):
        run = vm.run_vm(
            execution_run(
                **{"current-state": "AWAITING_OWNER_RESULT_TEST", "next-action": "OWNER_RESULT_TEST"}
            )
        )
        self.assertEqual("Resultat väntar på ditt test", run.state_label)
        self.assertEqual(vm.TONE_WAITING, run.tone)

    def test_wp_progress_counts_exclude_cancelled(self):
        run = vm.run_vm(
            execution_run(
                **{
                    "work-packages": {
                        "wp-1": wp_state("wp-run-e-001", "VERIFIED"),
                        "wp-2": wp_state("wp-run-e-002", "CANCELLED"),
                        "wp-3": wp_state("wp-run-e-003", "RUNNING"),
                    }
                }
            )
        )
        self.assertEqual(1, run.wp_verified)
        self.assertEqual(2, run.wp_total_active)
        self.assertEqual("1 / 2 verifierade", run.progress_text)

    def test_blocker_vm_owner_decision(self):
        run = vm.run_vm(
            execution_run(
                **{
                    "current-state": "BLOCKED",
                    "blocker": {
                        "blocker-reason": "WORK_PACKAGES_BLOCKED_OR_FAILED",
                        "resolution-condition": "OWNER_DECISION_REQUIRED",
                    },
                    "work-packages": {
                        "wp-1": wp_state(
                            "wp-run-e-001",
                            "BLOCKED",
                            **{
                                "repair-loops": 3,
                                "blocker": {
                                    "blocker-reason": "REPAIR_LOOP_BUDGET_EXHAUSTED"
                                },
                            },
                        )
                    },
                }
            )
        )
        self.assertIsNotNone(run.blocker)
        self.assertTrue(run.blocker.needs_owner)
        self.assertIn("WP-001", run.blocker.what_happened)
        self.assertTrue(any("3 reparationsförsök" in item for item in run.blocker.already_tried))


class DecisionAndSnapshotTests(unittest.TestCase):
    def test_decisions_inbox_rules(self):
        runs = [
            vm.run_vm(bootstrap_run()),
            vm.run_vm(
                execution_run(
                    **{"run-id": "run-exec-await", "current-state": "AWAITING_OWNER_RESULT_TEST"}
                )
            ),
            vm.run_vm(
                execution_run(
                    **{
                        "run-id": "run-exec-blocked",
                        "current-state": "BLOCKED",
                        "blocker": {
                            "blocker-reason": "CHANGE_PLAN_REJECTED",
                            "resolution-condition": "OWNER_DECISION_REQUIRED",
                        },
                    }
                )
            ),
            vm.run_vm(execution_run(**{"run-id": "run-exec-done", "current-state": "COMPLETE"})),
        ]
        decisions = vm.decisions_from_runs(runs, now=NOW)
        kinds = {item.kind for item in decisions}
        self.assertEqual({"CONTRACT_APPROVAL", "RESULT_TEST", "BLOCKED_RUN"}, kinds)
        self.assertEqual(3, len(decisions))

    def test_blocked_run_with_active_runner_is_not_a_decision(self):
        """A blocked run whose runner is replanning is already being handled:
        showing the decision again invites double-acting (owner or autopilot)."""

        raw = execution_run(
            **{
                "run-id": "run-exec-replanning",
                "current-state": "BLOCKED",
                "next-action": "REPLAN_BLOCKED",
                "blocker": {
                    "blocker-reason": "WORK_PACKAGES_BLOCKED_OR_FAILED",
                    "resolution-condition": "OWNER_DECISION_REQUIRED",
                },
            }
        )
        active = vm.run_vm(raw, runner_active=True)
        self.assertEqual([], vm.decisions_from_runs([active], now=NOW))
        inactive = vm.run_vm(raw, runner_active=False)
        decisions = vm.decisions_from_runs([inactive], now=NOW)
        self.assertEqual(1, len(decisions))
        self.assertEqual("BLOCKED_RUN", decisions[0].kind)

    def test_decisive_questions_surface_as_owner_decision_not_work(self):
        """UNDERSTANDING that finished with open decisive questions waits on

        the owner: it must appear in the inbox and never show as ARBETAR."""

        run = vm.run_vm(
            bootstrap_run(
                **{
                    "current-state": "UNDERSTANDING",
                    "next-action": "ANSWER_DECISIVE_QUESTIONS",
                }
            )
        )
        decisions = vm.decisions_from_runs([run], now=NOW)
        self.assertEqual(1, len(decisions))
        self.assertEqual("CONTRACT_APPROVAL", decisions[0].kind)
        self.assertIn("frågor", decisions[0].title)
        snapshot = vm.snapshot_vm([run], now=NOW)
        self.assertEqual("WAITING_FOR_OWNER", snapshot.system_status)
        # The elapsed clock freezes while the owner is the blocker.
        self.assertEqual(
            "01:00:00",
            vm.run_vm(
                bootstrap_run(
                    **{
                        "current-state": "UNDERSTANDING",
                        "next-action": "ANSWER_DECISIVE_QUESTIONS",
                        "started-at": "2026-08-19T10:00:00.000Z",
                        "updated-at": "2026-08-19T11:00:00.000Z",
                    }
                ),
                now=NOW,
            ).elapsed,
        )

    def test_system_status_precedence_working_over_waiting(self):
        working = vm.snapshot_vm(
            [vm.run_vm(execution_run()), vm.run_vm(bootstrap_run())]
        )
        self.assertEqual("WORKING", working.system_status)
        waiting = vm.snapshot_vm([vm.run_vm(bootstrap_run())])
        self.assertEqual("WAITING_FOR_OWNER", waiting.system_status)
        ready = vm.snapshot_vm(
            [vm.run_vm(execution_run(**{"current-state": "COMPLETE"}))]
        )
        self.assertEqual("READY", ready.system_status)

    def test_projects_group_by_workspace(self):
        runs = [
            vm.run_vm(bootstrap_run()),
            vm.run_vm(execution_run()),
            vm.run_vm(
                bootstrap_run(
                    **{
                        "run-id": "run-boot-2",
                        "project-name": "Annan",
                        "project-workspace": r"C:\proj\Annan",
                        "current-state": "COMPLETE",
                    }
                )
            ),
        ]
        projects = vm.projects_from_runs(runs)
        self.assertEqual(2, len(projects))
        demo = next(p for p in projects if p.name == "Demo")
        self.assertEqual(2, len(demo.runs))

    def test_no_fake_progress_without_work_packages(self):
        run = vm.run_vm(execution_run())
        self.assertEqual("", run.progress_text)


class ContractClipboardTests(unittest.TestCase):
    def test_contract_vm_carries_current_run_state_for_action_gating(self):
        contract = vm.contract_vm(
            {
                "contract-revision-id": "contract-run-boot-1-r1",
                "revision-number": 1,
                "contract-hash": "abc123",
                "payload": {"goal": "Bygg", "workspace_root": r"C:\proj\Demo"},
            },
            bootstrap_run(
                **{"current-state": "COMPLETE", "next-action": "NONE"}
            ),
        )
        self.assertEqual("COMPLETE", contract.run_state)
        self.assertEqual("NONE", contract.next_action)

    def test_clipboard_text_contains_all_sections(self):
        contract = vm.ContractVM(
            run_id="run-x",
            project_name="Demo",
            revision="r2",
            revision_id="contract-run-x-r2",
            contract_hash="abc123",
            goal="Bygg en demonstrator.",
            scope=("Del A",),
            out_of_scope=("Ingen moln",),
            defaults=({"default_id": "d1", "value": "SQLite"},),
            acceptance_criteria=({"criterion_id": "AC-01", "rule": "Fungerar"},),
            risks=("Risk 1",),
            blocking_questions=({"question_id": "Q-01", "question": "Vilken tolerans?"},),
            future_gates=(),
            workspace_root=r"C:\proj\Demo",
        )
        text = vm.contract_clipboard_text(contract)
        for expected in (
            "FÖRSTÅELSEKONTRAKT — Demo",
            "Bygg en demonstrator.",
            "DETTA SKA BYGGAS",
            "AC-01",
            "Vilken tolerans?",
            "PROJEKTROT",
            r"C:\proj\Demo",
        ):
            self.assertIn(expected, text)


class EngineAndEventTests(unittest.TestCase):
    def test_engine_vm_states(self):
        available = vm.engine_vm("codex", {"status": "AVAILABLE", "client-version": "1.2", "supported-roles": ["EXECUTION"]})
        self.assertEqual("AVAILABLE", available.status)
        self.assertEqual(vm.TONE_OK, available.tone)
        working = vm.engine_vm(
            "codex",
            {"status": "AVAILABLE", "client-version": "1.2", "supported-roles": []},
            working_on="WP-004",
        )
        self.assertEqual("WORKING", working.status)
        missing = vm.engine_vm("grok", {"status": "UNAVAILABLE", "client-version": "", "supported-roles": []})
        self.assertEqual("UNAVAILABLE", missing.status)
        errored = vm.engine_vm("claude", None, error="boom")
        self.assertEqual("ERROR", errored.status)
        probing = vm.engine_vm("claude", None, probing=True)
        self.assertEqual("PROBING", probing.status)

    def test_event_humanization(self):
        event = vm.event_vm(
            {
                "sequence": 7,
                "timestamp": "2026-08-19T10:15:00.000Z",
                "event-type": "EXPERIMENTAL.WP_STATE_CHANGED",
                "payload": {"wp-id": "wp-run-x-004", "from": "TESTING", "to": "VERIFIED"},
            }
        )
        self.assertIn("WP-004", event.label)
        self.assertIn("Verifierat", event.label)

    def test_result_vm_counts_clean_pass_report(self):
        """A first-try PASS run must show its green outcomes, not 0/0.

        The report shape mirrors _write_report: passing outcomes come from the
        work packages' last-tests lists."""

        run = vm.run_vm(
            execution_run(
                **{
                    "current-state": "AWAITING_OWNER_RESULT_TEST",
                    "work-packages": {
                        "wp-1": wp_state(
                            "wp-run-e-001", "VERIFIED", **{"assigned-engine": "codex"}
                        )
                    },
                }
            )
        )
        report = {
            "tests": [
                [
                    {"command": "python -m unittest", "exit-code": 0},
                    {"command": "python check.py", "exit-code": 0},
                ]
            ],
            "reviews": [],
            "repair-loops": 0,
            "known-limitations": [],
            "verification-result": "PASS",
        }
        result = vm.result_vm(run, report, None, None)
        self.assertEqual(2, result.tests_passed)
        self.assertEqual(2, result.tests_total)

    def test_result_vm_counts_tests_and_engines(self):
        run = vm.run_vm(
            execution_run(
                **{
                    "current-state": "AWAITING_OWNER_RESULT_TEST",
                    "work-packages": {
                        "wp-1": wp_state(
                            "wp-run-e-001", "VERIFIED", **{"assigned-engine": "codex"}
                        ),
                        "wp-2": wp_state(
                            "wp-run-e-002", "CANCELLED", **{"assigned-engine": "claude"}
                        ),
                    },
                }
            )
        )
        report = {
            "tests": [[{"command": "a", "exit-code": 0}, {"command": "b", "exit-code": 1}]],
            "reviews": [{"engine": "grok", "result": "PASS"}],
            "repair-loops": 2,
            "known-limitations": ["X"],
            "verification-result": "PASS",
        }
        result = vm.result_vm(run, report, None, None)
        self.assertEqual(1, result.tests_passed)
        self.assertEqual(2, result.tests_total)
        self.assertEqual(("Codex",), result.engines_used)
        self.assertEqual(("Grok",), result.reviews_by)
        self.assertEqual("PASS", result.verification)


if __name__ == "__main__":
    unittest.main()
