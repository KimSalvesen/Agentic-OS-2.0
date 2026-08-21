"""Detached autonomous execution runner.

The Command Center (or CLI) spawns this module as its own process so that an
autonomous execution run survives the UI being closed. The runner owns no
authority: it reconstructs the ExecutionRuntime from canonical stores, resumes
the run from stored truth, and lets the existing state machine decide what may
happen. Its only extra file, runner-status.json in the run directory, is a
liveness projection (pid + heartbeat) for observability — never state of
record.

    python -m kim_os.exec_runner --run-id RUN_ID [--state-root PATH]
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from .engines.claude import ClaudeAdapter
from .engines.codex import CodexAdapter
from .engines.grok import GrokAdapter
from .execution import ExecutionRuntime
from .state import RuntimePaths
from .util import read_json, utc_now, write_json_projection

ENGINE_TIMEOUTS = {"claude": 900, "codex": 1800, "grok": 900}
COMMAND_TIMEOUT_SECONDS = 1200
HEARTBEAT_MIN_INTERVAL_SECONDS = 5.0
STALE_HEARTBEAT_SECONDS = 180.0

EXIT_OK = 0
EXIT_RUNTIME_ERROR = 1
EXIT_NO_ENGINE = 2
EXIT_ALREADY_RUNNING = 3
EXIT_NOT_EXECUTABLE = 4


def runner_status_path(paths: RuntimePaths, run_id: str) -> Path:
    return paths.run(run_id) / "runner-status.json"


def runner_lock_path(paths: RuntimePaths, run_id: str) -> Path:
    return paths.run(run_id) / "runner.lock"


def acquire_runner_lock(paths: RuntimePaths, run_id: str) -> bool:
    """Exclusive-create lock so two runners can never race one run.

    The heartbeat check alone is check-then-act; the lock file closes that
    window. A lock whose recorded pid is dead is stale and is broken once.
    """

    path = runner_lock_path(paths, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(descriptor, str(os.getpid()).encode("ascii"))
            finally:
                os.close(descriptor)
            return True
        except FileExistsError:
            try:
                holder = int(path.read_text(encoding="utf-8").strip() or "0")
            except (OSError, ValueError):
                holder = 0
            if holder and pid_alive(holder):
                return False
            try:
                path.unlink()
            except OSError:
                return False
    return False


def release_runner_lock(paths: RuntimePaths, run_id: str) -> None:
    path = runner_lock_path(paths, run_id)
    try:
        if int(path.read_text(encoding="utf-8").strip() or "0") == os.getpid():
            path.unlink()
    except (OSError, ValueError):
        pass


def read_runner_status(paths: RuntimePaths, run_id: str) -> dict[str, Any] | None:
    path = runner_status_path(paths, run_id)
    if not path.exists():
        return None
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            STILL_ACTIVE = 259
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _parse_utc(timestamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def is_runner_active(status: dict[str, Any] | None) -> bool:
    """A runner counts as active only with a live pid and a fresh heartbeat."""

    if not status or status.get("phase") in {"ENDED", "ERROR"}:
        return False
    pid = status.get("pid")
    if not isinstance(pid, int) or not pid_alive(pid):
        return False
    heartbeat = _parse_utc(str(status.get("heartbeat-at", "")))
    if heartbeat is None:
        return False
    age = (datetime.now(timezone.utc) - heartbeat).total_seconds()
    return age < STALE_HEARTBEAT_SECONDS


class _StatusWriter:
    """Rate-limited liveness projection; observability only, never authority."""

    def __init__(self, paths: RuntimePaths, run_id: str) -> None:
        self.path = runner_status_path(paths, run_id)
        self.run_id = run_id
        self.started_at = utc_now()
        self._last_write = 0.0
        self._last: dict[str, Any] = {}

    def write(self, phase: str, *, force: bool = True, **extra: Any) -> None:
        now = time.monotonic()
        if not force and now - self._last_write < HEARTBEAT_MIN_INTERVAL_SECONDS:
            return
        self._last_write = now
        self._last = {
            "run-id": self.run_id,
            "pid": os.getpid(),
            "phase": phase,
            "started-at": self.started_at,
            "heartbeat-at": utc_now(),
            **extra,
        }
        try:
            write_json_projection(self.path, self._last)
        except OSError:
            # Liveness reporting must never take the runner down.
            pass

    def heartbeat(self, update: dict[str, Any]) -> None:
        # The coarse runner phase (PLANNING/EXECUTING/…) stays; per-work-package
        # progress goes into detail so observers never mistake a WP state for
        # the runner's own phase.
        phase = str(self._last.get("phase") or "EXECUTING")
        detail = {
            key: update.get(key)
            for key in ("wp-id", "engine-id", "attempt", "phase")
            if update.get(key) is not None
        }
        self.write(phase, force=False, **({"detail": detail} if detail else {}))

    def start_pulse(self, interval_seconds: float = 60.0) -> None:
        """Keep the heartbeat fresh during long engine invocations.

        Progress updates only fire on phase transitions; a 30-minute engine
        call must not make a healthy runner look dead to observers."""

        self._pulse_stop = threading.Event()

        def pulse() -> None:
            while not self._pulse_stop.wait(interval_seconds):
                last = dict(self._last)
                phase = str(last.get("phase") or "EXECUTING")
                if phase in {"ENDED", "ERROR"}:
                    return
                extra = {
                    key: value
                    for key, value in last.items()
                    if key
                    not in {"run-id", "pid", "phase", "started-at", "heartbeat-at"}
                }
                self.write(phase, **extra)

        thread = threading.Thread(target=pulse, name="kim-runner-pulse", daemon=True)
        thread.start()

    def stop_pulse(self) -> None:
        stop = getattr(self, "_pulse_stop", None)
        if stop is not None:
            stop.set()


TRANSIENT_BLOCKER_REASONS = {"REVIEW_INVOCATION_FAILED", "ENGINE_INVOCATION_FAILED"}


def _blocked_only_on_transient_failures(run: dict[str, Any]) -> bool:
    """True when every blocked work package carries a RETRYABLE engine failure."""

    blocked = [
        state
        for state in run.get("work-packages", {}).values()
        if state.get("state") == "BLOCKED"
    ]
    if not blocked:
        return False
    for state in blocked:
        blocker = state.get("blocker") or {}
        failure = (blocker.get("detail") or {}).get("failure") or {}
        if (
            blocker.get("blocker-reason") not in TRANSIENT_BLOCKER_REASONS
            or failure.get("retryability") != "RETRYABLE"
        ):
            return False
    return True


def build_adapters(paths: RuntimePaths, repo_root: Path, log: TextIO) -> dict[str, Any]:
    adapters: dict[str, Any] = {}
    for engine_id, factory in (
        ("claude", ClaudeAdapter),
        ("codex", CodexAdapter),
        ("grok", GrokAdapter),
    ):
        try:
            adapter = factory(
                paths, repo_root, timeout_seconds=ENGINE_TIMEOUTS[engine_id]
            )
            capability = adapter.detect()
            print(
                f"{utc_now()} engine {engine_id}: {capability.status} "
                f"{capability.client_version}",
                file=log,
                flush=True,
            )
            if capability.status == "AVAILABLE":
                adapters[engine_id] = adapter
        except Exception as exc:
            print(f"{utc_now()} engine {engine_id}: probe failed: {exc}", file=log, flush=True)
    return adapters


def run_detached(run_id: str, paths: RuntimePaths, repo_root: Path, log: TextIO) -> int:
    status = _StatusWriter(paths, run_id)
    existing = read_runner_status(paths, run_id)
    if is_runner_active(existing) and existing.get("pid") != os.getpid():
        print(
            f"{utc_now()} refusing start: runner pid {existing.get('pid')} is active",
            file=log,
            flush=True,
        )
        return EXIT_ALREADY_RUNNING
    if not acquire_runner_lock(paths, run_id):
        print(f"{utc_now()} refusing start: runner lock is held", file=log, flush=True)
        return EXIT_ALREADY_RUNNING
    status.start_pulse()
    try:
        return _run_locked(run_id, paths, repo_root, log, status)
    finally:
        status.stop_pulse()
        release_runner_lock(paths, run_id)


def _run_locked(
    run_id: str, paths: RuntimePaths, repo_root: Path, log: TextIO, status: _StatusWriter
) -> int:
    status.write("STARTING")
    adapters = build_adapters(paths, repo_root, log)
    if not adapters:
        status.write("ERROR", error="NO_ENGINE_AVAILABLE")
        return EXIT_NO_ENGINE
    execution = ExecutionRuntime(
        paths=paths,
        adapters=adapters,
        command_timeout_seconds=COMMAND_TIMEOUT_SECONDS,
    )

    def observer(update: dict[str, Any]) -> None:
        if update.get("run-id") not in {None, run_id}:
            return
        status.heartbeat(update)
        wp = update.get("wp-id", "")
        print(f"{utc_now()} {update.get('phase')} {wp}", file=log, flush=True)

    execution.progress_observer = observer

    resumed = execution.resume(run_id)
    resume_type = resumed["resume-type"]
    print(f"{utc_now()} resume-type: {resume_type}", file=log, flush=True)
    if resume_type == "AWAITING_OWNER_RESULT_TEST":
        status.write("ENDED", **{"final-state": "AWAITING_OWNER_RESULT_TEST"})
        return EXIT_OK
    if resume_type == "PLAN_REQUIRED":
        status.write("PLANNING")
        execution.plan(run_id)
        status.write("EXECUTING")
        outcome = execution.execute(run_id)
    elif resume_type == "PLAN_CHANGE_REQUIRED":
        status.write("PLANNING_CHANGE")
        planned = execution.plan_change(run_id)
        if planned["run"]["current-state"] == "BLOCKED":
            status.write("ENDED", **{"final-state": "BLOCKED"})
            return EXIT_OK
        status.write("EXECUTING")
        outcome = execution.execute(run_id)
    elif resume_type == "REPLAN_BLOCKED":
        # Owner decided: replan the blocked work autonomously, then continue.
        status.write("REPLANNING")
        from .errors import InvalidTransitionError

        try:
            execution.replan_blocked(run_id)
        except InvalidTransitionError as exc:
            print(f"{utc_now()} replanning failed: {exc}", file=log, flush=True)
            status.write("ENDED", **{"final-state": "BLOCKED"})
            return EXIT_OK
        status.write("EXECUTING")
        outcome = execution.execute(run_id)
    elif resume_type == "EXECUTE":
        status.write("EXECUTING")
        outcome = execution.execute(run_id, resumed=bool(resumed.get("resumed")))
    else:
        status.write("ERROR", error=f"UNEXPECTED_RESUME_TYPE:{resume_type}")
        return EXIT_NOT_EXECUTABLE

    # Self-heal: a run blocked solely on transient RETRYABLE engine failures
    # (CLI crash, rate limit) recovers deterministically — retry once instead
    # of demanding an owner decision for a hiccup.
    if (
        outcome["run"]["current-state"] == "BLOCKED"
        and _blocked_only_on_transient_failures(outcome["run"])
    ):
        print(
            f"{utc_now()} transient engine failure(s) — one automatic retry",
            file=log,
            flush=True,
        )
        status.write("RETRYING_TRANSIENT")
        retried = execution.resume(run_id)
        if retried["resume-type"] == "EXECUTE":
            status.write("EXECUTING")
            outcome = execution.execute(run_id, resumed=True)
    final = outcome["run"]
    print(
        f"{utc_now()} final state: {final['current-state']} next: {final['next-action']}",
        file=log,
        flush=True,
    )
    status.write("ENDED", **{"final-state": final["current-state"]})
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KIM OS detached execution runner")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--state-root", type=Path, default=None)
    parser.add_argument("--repo-root", type=Path, default=None)
    args = parser.parse_args(argv)
    paths = RuntimePaths.create(args.state_root)
    repo_root = (args.repo_root or Path(__file__).resolve().parents[2]).resolve(
        strict=False
    )
    log_path = paths.logs / f"exec-runner-{args.run_id}.log"
    with log_path.open("a", encoding="utf-8") as log:
        # Detached processes have no console; stray writes must not crash.
        sys.stdout = log
        sys.stderr = log
        print(f"{utc_now()} runner start pid={os.getpid()} run={args.run_id}", file=log, flush=True)
        try:
            return run_detached(args.run_id, paths, repo_root, log)
        except Exception:
            print(traceback.format_exc(), file=log, flush=True)
            try:
                _StatusWriter(paths, args.run_id).write("ERROR", error="RUNNER_EXCEPTION")
            except Exception:
                pass
            return EXIT_RUNTIME_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
