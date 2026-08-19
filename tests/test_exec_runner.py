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
