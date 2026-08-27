from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.engines.base import EngineAdapter, EngineCapability, EngineResult  # noqa: E402
from kim_os.engines.router import EngineRouter  # noqa: E402
from kim_os.errors import InvalidTransitionError  # noqa: E402
from kim_os.supervisor import (  # noqa: E402
    ExecutionSupervisor,
    changed_paths,
    workspace_snapshot,
)
from kim_os.util import new_id, utc_now  # noqa: E402
from kim_os.workpackages import build_work_package  # noqa: E402


RUN = {"run-id": "run-sup", "intent-id": "intent-sup"}
CONTRACT = {"contract-revision-id": "contract-run-sup-r1", "contract-hash": "c" * 64}
ENVELOPE = {"envelope-id": "envelope-sup", "record-hash": "e" * 64}

ALL_ROLES = ("PLANNING", "UNDERSTANDING", "EXECUTION", "TEST", "REVIEW", "FALSIFICATION", "VERIFICATION")

CHECK_OK = "import sys\nsys.exit(0)\n"
CHECK_FAIL = "import sys\nsys.exit(1)\n"


class RecordingJournal:
    def __init__(self):
        self.transitions: list[tuple[str, str, str]] = []
        self.saved: list[dict] = []
        self.observed: list[dict] = []

    def wp_transition(self, wp_id, from_state, to_state, payload):
        self.transitions.append((wp_id, from_state, to_state))

    def save_states(self, states):
        import copy

        self.saved.append(copy.deepcopy(states))

    def observe(self, update):
        self.observed.append(update)


class ScriptedEngine(EngineAdapter):
    """Executes a scripted behavior per invocation role."""

    adapter_version = "0.0.1"

    def __init__(self, engine_id, workspace: Path, behaviors=None, roles=ALL_ROLES):
        self.adapter_id = f"adapter.{engine_id}.scripted"
        self.engine_id = engine_id
        self.workspace = workspace
        self.behaviors = behaviors or {}
        self.invocations: list[tuple[str, dict]] = []
        self._capability = EngineCapability(
            engine_id, engine_id, "AVAILABLE", "TEST_ONLY", "1.0", None, tuple(roles)
        )

    def detect(self):
        return self._capability

    def _result(self, role, package, normalized):
        return EngineResult(
            True,
            role,
            new_id("inv"),
            package["context-package-id"],
            normalized,
            "",
            "",
            0,
            None,
            {"adapter-id": self.adapter_id, "engine-family": self.engine_id, "started-at": utc_now()},
        )

    def invoke(self, *, role, context_package, output_schema, instruction):
        self.invocations.append((role, context_package))
        behavior = self.behaviors.get(role)
        if behavior is not None:
            return behavior(self, role, context_package)
        if role == "EXECUTION":
            (self.workspace / "check.py").write_text(CHECK_OK, encoding="utf-8")
            (self.workspace / "out.txt").write_text("done", encoding="utf-8")
            return self._result(
                role,
                context_package,
                {
                    "status": "COMPLETED",
                    "files_changed": ["check.py", "out.txt"],
                    "commands_run": [],
                    "evidence": ["out.txt written"],
                    "assumptions": [],
                    "limitations": [],
                },
            )
        return self._result(role, context_package, {"result": "PASS", "findings": []})


def make_wp(number=1, dependencies=(), commands=("python check.py",), allowed=("**",)):
    return build_work_package(
        run=RUN,
        contract=CONTRACT,
        envelope=ENVELOPE,
        plan_item={
            "goal": f"Scripted goal {number}",
            "inputs": [],
            "allowed_paths": list(allowed),
            "forbidden_paths": ["secrets/**"],
            "acceptance_criteria": [{"criterion_id": f"AC-{number}", "rule": "check passes"}],
            "verification_commands": list(commands),
            "dependencies": list(dependencies),
            "risk": "STANDARD",
            "engine_requirement": {"role": "EXECUTION", "write": True},
        },
        wp_number=number,
    )


class SupervisorTestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name) / "ws"
        self.workspace.mkdir()
        self.journal = RecordingJournal()

    def tearDown(self):
        self.temp.cleanup()

    def supervisor(self, adapters, stop=lambda: False, timeout=120):
        return ExecutionSupervisor(
            router=EngineRouter(adapters),
            journal=self.journal,
            workspace_root=self.workspace,
            stop_requested=stop,
            command_timeout_seconds=timeout,
        )

    def run_wps(self, supervisor, wps):
        states = ExecutionSupervisor.bootstrap_states(wps)
        return supervisor.execute(
            run=RUN, contract=CONTRACT, envelope=ENVELOPE, work_packages=wps, states=states
        ), states


class HappyPathTests(SupervisorTestBase):
    def test_single_wp_reaches_verified_with_real_subprocess_tests(self):
        codex = ScriptedEngine("codex", self.workspace)
        grok = ScriptedEngine("grok", self.workspace)
        supervisor = self.supervisor({"codex": codex, "grok": grok})
        summary, states = self.run_wps(supervisor, [make_wp(1)])
        self.assertTrue(summary["complete"], summary)
        self.assertEqual(["wp-run-sup-001"], summary["verified"])
        chain = [item[2] for item in self.journal.transitions]
        self.assertEqual(["READY", "RUNNING", "TESTING", "REVIEWING", "VERIFIED"], chain)

    def test_review_uses_a_different_engine_for_level_2_independence(self):
        codex = ScriptedEngine("codex", self.workspace)
        grok = ScriptedEngine("grok", self.workspace)
        supervisor = self.supervisor({"codex": codex, "grok": grok})
        summary, states = self.run_wps(supervisor, [make_wp(1)])
        self.assertTrue(summary["complete"])
        review = states["wp-run-sup-001"]["last-review"]
        self.assertEqual("grok", review["engine-id"])
        self.assertEqual("INDEPENDENCE_LEVEL_2", review["independence-level"])
        executed_roles = [role for role, _ in codex.invocations]
        self.assertIn("EXECUTION", executed_roles)
        self.assertNotIn("VERIFICATION", executed_roles)

    def test_dependent_wp_waits_for_parent_verification(self):
        codex = ScriptedEngine("codex", self.workspace)
        supervisor = self.supervisor({"codex": codex})
        wps = [make_wp(1), make_wp(2, dependencies=[0])]
        summary, states = self.run_wps(supervisor, wps)
        self.assertTrue(summary["complete"], summary)
        order = [item[0] for item in self.journal.transitions if item[2] == "VERIFIED"]
        self.assertEqual(["wp-run-sup-001", "wp-run-sup-002"], order)


class RepairLoopTests(SupervisorTestBase):
    def test_failing_test_triggers_repair_then_verified(self):
        attempts = {"count": 0}

        def flaky_execution(engine, role, package):
            attempts["count"] += 1
            (engine.workspace / "check.py").write_text(
                CHECK_FAIL if attempts["count"] == 1 else CHECK_OK, encoding="utf-8"
            )
            return engine._result(
                role,
                package,
                {
                    "status": "COMPLETED",
                    "files_changed": [f"check.py attempt {attempts['count']}"],
                    "commands_run": [],
                    "evidence": [],
                    "assumptions": [f"hypothesis {attempts['count']}"],
                    "limitations": [],
                },
            )

        codex = ScriptedEngine("codex", self.workspace, behaviors={"EXECUTION": flaky_execution})
        grok = ScriptedEngine("grok", self.workspace)
        supervisor = self.supervisor({"codex": codex, "grok": grok})
        summary, states = self.run_wps(supervisor, [make_wp(1)])
        self.assertTrue(summary["complete"], summary)
        state = states["wp-run-sup-001"]
        self.assertEqual(1, state["repair-loops"])
        self.assertEqual(1, len([a for a in state["attempts"] if a["phase"] == "TEST"]))
        self.assertEqual("hypothesis 2", state["attempts"][0]["hypothesis"])
        chain = [item[2] for item in self.journal.transitions]
        self.assertIn("REPAIRING", chain)

    def test_never_fixed_wp_blocks_on_budget_and_sibling_still_completes(self):
        def broken_execution(engine, role, package):
            wp = package["work-package"]
            if wp["wp-number"] == 1:
                (engine.workspace / "check.py").write_text(CHECK_FAIL, encoding="utf-8")
                files = ["check.py broken"]
            else:
                (engine.workspace / "check2.py").write_text(CHECK_OK, encoding="utf-8")
                files = ["check2.py"]
            return engine._result(
                role,
                package,
                {
                    "status": "COMPLETED",
                    "files_changed": files + [utc_now()],
                    "commands_run": [],
                    "evidence": [],
                    "assumptions": ["same wrong idea"],
                    "limitations": [],
                },
            )

        codex = ScriptedEngine("codex", self.workspace, behaviors={"EXECUTION": broken_execution})
        grok = ScriptedEngine("grok", self.workspace)
        supervisor = self.supervisor({"codex": codex, "grok": grok})
        wps = [make_wp(1), make_wp(2, commands=("python check2.py",))]
        summary, states = self.run_wps(supervisor, wps)
        self.assertFalse(summary["complete"])
        self.assertEqual(1, len(summary["blocked"]))
        blocked = summary["blocked"][0]
        self.assertEqual("wp-run-sup-001", blocked["wp-id"])
        self.assertIn(
            blocked["blocker"]["blocker-reason"],
            {"IDENTICAL_FAILURE_BUDGET_EXHAUSTED", "REPAIR_LOOP_BUDGET_EXHAUSTED"},
        )
        self.assertEqual(
            "OWNER_DECISION_REQUIRED", blocked["blocker"]["resolution-condition"]
        )
        self.assertIn("wp-run-sup-002", summary["verified"])


class SafetyTests(SupervisorTestBase):
    def test_write_outside_allowed_paths_blocks_scope_violation(self):
        def escaping_execution(engine, role, package):
            (engine.workspace / "outside.txt").write_text("escape", encoding="utf-8")
            return engine._result(
                role,
                package,
                {
                    "status": "COMPLETED",
                    "files_changed": ["outside.txt"],
                    "commands_run": [],
                    "evidence": [],
                    "assumptions": [],
                    "limitations": [],
                },
            )

        codex = ScriptedEngine("codex", self.workspace, behaviors={"EXECUTION": escaping_execution})
        supervisor = self.supervisor({"codex": codex})
        summary, states = self.run_wps(
            supervisor, [make_wp(1, allowed=("src/**",), commands=("python -V",))]
        )
        self.assertEqual(1, len(summary["blocked"]))
        self.assertEqual(
            "SCOPE_VIOLATION", summary["blocked"][0]["blocker"]["blocker-reason"]
        )

    def test_forbidden_path_write_blocks_even_when_allowed_glob_matches(self):
        def secret_execution(engine, role, package):
            secrets = engine.workspace / "secrets"
            secrets.mkdir(exist_ok=True)
            (secrets / "token.txt").write_text("secret", encoding="utf-8")
            (engine.workspace / "check.py").write_text(CHECK_OK, encoding="utf-8")
            return engine._result(
                role,
                package,
                {
                    "status": "COMPLETED",
                    "files_changed": ["secrets/token.txt"],
                    "commands_run": [],
                    "evidence": [],
                    "assumptions": [],
                    "limitations": [],
                },
            )

        codex = ScriptedEngine("codex", self.workspace, behaviors={"EXECUTION": secret_execution})
        supervisor = self.supervisor({"codex": codex})
        summary, _ = self.run_wps(supervisor, [make_wp(1)])
        self.assertEqual(
            "SCOPE_VIOLATION", summary["blocked"][0]["blocker"]["blocker-reason"]
        )

    def test_stop_request_halts_before_new_work(self):
        codex = ScriptedEngine("codex", self.workspace)
        supervisor = self.supervisor({"codex": codex}, stop=lambda: True)
        summary, states = self.run_wps(supervisor, [make_wp(1)])
        self.assertTrue(summary["stopped"])
        self.assertEqual([], summary["verified"])
        self.assertEqual([], codex.invocations)

    def test_no_capable_engine_blocks_fail_closed(self):
        reader = ScriptedEngine("codex", self.workspace, roles=("UNDERSTANDING",))
        supervisor = self.supervisor({"codex": reader})
        summary, _ = self.run_wps(supervisor, [make_wp(1)])
        self.assertEqual(
            "NO_CAPABLE_ENGINE", summary["blocked"][0]["blocker"]["blocker-reason"]
        )

    def test_blocking_review_finding_triggers_repair(self):
        reviews = {"count": 0}

        def strict_review(engine, role, package):
            reviews["count"] += 1
            if reviews["count"] == 1:
                return engine._result(
                    role,
                    package,
                    {
                        "result": "FAIL",
                        "findings": [
                            {
                                "finding_id": "F-1",
                                "severity": "BLOCKING",
                                "description": "Acceptance criterion AC-1 not actually satisfied",
                            }
                        ],
                    },
                )
            return engine._result(role, package, {"result": "PASS", "findings": []})

        codex = ScriptedEngine("codex", self.workspace)
        grok = ScriptedEngine("grok", self.workspace, behaviors={"VERIFICATION": strict_review})
        supervisor = self.supervisor({"codex": codex, "grok": grok})
        summary, states = self.run_wps(supervisor, [make_wp(1)])
        self.assertTrue(summary["complete"], summary)
        state = states["wp-run-sup-001"]
        self.assertEqual(1, len([a for a in state["attempts"] if a["phase"] == "REVIEW"]))
        self.assertEqual(2, reviews["count"])


class RecoveryTests(unittest.TestCase):
    def test_recover_states_requeues_transient_states_fail_closed(self):
        wps = [make_wp(1), make_wp(2), make_wp(3), make_wp(4)]
        persisted = {
            wps[0]["wp-id"]: {**ExecutionSupervisor.bootstrap_states([wps[0]])[wps[0]["wp-id"]], "state": "RUNNING"},
            wps[1]["wp-id"]: {**ExecutionSupervisor.bootstrap_states([wps[1]])[wps[1]["wp-id"]], "state": "REVIEWING"},
            wps[2]["wp-id"]: {**ExecutionSupervisor.bootstrap_states([wps[2]])[wps[2]["wp-id"]], "state": "VERIFIED"},
        }
        states, notes = ExecutionSupervisor.recover_states(wps, persisted)
        self.assertEqual("READY", states[wps[0]["wp-id"]]["state"])
        self.assertEqual("TESTING", states[wps[1]["wp-id"]]["state"])
        self.assertEqual("VERIFIED", states[wps[2]["wp-id"]]["state"])
        self.assertEqual("QUEUED", states[wps[3]["wp-id"]]["state"])
        self.assertEqual(3, len(notes))

    def test_cache_artifacts_are_ignored_by_snapshot_and_unblock_scope_blockers(self):
        from kim_os.supervisor import is_ignorable_workspace_artifact

        self.assertTrue(is_ignorable_workspace_artifact("tests/unit/__pycache__/x.pyc"))
        self.assertTrue(is_ignorable_workspace_artifact(".pytest_cache/v/cache/lastfailed"))
        self.assertTrue(is_ignorable_workspace_artifact("pkg/mod.pyc"))
        self.assertFalse(is_ignorable_workspace_artifact("src/app.py"))
        # .NET build byproducts: regenerated by every dotnet build/test run.
        self.assertTrue(
            is_ignorable_workspace_artifact(
                "src/Prestanda.App/obj/Release/net8.0-windows/App.g.cs"
            )
        )
        self.assertTrue(
            is_ignorable_workspace_artifact(
                "src/Prestanda.App/bin/Release/net8.0-windows/Prestanda.App.dll"
            )
        )
        self.assertTrue(
            is_ignorable_workspace_artifact("tests/X.Tests/TestResults/report.trx")
        )
        # Hand-written source stays visible to the scope check, even .cs.
        self.assertFalse(is_ignorable_workspace_artifact("src/App/MainWindow.xaml.cs"))
        self.assertFalse(is_ignorable_workspace_artifact("benchmarks/SelfCost/Program.cs"))
        wp = make_wp(1)
        blocked = ExecutionSupervisor.bootstrap_states([wp])[wp["wp-id"]]
        blocked["state"] = "BLOCKED"
        blocked["blocker"] = {
            "blocker-reason": "SCOPE_VIOLATION",
            "detail": {"paths": ["tests/__pycache__/t.pyc", "a/b/__pycache__/c.pyc"]},
        }
        states, notes = ExecutionSupervisor.recover_states([wp], {wp["wp-id"]: blocked})
        self.assertEqual("READY", states[wp["wp-id"]]["state"])
        self.assertIsNone(states[wp["wp-id"]]["blocker"])

        real = dict(blocked)
        real["blocker"] = {
            "blocker-reason": "SCOPE_VIOLATION",
            "detail": {"paths": ["secrets/token.txt", "x/__pycache__/y.pyc"]},
        }
        states, _ = ExecutionSupervisor.recover_states([wp], {wp["wp-id"]: real})
        self.assertEqual("BLOCKED", states[wp["wp-id"]]["state"])

    def test_recover_states_rejects_state_not_bound_to_record(self):
        wp = make_wp(1)
        persisted = {wp["wp-id"]: {"state": "VERIFIED", "record-hash": "f" * 64}}
        with self.assertRaises(InvalidTransitionError):
            ExecutionSupervisor.recover_states([wp], persisted)


class SnapshotTests(unittest.TestCase):
    def test_changed_paths_detects_add_modify_delete(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "keep.txt").write_text("same", encoding="utf-8")
            (root / "mod.txt").write_text("v1", encoding="utf-8")
            (root / "gone.txt").write_text("bye", encoding="utf-8")
            before = workspace_snapshot(root)
            (root / "mod.txt").write_text("v2 longer", encoding="utf-8")
            (root / "gone.txt").unlink()
            (root / "new.txt").write_text("hello", encoding="utf-8")
            after = workspace_snapshot(root)
            self.assertEqual(["gone.txt", "mod.txt", "new.txt"], changed_paths(before, after))


if __name__ == "__main__":
    unittest.main()
