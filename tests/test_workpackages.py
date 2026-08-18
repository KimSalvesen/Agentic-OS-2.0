from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.errors import InvalidTransitionError, RecordIntegrityError  # noqa: E402
from kim_os.state import RuntimePaths  # noqa: E402
from kim_os.workpackages import (  # noqa: E402
    ALLOWED_WP_TRANSITIONS,
    DEFAULT_WP_BUDGET,
    TERMINAL_WP_STATES,
    WP_STATES,
    WorkPackageStore,
    budget_exhaustion,
    build_work_package,
    failure_signature,
    identical_attempt_refused,
    initial_wp_state,
    validate_dependency_graph,
    validate_plan_paths,
    validate_wp_transition,
    verify_work_package,
)


RUN = {"run-id": "run-test", "intent-id": "intent-test"}
CONTRACT = {"contract-revision-id": "contract-run-test-r1", "contract-hash": "c" * 64}
ENVELOPE = {"envelope-id": "envelope-test", "record-hash": "e" * 64}


def plan_item(**overrides):
    base = {
        "goal": "Implement the widget module",
        "inputs": ["KIM-BOOTSTRAP/scope.json"],
        "allowed_paths": ["src/**", "tests/**"],
        "forbidden_paths": [".git/**"],
        "acceptance_criteria": [
            {"criterion_id": "AC-1", "rule": "pytest passes", "verification_command": "python -m pytest -q"}
        ],
        "verification_commands": ["python -m pytest -q"],
        "dependencies": [],
        "risk": "STANDARD",
        "engine_requirement": {"role": "EXECUTION", "write": True, "structured_output": True},
    }
    base.update(overrides)
    return base


class WorkPackageStateMachineTests(unittest.TestCase):
    def test_every_state_has_explicit_transition_set(self):
        self.assertEqual(set(WP_STATES), set(ALLOWED_WP_TRANSITIONS))

    def test_terminal_states_have_no_exits(self):
        for state in TERMINAL_WP_STATES:
            self.assertEqual(frozenset(), ALLOWED_WP_TRANSITIONS[state])

    def test_happy_path_transitions_are_legal(self):
        chain = ["QUEUED", "READY", "RUNNING", "TESTING", "REVIEWING", "VERIFIED"]
        for from_state, to_state in zip(chain, chain[1:]):
            validate_wp_transition(from_state, to_state)

    def test_repair_loop_transitions_are_legal(self):
        for from_state, to_state in (
            ("TESTING", "REPAIRING"),
            ("REPAIRING", "RUNNING"),
            ("REVIEWING", "REPAIRING"),
        ):
            validate_wp_transition(from_state, to_state)

    def test_forbidden_transitions_fail_closed(self):
        for from_state, to_state in (
            ("QUEUED", "RUNNING"),
            ("READY", "VERIFIED"),
            ("RUNNING", "VERIFIED"),
            ("BLOCKED", "RUNNING"),
            ("VERIFIED", "RUNNING"),
            ("FAILED", "READY"),
            ("CANCELLED", "READY"),
            ("RUNNING", "NOT_A_STATE"),
            ("NOT_A_STATE", "RUNNING"),
        ):
            with self.subTest(f"{from_state}->{to_state}"):
                with self.assertRaises(InvalidTransitionError):
                    validate_wp_transition(from_state, to_state)


class PlanValidationTests(unittest.TestCase):
    def test_safe_relative_globs_pass(self):
        self.assertEqual([], validate_plan_paths(plan_item()))

    def test_absolute_parent_and_drive_paths_are_rejected(self):
        for bad in ("C:/evil", "/etc/passwd", "../outside", "src/../../up", "\\\\server\\share", ""):
            with self.subTest(bad=bad):
                errors = validate_plan_paths(plan_item(allowed_paths=[bad]))
                self.assertTrue(errors)

    def test_forbidden_paths_are_validated_too(self):
        self.assertTrue(validate_plan_paths(plan_item(forbidden_paths=["../.ssh/**"])))

    def test_dependency_graph_rejects_unknown_self_and_cycles(self):
        items = [plan_item(), plan_item(dependencies=[0])]
        self.assertEqual([], validate_dependency_graph(items))
        self.assertTrue(validate_dependency_graph([plan_item(dependencies=[5])]))
        self.assertTrue(validate_dependency_graph([plan_item(dependencies=[0])]))
        cyc = [plan_item(dependencies=[1]), plan_item(dependencies=[0])]
        self.assertTrue(validate_dependency_graph(cyc))


class WorkPackageRecordTests(unittest.TestCase):
    def build(self, **overrides):
        return build_work_package(
            run=RUN,
            contract=CONTRACT,
            envelope=ENVELOPE,
            plan_item=plan_item(**overrides),
            wp_number=1,
        )

    def test_record_binds_governing_ids_and_hashes(self):
        record = self.build()
        self.assertEqual("wp-run-test-001", record["wp-id"])
        self.assertEqual(CONTRACT["contract-hash"], record["contract-hash"])
        self.assertEqual(ENVELOPE["record-hash"], record["execution-envelope-record-hash"])
        self.assertEqual(DEFAULT_WP_BUDGET, record["budget"])
        verify_work_package(record, run_id="run-test")

    def test_unsafe_paths_refuse_record_creation(self):
        with self.assertRaises(InvalidTransitionError):
            self.build(allowed_paths=["../.."])

    def test_invalid_budget_is_refused(self):
        with self.assertRaises(InvalidTransitionError):
            build_work_package(
                run=RUN,
                contract=CONTRACT,
                envelope=ENVELOPE,
                plan_item=plan_item(),
                wp_number=1,
                budget={"max-repair-loops": 0},
            )
        with self.assertRaises(InvalidTransitionError):
            build_work_package(
                run=RUN,
                contract=CONTRACT,
                envelope=ENVELOPE,
                plan_item=plan_item(),
                wp_number=1,
                budget={"unknown-budget": 3},
            )

    def test_tampered_record_is_detected(self):
        record = self.build()
        record["allowed-paths"].append("secrets/**")
        with self.assertRaises(RecordIntegrityError):
            verify_work_package(record)

    def test_run_binding_mismatch_is_detected(self):
        record = self.build()
        with self.assertRaises(RecordIntegrityError):
            verify_work_package(record, run_id="run-other")


class BudgetAndFailureMemoryTests(unittest.TestCase):
    def test_initial_state_shape(self):
        record = build_work_package(
            run=RUN, contract=CONTRACT, envelope=ENVELOPE, plan_item=plan_item(), wp_number=2
        )
        state = initial_wp_state(record)
        self.assertEqual("QUEUED", state["state"])
        self.assertEqual(record["record-hash"], state["record-hash"])
        self.assertEqual([], state["attempts"])

    def test_repair_loop_budget_exhaustion(self):
        state = {"repair-loops": 3, "attempts": []}
        self.assertEqual(
            "REPAIR_LOOP_BUDGET_EXHAUSTED",
            budget_exhaustion(state, DEFAULT_WP_BUDGET, elapsed_seconds=1),
        )

    def test_identical_failure_budget_exhaustion(self):
        sig = failure_signature(commands=["pytest"], exit_codes=[1], summary="2 failed")
        state = {
            "repair-loops": 1,
            "attempts": [{"failure-signature": sig}, {"failure-signature": sig}],
        }
        self.assertEqual(
            "IDENTICAL_FAILURE_BUDGET_EXHAUSTED",
            budget_exhaustion(state, DEFAULT_WP_BUDGET, elapsed_seconds=1),
        )

    def test_elapsed_budget_exhaustion_and_healthy_state(self):
        state = {"repair-loops": 0, "attempts": []}
        self.assertEqual(
            "ELAPSED_BUDGET_EXHAUSTED",
            budget_exhaustion(state, DEFAULT_WP_BUDGET, elapsed_seconds=999999),
        )
        self.assertIsNone(budget_exhaustion(state, DEFAULT_WP_BUDGET, elapsed_seconds=1))

    def test_failure_signature_is_stable_under_whitespace(self):
        first = failure_signature(commands=["pytest"], exit_codes=[1], summary="a  b\n c")
        second = failure_signature(commands=["pytest"], exit_codes=[1], summary="a b c")
        self.assertEqual(first, second)

    def test_identical_attempt_is_refused_only_on_same_change_and_failure(self):
        sig = failure_signature(commands=["pytest"], exit_codes=[1], summary="boom")
        state = {
            "attempts": [
                {"failure-signature": sig, "change-summary": "patch A applied"},
            ]
        }
        self.assertTrue(
            identical_attempt_refused(state, change_summary="patch  A applied", failure_sig=sig)
        )
        self.assertFalse(
            identical_attempt_refused(state, change_summary="patch B", failure_sig=sig)
        )
        other = failure_signature(commands=["pytest"], exit_codes=[2], summary="boom")
        self.assertFalse(
            identical_attempt_refused(state, change_summary="patch A applied", failure_sig=other)
        )


class WorkPackageStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.paths = RuntimePaths.create(Path(self.temp.name))
        self.store = WorkPackageStore(self.paths)

    def tearDown(self):
        self.temp.cleanup()

    def record(self, number):
        return build_work_package(
            run=RUN, contract=CONTRACT, envelope=ENVELOPE, plan_item=plan_item(), wp_number=number
        )

    def test_save_get_and_ordered_list(self):
        second = self.record(2)
        first = self.record(1)
        self.store.save(second)
        self.store.save(first)
        loaded = self.store.get("run-test", first["wp-id"])
        self.assertEqual(first, loaded)
        listed = self.store.list("run-test")
        self.assertEqual([1, 2], [item["wp-number"] for item in listed])

    def test_immutable_record_cannot_be_overwritten(self):
        record = self.record(1)
        self.store.save(record)
        with self.assertRaises(Exception):
            self.store.save(record)

    def test_tampered_stored_record_is_detected_on_read(self):
        record = self.record(1)
        self.store.save(record)
        path = self.paths.run("run-test") / "work-packages" / f"{record['wp-id']}.json"
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        data["goal"] = "Escalated goal"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(RecordIntegrityError):
            self.store.get("run-test", record["wp-id"])


if __name__ == "__main__":
    unittest.main()
