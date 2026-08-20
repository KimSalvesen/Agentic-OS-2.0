"""Tests for the detached execution runner: liveness, single-instance,

dispatch, and fail-closed behavior without engines."""

from __future__ import annotations

import io
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os import exec_runner  # noqa: E402
from kim_os.state import RuntimePaths  # noqa: E402
from kim_os.util import utc_now, write_json_projection  # noqa: E402

from .test_project_execute import ExecutionRuntimeTestBase, ScriptedEngine  # noqa: E402


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class LivenessTests(unittest.TestCase):
    def test_pid_alive_for_current_process(self):
        self.assertTrue(exec_runner.pid_alive(os.getpid()))

    def test_pid_alive_false_for_bogus_pid(self):
        self.assertFalse(exec_runner.pid_alive(0))
        self.assertFalse(exec_runner.pid_alive(-5))

    def test_is_runner_active_requires_fresh_heartbeat_and_live_pid(self):
        now = datetime.now(timezone.utc)
        fresh = {
            "phase": "EXECUTING",
            "pid": os.getpid(),
            "heartbeat-at": _iso(now),
        }
        self.assertTrue(exec_runner.is_runner_active(fresh))
        stale = dict(fresh, **{"heartbeat-at": _iso(now - timedelta(seconds=600))})
        self.assertFalse(exec_runner.is_runner_active(stale))
        ended = dict(fresh, phase="ENDED")
        self.assertFalse(exec_runner.is_runner_active(ended))
        dead = dict(fresh, pid=999999999)
        self.assertFalse(exec_runner.is_runner_active(dead))
        self.assertFalse(exec_runner.is_runner_active(None))
        self.assertFalse(exec_runner.is_runner_active({"phase": "EXECUTING"}))


class RunnerDispatchTests(ExecutionRuntimeTestBase):
    def _paths(self):
        return RuntimePaths.create(self.base / "state")

    def _approved_execution_run(self, name):
        runtime, bootstrap_id, target = self.bootstrap_complete(name)
        execution, adapters = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        return runtime, run["run-id"], target

    def test_runner_plans_and_executes_to_awaiting(self):
        runtime, run_id, target = self._approved_execution_run("runner-e2e")
        paths = self._paths()
        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(engine, holder)
            for engine in ("claude", "codex", "grok")
        }
        log = io.StringIO()
        with mock.patch.object(exec_runner, "build_adapters", return_value=adapters):
            exit_code = exec_runner.run_detached(run_id, paths, self.repo, log)
        self.assertEqual(exec_runner.EXIT_OK, exit_code)
        final = runtime.run_store.get(run_id)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", final["current-state"])
        status = exec_runner.read_runner_status(paths, run_id)
        self.assertEqual("ENDED", status["phase"])
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", status["final-state"])

    def test_runner_refuses_when_another_runner_is_active(self):
        import subprocess

        runtime, run_id, target = self._approved_execution_run("runner-guard")
        paths = self._paths()
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"]
        )
        try:
            write_json_projection(
                exec_runner.runner_status_path(paths, run_id),
                {
                    "run-id": run_id,
                    "pid": sleeper.pid,
                    "phase": "EXECUTING",
                    "heartbeat-at": utc_now(),
                },
            )
            log = io.StringIO()
            exit_code = exec_runner.run_detached(run_id, paths, self.repo, log)
        finally:
            sleeper.kill()
        self.assertEqual(exec_runner.EXIT_ALREADY_RUNNING, exit_code)
        run = runtime.run_store.get(run_id)
        self.assertEqual("APPROVED", run["current-state"])

    def test_runner_fails_closed_without_engines(self):
        runtime, run_id, target = self._approved_execution_run("runner-noengine")
        paths = self._paths()
        log = io.StringIO()
        with mock.patch.object(exec_runner, "build_adapters", return_value={}):
            exit_code = exec_runner.run_detached(run_id, paths, self.repo, log)
        self.assertEqual(exec_runner.EXIT_NO_ENGINE, exit_code)
        status = exec_runner.read_runner_status(paths, run_id)
        self.assertEqual("ERROR", status["phase"])
        self.assertEqual("NO_ENGINE_AVAILABLE", status["error"])
        run = runtime.run_store.get(run_id)
        self.assertEqual("APPROVED", run["current-state"])

    def test_runner_lock_blocks_second_acquirer_and_breaks_stale(self):
        runtime, run_id, target = self._approved_execution_run("runner-lock")
        paths = self._paths()
        self.assertTrue(exec_runner.acquire_runner_lock(paths, run_id))
        # Our own live pid holds the lock: a second acquire must fail.
        self.assertFalse(exec_runner.acquire_runner_lock(paths, run_id))
        exec_runner.release_runner_lock(paths, run_id)
        # A dead holder is stale and is broken.
        exec_runner.runner_lock_path(paths, run_id).write_text(
            "999999999", encoding="utf-8"
        )
        self.assertTrue(exec_runner.acquire_runner_lock(paths, run_id))
        exec_runner.release_runner_lock(paths, run_id)

    def test_cross_process_stop_survives_stale_in_memory_saves(self):
        """An owner STOP from another process must never be clobbered by the

        runner's older in-memory projection (Grok finding: sticky stop)."""

        from kim_os.execution import ExecutionRuntime

        runtime, run_id, target = self._approved_execution_run("sticky-stop")
        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(engine, holder)
            for engine in ("claude", "codex", "grok")
        }
        runner_side = ExecutionRuntime(paths=runtime.paths, adapters=adapters)
        runner_side.plan(run_id)
        stale_run = runner_side.run_store.get(run_id)  # in-memory copy: PLANNED

        owner_side = ExecutionRuntime(paths=runtime.paths, adapters={})
        owner_side.stop(run_id, self.actor)
        self.assertEqual(
            "CANCELLED", runner_side.run_store.get(run_id)["current-state"]
        )

        # The runner (unaware) saves its stale projection: the terminal state
        # on disk must survive and the stale copy must inherit the stop.
        runner_side.save_run_projection(stale_run)
        disk = runner_side.run_store.get(run_id)
        self.assertEqual("CANCELLED", disk["current-state"])
        self.assertTrue(stale_run.get("stop-requested"))

    def test_recovery_requeues_transient_engine_failures(self):
        from kim_os.execution import ExecutionRuntime
        from kim_os.supervisor import ExecutionSupervisor
        from kim_os.workpackages import WorkPackageStore

        runtime, run_id, target = self._approved_execution_run("retryable")
        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(engine, holder)
            for engine in ("claude", "codex", "grok")
        }
        execution = ExecutionRuntime(paths=runtime.paths, adapters=adapters)
        execution.plan(run_id)
        records = WorkPackageStore(runtime.paths).list(run_id)
        run = execution.run_store.get(run_id)
        states = run["work-packages"]
        wp_id = records[0]["wp-id"]
        states[wp_id]["state"] = "BLOCKED"
        states[wp_id]["blocker"] = {
            "blocker-reason": "REVIEW_INVOCATION_FAILED",
            "detail": {"failure": {"retryability": "RETRYABLE"}},
        }
        recovered, notes = ExecutionSupervisor.recover_states(records, states)
        self.assertEqual("TESTING", recovered[wp_id]["state"])
        self.assertIsNone(recovered[wp_id]["blocker"])
        self.assertTrue(any("transient" in note for note in notes))

    def test_runner_self_heals_transient_review_failure(self):
        """A run blocked solely on a RETRYABLE engine hiccup retries once

        automatically instead of demanding an owner decision."""

        from kim_os.engines.base import EngineResult
        from kim_os.util import new_id, utc_now

        runtime, run_id, target = self._approved_execution_run("self-heal")
        paths = self._paths()
        holder = {"path": str(target)}
        attempts = {"count": 0}

        def flaky_review(adapter, role, package):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return EngineResult(
                    False,
                    role,
                    new_id("inv"),
                    package["context-package-id"],
                    None,
                    "",
                    "Grok CLI returned a non-zero exit code",
                    1,
                    {
                        "failure-code": "ENGINE_NONZERO_EXIT",
                        "failure-class": "ENGINE",
                        "retryability": "RETRYABLE",
                    },
                    {
                        "adapter-id": adapter.adapter_id,
                        "engine-family": adapter.engine_id,
                        "started-at": utc_now(),
                    },
                )
            return adapter._result(role, package, {"result": "PASS", "findings": []})

        adapters = {
            engine: ScriptedEngine(
                engine,
                holder,
                behaviors=(
                    {"VERIFICATION": flaky_review, "REVIEW": flaky_review}
                    if engine == "grok"
                    else None
                ),
            )
            for engine in ("claude", "codex", "grok")
        }
        log = io.StringIO()
        with mock.patch.object(exec_runner, "build_adapters", return_value=adapters):
            exit_code = exec_runner.run_detached(run_id, paths, self.repo, log)
        self.assertEqual(exec_runner.EXIT_OK, exit_code)
        final = runtime.run_store.get(run_id)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", final["current-state"])
        self.assertGreaterEqual(attempts["count"], 2)
        self.assertIn("one automatic retry", log.getvalue())

    def test_blocked_only_on_transient_detection(self):
        run = {
            "work-packages": {
                "wp-1": {
                    "state": "BLOCKED",
                    "blocker": {
                        "blocker-reason": "REVIEW_INVOCATION_FAILED",
                        "detail": {"failure": {"retryability": "RETRYABLE"}},
                    },
                }
            }
        }
        self.assertTrue(exec_runner._blocked_only_on_transient_failures(run))
        run["work-packages"]["wp-2"] = {
            "state": "BLOCKED",
            "blocker": {"blocker-reason": "SCOPE_VIOLATION", "detail": {}},
        }
        self.assertFalse(exec_runner._blocked_only_on_transient_failures(run))
        self.assertFalse(exec_runner._blocked_only_on_transient_failures({"work-packages": {}}))

    def test_recovery_requeues_scope_violation_inside_run_surface(self):
        """Files inside another package's allowed paths are wrong-package

        attribution, not a workspace escape; forbidden paths never qualify."""

        from kim_os.execution import ExecutionRuntime
        from kim_os.supervisor import ExecutionSupervisor
        from kim_os.workpackages import WorkPackageStore

        runtime, run_id, target = self._approved_execution_run("surface")
        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(engine, holder)
            for engine in ("claude", "codex", "grok")
        }
        execution = ExecutionRuntime(paths=runtime.paths, adapters=adapters)
        execution.plan(run_id)
        records = WorkPackageStore(runtime.paths).list(run_id)
        run = execution.run_store.get(run_id)
        states = run["work-packages"]
        wp_id = records[0]["wp-id"]

        def block_with(paths):
            states[wp_id]["state"] = "BLOCKED"
            states[wp_id]["blocker"] = {
                "blocker-reason": "SCOPE_VIOLATION",
                "detail": {"paths": paths},
            }

        # Fallback plan allows '**': any workspace-relative path is inside
        # the run surface and requeues.
        block_with(["reports/performance.json"])
        recovered, notes = ExecutionSupervisor.recover_states(records, states)
        self.assertEqual("READY", recovered[wp_id]["state"])
        self.assertTrue(any("approved write surface" in note for note in notes))
        # Forbidden paths never qualify.
        block_with(["KIM-BOOTSTRAP/handoff.json"])
        recovered, _notes = ExecutionSupervisor.recover_states(records, states)
        self.assertEqual("BLOCKED", recovered[wp_id]["state"])

    def test_runner_no_op_when_run_awaits_owner(self):
        runtime, run_id, target = self._approved_execution_run("runner-idem")
        paths = self._paths()
        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(engine, holder)
            for engine in ("claude", "codex", "grok")
        }
        log = io.StringIO()
        with mock.patch.object(exec_runner, "build_adapters", return_value=adapters):
            self.assertEqual(
                exec_runner.EXIT_OK,
                exec_runner.run_detached(run_id, paths, self.repo, log),
            )
            events_before = len(runtime.ledger.read(run_id))
            self.assertEqual(
                exec_runner.EXIT_OK,
                exec_runner.run_detached(run_id, paths, self.repo, log),
            )
        # Observability polling must not generate authority events.
        self.assertEqual(events_before, len(runtime.ledger.read(run_id)))


if __name__ == "__main__":
    unittest.main()
