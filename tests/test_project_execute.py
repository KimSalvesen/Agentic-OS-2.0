from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import KimRuntime  # noqa: E402
from kim_os.engines.base import EngineAdapter, EngineCapability, EngineResult  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.errors import InvalidTransitionError  # noqa: E402
from kim_os.execution import ExecutionRuntime  # noqa: E402
from kim_os.util import new_id, utc_now  # noqa: E402

ALL_ROLES = ("PLANNING", "UNDERSTANDING", "EXECUTION", "TEST", "REVIEW", "FALSIFICATION", "VERIFICATION")
CHECK_OK = "import sys\nsys.exit(0)\n"


class ScriptedEngine(EngineAdapter):
    adapter_version = "0.0.1"

    def __init__(self, engine_id, workspace_holder, behaviors=None, roles=ALL_ROLES):
        self.adapter_id = f"adapter.{engine_id}.scripted"
        self.engine_id = engine_id
        self.workspace_holder = workspace_holder
        self.behaviors = behaviors or {}
        self.invocations = []
        self._capability = EngineCapability(
            engine_id, engine_id, "AVAILABLE", "TEST_ONLY", "1.0", None, tuple(roles)
        )

    @property
    def workspace(self) -> Path:
        return Path(self.workspace_holder["path"])

    def detect(self):
        return self._capability

    def _result(self, role, package, normalized):
        return EngineResult(
            True, role, new_id("inv"), package["context-package-id"], normalized,
            "", "", 0, None,
            {"adapter-id": self.adapter_id, "engine-family": self.engine_id, "started-at": utc_now()},
        )

    def invoke(self, *, role, context_package, output_schema, instruction):
        self.invocations.append((role, context_package))
        behavior = self.behaviors.get(role)
        if behavior is not None:
            return behavior(self, role, context_package)
        if role == "EXECUTION":
            (self.workspace / "check.py").write_text(CHECK_OK, encoding="utf-8")
            (self.workspace / "app.py").write_text("print('hello')\n", encoding="utf-8")
            return self._result(role, context_package, {
                "status": "COMPLETED",
                "files_changed": ["check.py", "app.py"],
                "commands_run": [],
                "evidence": ["app.py created"],
                "assumptions": [],
                "limitations": [],
            })
        if role == "PLANNING":
            return self._result(role, context_package, {"result": "not-a-plan", "findings": []})
        return self._result(role, context_package, {"result": "PASS", "findings": []})


class ExecutionRuntimeTestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = Path(__file__).resolve().parents[1]
        self.actor = "execution-test-owner"

    def tearDown(self):
        self.temp.cleanup()

    def bootstrap_complete(self, name):
        runtime = KimRuntime.create(
            self.repo, state_root=self.base / "state", adapter=MockAdapter()
        )
        target = self.base / "workspaces" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = runtime.create_project_run({
            "project-purpose": "Bygg en liten lokal CLI-demonstrator.",
            "requested-workspace": str(target),
            "constraints": ["offline"],
            "actor-label": self.actor,
            "project-name": name,
            "desired-engine": "mock",
            "risk-level": "STANDARD",
        })
        runtime.approve_and_run(contract["run-id"], self.actor)
        runtime.execute_confirmed(contract["run-id"])
        return runtime, contract["run-id"], target

    def execution_runtime(self, runtime, target, behaviors_by_engine=None):
        holder = {"path": str(target)}
        behaviors_by_engine = behaviors_by_engine or {}
        adapters = {
            engine: ScriptedEngine(engine, holder, behaviors=behaviors_by_engine.get(engine))
            for engine in ("claude", "codex", "grok")
        }
        return ExecutionRuntime(paths=runtime.paths, adapters=adapters), adapters


class CreateAndPlanTests(ExecutionRuntimeTestBase):
    def test_execution_run_binds_bootstrap_contract_and_envelope(self):
        runtime, bootstrap_id, target = self.bootstrap_complete("bind")
        execution, _ = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        self.assertEqual("APPROVED", run["current-state"])
        bootstrap_contract = runtime.run_store.get_contract(bootstrap_id)
        execution_contract = execution.run_store.get_contract(run["run-id"])
        self.assertEqual(bootstrap_contract["payload"], execution_contract["payload"])
        self.assertEqual(
            bootstrap_contract["contract-hash"],
            execution_contract["source-contract-hash"],
        )
        envelope = execution.run_store.get_execution_envelope(
            run["run-id"], run["execution-envelope-id"]
        )
        self.assertEqual(["**"], envelope["write-set"])
        self.assertIn("push", envelope["forbidden-action-classes"])
        self.assertIn("cad-cam-write", envelope["forbidden-action-classes"])

    def test_incomplete_bootstrap_is_refused(self):
        runtime = KimRuntime.create(
            self.repo, state_root=self.base / "state", adapter=MockAdapter()
        )
        target = self.base / "workspaces" / "incomplete"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = runtime.create_project_run({
            "project-purpose": "Aldrig godkänd.",
            "requested-workspace": str(target),
            "constraints": [],
            "actor-label": self.actor,
            "project-name": "incomplete",
            "desired-engine": "mock",
            "risk-level": "STANDARD",
        })
        execution, _ = self.execution_runtime(runtime, target)
        with self.assertRaises(InvalidTransitionError):
            execution.create_execution_run(
                bootstrap_runtime=runtime,
                bootstrap_run_id=contract["run-id"],
                actor_label=self.actor,
            )

    def test_invalid_engine_plan_falls_back_deterministically(self):
        runtime, bootstrap_id, target = self.bootstrap_complete("fallback")
        execution, _ = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        records = execution.plan(run["run-id"])
        self.assertEqual(1, len(records))
        self.assertIn("KIM-BOOTSTRAP/**", records[0]["forbidden-paths"])
        planned = execution.run_store.get(run["run-id"])
        self.assertEqual("PLANNED", planned["current-state"])
        self.assertEqual("FALLBACK_DETERMINISTIC", planned["planner"]["source"])

    def test_valid_engine_plan_is_used_and_wp_records_are_immutable(self):
        def planner(engine, role, package):
            return engine._result(role, package, {
                "work_packages": [
                    {
                        "goal": "Create app",
                        "inputs": [],
                        "allowed_paths": ["**"],
                        "forbidden_paths": [],
                        "acceptance_criteria": [{"criterion_id": "AC-01", "rule": "app runs"}],
                        "verification_commands": ["python check.py"],
                        "dependencies": [],
                        "risk": "STANDARD",
                        "engine_requirement": {"role": "EXECUTION", "write": True},
                    },
                    {
                        "goal": "Verify app",
                        "inputs": [],
                        "allowed_paths": ["**"],
                        "forbidden_paths": [],
                        "acceptance_criteria": [{"criterion_id": "AC-02", "rule": "checked"}],
                        "verification_commands": ["python check.py"],
                        "dependencies": [0],
                        "risk": "STANDARD",
                        "engine_requirement": {"role": "EXECUTION", "write": True},
                    },
                ]
            })

        runtime, bootstrap_id, target = self.bootstrap_complete("engineplan")
        execution, adapters = self.execution_runtime(
            runtime, target, behaviors_by_engine={"claude": {"PLANNING": planner}}
        )
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        records = execution.plan(run["run-id"])
        self.assertEqual(2, len(records))
        planned = execution.run_store.get(run["run-id"])
        self.assertEqual("ENGINE", planned["planner"]["source"])
        self.assertEqual("claude", planned["planner"]["engine-id"])
        self.assertIn("KIM-BOOTSTRAP/**", records[0]["forbidden-paths"])


class FromPackageTests(ExecutionRuntimeTestBase):
    def test_execution_run_from_on_disk_package(self):
        runtime, bootstrap_id, target = self.bootstrap_complete("frompkg")
        execution, _ = self.execution_runtime(runtime, target)
        run = execution.create_execution_run_from_package(
            workspace=target, actor_label=self.actor
        )
        self.assertEqual("APPROVED", run["current-state"])
        contract = execution.run_store.get_contract(run["run-id"])
        source = runtime.run_store.get_contract(bootstrap_id)
        self.assertEqual(source["payload"], contract["payload"])
        self.assertEqual(source["contract-hash"], contract["source-contract-hash"])

    def test_tampered_package_artifact_is_refused(self):
        runtime, _, target = self.bootstrap_complete("frompkg-tamper")
        scope_path = target / "KIM-BOOTSTRAP" / "scope.json"
        scope_path.write_text(
            scope_path.read_text(encoding="utf-8") + "\n", encoding="utf-8"
        )
        execution, _ = self.execution_runtime(runtime, target)
        with self.assertRaises(InvalidTransitionError):
            execution.create_execution_run_from_package(
                workspace=target, actor_label=self.actor
            )

    def test_workspace_without_package_is_refused(self):
        runtime, _, target = self.bootstrap_complete("frompkg-missing")
        execution, _ = self.execution_runtime(runtime, target)
        with self.assertRaises(InvalidTransitionError):
            execution.create_execution_run_from_package(
                workspace=target.parent, actor_label=self.actor
            )


class ExecuteToOwnerResultTestTests(ExecutionRuntimeTestBase):
    def run_to_await(self, name):
        runtime, bootstrap_id, target = self.bootstrap_complete(name)
        execution, adapters = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        outcome = execution.execute(run["run-id"])
        return execution, adapters, run["run-id"], outcome, target

    def test_full_flow_reaches_awaiting_owner_result_test(self):
        execution, adapters, run_id, outcome, target = self.run_to_await("full")
        run = outcome["run"]
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", run["current-state"])
        self.assertEqual("OWNER_RESULT_TEST", run["next-action"])
        self.assertEqual("PASS", outcome["verification"]["result"])
        self.assertEqual(
            "PENDING_OWNER_RESULT_TEST", outcome["receipt"]["owner-result-acceptance"]
        )
        report_path = Path(outcome["report"]["report-path"])
        self.assertTrue(report_path.is_file())
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual("PASS", report["verification-result"])
        self.assertTrue((target / "app.py").is_file())
        self.assertTrue(execution.ledger.verify(run_id).valid)

    def test_executor_and_reviewer_are_different_engines(self):
        execution, adapters, run_id, outcome, _ = self.run_to_await("independence")
        states = outcome["run"]["work-packages"]
        for state in states.values():
            self.assertEqual("VERIFIED", state["state"])
            self.assertNotEqual(
                state["assigned-engine"], state["last-review"]["engine-id"]
            )
            self.assertEqual(
                "INDEPENDENCE_LEVEL_2", state["last-review"]["independence-level"]
            )

    def test_owner_accept_completes_run(self):
        execution, _, run_id, outcome, _ = self.run_to_await("accept")
        run = execution.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        self.assertEqual("COMPLETE", run["current-state"])
        with self.assertRaises(InvalidTransitionError):
            execution.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")

    def test_owner_request_change_returns_to_planned(self):
        execution, _, run_id, outcome, _ = self.run_to_await("change")
        run = execution.owner_result_decision(run_id, self.actor, "REQUEST_CHANGE")
        self.assertEqual("PLANNED", run["current-state"])

    def test_owner_reject_cancels_run(self):
        execution, _, run_id, outcome, _ = self.run_to_await("reject")
        run = execution.owner_result_decision(run_id, self.actor, "REJECT")
        self.assertEqual("CANCELLED", run["current-state"])


class ParkedCriteriaTests(ExecutionRuntimeTestBase):
    def test_physical_criterion_is_parked_not_looped(self):
        def planner(engine, role, package):
            return engine._result(role, package, {
                "owner_parked_criteria": [
                    {
                        "criterion_id": "AC-02",
                        "reason": "Kräver verkligt kontrollfoto; ta en bild av referensobjektet",
                    }
                ],
                "work_packages": [{
                    "goal": "Build the technical part",
                    "inputs": [],
                    "allowed_paths": ["**"],
                    "forbidden_paths": [],
                    "acceptance_criteria": [
                        {"criterion_id": "AC-01", "rule": "artifacts exist"}
                    ],
                    "verification_commands": ["python check.py"],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {"role": "EXECUTION", "write": True},
                }],
            })

        runtime, bootstrap_id, target = self.bootstrap_complete("parked")
        execution, _ = self.execution_runtime(
            runtime, target, behaviors_by_engine={"claude": {"PLANNING": planner}}
        )
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        outcome = execution.execute(run["run-id"])
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", outcome["run"]["current-state"])
        self.assertEqual("PASS", outcome["verification"]["result"])
        statuses = {
            item["criterion_id"]: item["result"]
            for item in outcome["verification"]["criterion_results"]
        }
        self.assertEqual("OWNER_EVIDENCE_REQUIRED", statuses["AC-02"])
        self.assertEqual("PASS", statuses["AC-01"])
        report = json.loads(Path(outcome["report"]["report-path"]).read_text(encoding="utf-8"))
        self.assertIn("kontrollfoto", report["next-owner-action"])

    def test_plan_dropping_a_criterion_without_parking_is_rejected(self):
        def planner(engine, role, package):
            return engine._result(role, package, {
                "owner_parked_criteria": [],
                "work_packages": [{
                    "goal": "Covers only AC-01",
                    "inputs": [],
                    "allowed_paths": ["**"],
                    "forbidden_paths": [],
                    "acceptance_criteria": [
                        {"criterion_id": "AC-01", "rule": "artifacts exist"}
                    ],
                    "verification_commands": [],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {"role": "EXECUTION", "write": True},
                }],
            })

        runtime, bootstrap_id, target = self.bootstrap_complete("dropped")
        execution, _ = self.execution_runtime(
            runtime, target, behaviors_by_engine={"claude": {"PLANNING": planner}}
        )
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        planned = execution.run_store.get(run["run-id"])
        self.assertEqual("FALLBACK_DETERMINISTIC", planned["planner"]["source"])
        self.assertIn(
            "mandatory criterion AC-02 is neither covered nor parked",
            planned["planner"]["rejected-reason"],
        )


class BlockedStopAndResumeTests(ExecutionRuntimeTestBase):
    def test_unfixable_wp_blocks_run_with_owner_decision_required(self):
        def broken(engine, role, package):
            (engine.workspace / "check.py").write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
            return engine._result(role, package, {
                "status": "COMPLETED",
                "files_changed": ["check.py", utc_now()],
                "commands_run": [],
                "evidence": [],
                "assumptions": ["same idea"],
                "limitations": [],
            })

        def planner(engine, role, package):
            return engine._result(role, package, {
                "work_packages": [{
                    "goal": "Broken",
                    "inputs": [],
                    "allowed_paths": ["**"],
                    "forbidden_paths": [],
                    "acceptance_criteria": [
                        {"criterion_id": "AC-01", "rule": "never passes"},
                        {"criterion_id": "AC-02", "rule": "still never passes"},
                    ],
                    "verification_commands": ["python check.py"],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {"role": "EXECUTION", "write": True},
                }]
            })

        runtime, bootstrap_id, target = self.bootstrap_complete("blocked")
        execution, _ = self.execution_runtime(
            runtime,
            target,
            behaviors_by_engine={
                "claude": {"PLANNING": planner},
                "codex": {"EXECUTION": broken},
            },
        )
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        outcome = execution.execute(run["run-id"])
        self.assertEqual("BLOCKED", outcome["run"]["current-state"])
        self.assertEqual("OWNER_DECISION_REQUIRED", outcome["run"]["next-action"])
        report = json.loads(
            Path(outcome["run"]["report-path"]).read_text(encoding="utf-8")
        )
        self.assertEqual("NOT_REACHED", report["verification-result"])
        self.assertTrue(report["owner-decisions-parked"])

    def test_replan_blocked_cancels_unresolved_and_reaches_awaiting(self):
        def broken(engine, role, package):
            (engine.workspace / "check.py").write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
            return engine._result(role, package, {
                "status": "COMPLETED",
                "files_changed": ["check.py", utc_now()],
                "commands_run": [], "evidence": [], "assumptions": ["same"], "limitations": [],
            })

        def planner(engine, role, package):
            if package.get("replan-context"):
                return engine._result(role, package, {
                    "owner_parked_criteria": [],
                    "work_packages": [{
                        "goal": "Corrected package",
                        "inputs": [],
                        "allowed_paths": ["**"],
                        "forbidden_paths": [],
                        "acceptance_criteria": [
                            {"criterion_id": "AC-01", "rule": "fixed"},
                            {"criterion_id": "AC-02", "rule": "fixed too"},
                        ],
                        "verification_commands": ["python check2.py"],
                        "dependencies": [],
                        "risk": "STANDARD",
                        "engine_requirement": {"role": "EXECUTION", "write": True},
                    }],
                })
            return engine._result(role, package, {
                "owner_parked_criteria": [],
                "work_packages": [{
                    "goal": "Broken",
                    "inputs": [],
                    "allowed_paths": ["**"],
                    "forbidden_paths": [],
                    "acceptance_criteria": [
                        {"criterion_id": "AC-01", "rule": "never"},
                        {"criterion_id": "AC-02", "rule": "never"},
                    ],
                    "verification_commands": ["python check.py"],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {"role": "EXECUTION", "write": True},
                }],
            })

        runtime, bootstrap_id, target = self.bootstrap_complete("replan")
        execution, adapters = self.execution_runtime(
            runtime,
            target,
            behaviors_by_engine={
                "claude": {"PLANNING": planner},
                "codex": {"EXECUTION": broken},
            },
        )
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        outcome = execution.execute(run["run-id"])
        self.assertEqual("BLOCKED", outcome["run"]["current-state"])

        def fixed_execution(engine, role, package):
            (engine.workspace / "check2.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
            return engine._result(role, package, {
                "status": "COMPLETED",
                "files_changed": ["check2.py"],
                "commands_run": [], "evidence": [], "assumptions": [], "limitations": [],
            })

        adapters["codex"].behaviors["EXECUTION"] = fixed_execution
        new_records = execution.replan_blocked(run["run-id"])
        self.assertEqual(1, len(new_records))
        self.assertEqual(2, new_records[0]["wp-number"])
        outcome = execution.execute(run["run-id"])
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", outcome["run"]["current-state"])
        self.assertEqual("PASS", outcome["verification"]["result"])
        states = outcome["run"]["work-packages"]
        self.assertEqual("CANCELLED", states["wp-" + run["run-id"] + "-001"]["state"])
        self.assertEqual("VERIFIED", states[new_records[0]["wp-id"]]["state"])
        self.assertTrue(execution.ledger.verify(run["run-id"]).valid)

    def test_owner_blocked_replan_records_guidance_and_dispatches_replan(self):
        seen: dict = {}

        def broken(engine, role, package):
            (engine.workspace / "check.py").write_text(
                "import sys\nsys.exit(1)\n", encoding="utf-8"
            )
            return engine._result(role, package, {
                "status": "COMPLETED",
                "files_changed": ["check.py"],
                "commands_run": [], "evidence": [], "assumptions": ["same"], "limitations": [],
            })

        def planner(engine, role, package):
            if package.get("replan-context"):
                seen.update(package)
                return engine._result(role, package, {
                    "owner_parked_criteria": [],
                    "work_packages": [{
                        "goal": "Corrected package",
                        "inputs": [],
                        "allowed_paths": ["**"],
                        "forbidden_paths": [],
                        "acceptance_criteria": [
                            {"criterion_id": "AC-01", "rule": "fixed"},
                            {"criterion_id": "AC-02", "rule": "fixed too"},
                        ],
                        "verification_commands": ["python check2.py"],
                        "dependencies": [],
                        "risk": "STANDARD",
                        "engine_requirement": {"role": "EXECUTION", "write": True},
                    }],
                })
            return engine._result(role, package, {
                "owner_parked_criteria": [],
                "work_packages": [{
                    "goal": "Broken",
                    "inputs": [],
                    "allowed_paths": ["**"],
                    "forbidden_paths": [],
                    "acceptance_criteria": [
                        {"criterion_id": "AC-01", "rule": "never"},
                        {"criterion_id": "AC-02", "rule": "never"},
                    ],
                    "verification_commands": ["python check.py"],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {"role": "EXECUTION", "write": True},
                }],
            })

        runtime, bootstrap_id, target = self.bootstrap_complete("ownerreplan")
        execution, adapters = self.execution_runtime(
            runtime,
            target,
            behaviors_by_engine={
                "claude": {"PLANNING": planner},
                "codex": {"EXECUTION": broken},
            },
        )
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        outcome = execution.execute(run["run-id"])
        self.assertEqual("BLOCKED", outcome["run"]["current-state"])

        # Utan text: beslutet registreras utan human input.
        empty = execution.request_blocked_replan(run["run-id"], self.actor, "   ")
        self.assertIsNone(empty["input-id"])
        self.assertEqual("REPLAN_BLOCKED", empty["run"]["next-action"])

        guidance = "Kontrollkommandot var trasigt — skriv körbara kommandon utan citattecken."
        decided = execution.request_blocked_replan(run["run-id"], self.actor, guidance)
        self.assertIsNotNone(decided["input-id"])
        resumed = execution.resume(run["run-id"])
        self.assertEqual("REPLAN_BLOCKED", resumed["resume-type"])

        def fixed_execution(engine, role, package):
            (engine.workspace / "check2.py").write_text(
                "import sys\nsys.exit(0)\n", encoding="utf-8"
            )
            return engine._result(role, package, {
                "status": "COMPLETED",
                "files_changed": ["check2.py"],
                "commands_run": [], "evidence": [], "assumptions": [], "limitations": [],
            })

        adapters["codex"].behaviors["EXECUTION"] = fixed_execution
        new_records = execution.replan_blocked(run["run-id"])
        self.assertEqual(1, len(new_records))
        # Ägarens instruktion nådde planeringsmotorn ordagrant.
        self.assertEqual(guidance, seen.get("owner-guidance"))
        outcome = execution.execute(run["run-id"])
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", outcome["run"]["current-state"])
        self.assertTrue(execution.ledger.verify(run["run-id"]).valid)
        # En icke-blockerad körning kan inte begära omplanering.
        with self.assertRaises(InvalidTransitionError):
            execution.request_blocked_replan(run["run-id"], self.actor, "text")

    def test_stop_terminates_and_refuses_resume(self):
        runtime, bootstrap_id, target = self.bootstrap_complete("stopflow")
        execution, _ = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        stopped = execution.stop(run["run-id"], self.actor)
        self.assertEqual("CANCELLED", stopped["current-state"])
        with self.assertRaises(InvalidTransitionError):
            execution.execute(run["run-id"])
        with self.assertRaises(InvalidTransitionError):
            execution.resume(run["run-id"])

    def test_interrupted_running_run_recovers_through_resume(self):
        execution = None
        runtime, bootstrap_id, target = self.bootstrap_complete("recover")
        execution, adapters = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        # Simulate a crash mid-flight: projection says RUNNING with a WP mid-state.
        crashed = execution.run_store.get(run["run-id"])
        crashed["current-state"] = "RUNNING"
        for state in crashed["work-packages"].values():
            state["state"] = "RUNNING"
        execution.run_store.save_projection(crashed)

        fresh, _ = self.execution_runtime(runtime, target)
        resumed = fresh.resume(run["run-id"])
        self.assertEqual("EXECUTE", resumed["resume-type"])
        outcome = fresh.execute(run["run-id"], resumed=True)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", outcome["run"]["current-state"])
        self.assertTrue(fresh.ledger.verify(run["run-id"]).valid)

    def test_awaiting_state_survives_restart(self):
        execution, _, run_id, outcome, target = ExecuteToOwnerResultTestTests.run_to_await(
            self, "await-restart"
        )
        fresh, _ = self.execution_runtime(
            KimRuntime.create(self.repo, state_root=self.base / "state", adapter=MockAdapter()),
            target,
        )
        resumed = fresh.resume(run_id)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", resumed["resume-type"])


if __name__ == "__main__":
    unittest.main()
