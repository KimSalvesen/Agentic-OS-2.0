"""Execution supervisor: drives work packages through their state machine.

The supervisor owns the queue, engine invocations, deterministic test
execution, the bounded repair loop and blocker creation. It never grants
authority: it consumes an already-approved contract and an ACTIVE
preauthorized execution envelope, and everything it does stays inside the
approved workspace. Every state change is reported through the journal seam
so the runtime can persist events and projections atomically with its own
rules; the supervisor holds no private truth store.
"""

from __future__ import annotations

import fnmatch
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from .engines.router import EngineRouter, RoutingDecision
from .errors import InvalidTransitionError
from .util import NO_WINDOW_CREATIONFLAGS, hash_json, new_id, utc_now
from .workpackages import (
    TERMINAL_WP_STATES,
    budget_exhaustion,
    failure_signature,
    identical_attempt_refused,
    initial_wp_state,
    validate_wp_transition,
    verify_work_package,
)


WP_RESULT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    # Strict structured-output backends (Codex/OpenAI) require every property
    # to be listed in `required`.
    "required": [
        "status",
        "files_changed",
        "commands_run",
        "tests",
        "evidence",
        "assumptions",
        "limitations",
        "findings",
        "recommended_next_action",
    ],
    "properties": {
        "status": {"type": "string", "enum": ["COMPLETED", "PARTIAL", "FAILED"]},
        "files_changed": {"type": "array", "items": {"type": "string"}},
        "commands_run": {"type": "array", "items": {"type": "string"}},
        "tests": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "limitations": {"type": "array", "items": {"type": "string"}},
        "findings": {"type": "array", "items": {"type": "string"}},
        "recommended_next_action": {"type": "string"},
    },
}

WP_REVIEW_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["result", "findings"],
    "properties": {
        "result": {"type": "string", "enum": ["PASS", "FAIL", "INCONCLUSIVE"]},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["finding_id", "severity", "description"],
                "properties": {
                    "finding_id": {"type": "string"},
                    "severity": {"type": "string", "enum": ["BLOCKING", "ADVISORY"]},
                    "description": {"type": "string"},
                },
            },
        },
    },
}


class SupervisorJournal(Protocol):
    """Persistence seam owned by the runtime; the supervisor stores nothing."""

    def wp_transition(
        self, wp_id: str, from_state: str, to_state: str, payload: dict[str, Any]
    ) -> None: ...

    def save_states(self, states: dict[str, dict[str, Any]]) -> None: ...

    def observe(self, update: dict[str, Any]) -> None: ...


def _norm(path: str) -> str:
    return path.replace("\\", "/")


def _matches_any(relative: str, globs: list[str]) -> bool:
    candidate = _norm(relative)
    for pattern in globs:
        normalized = _norm(pattern)
        if fnmatch.fnmatch(candidate, normalized):
            return True
        # "src/**" must also match "src/a/b" and bare "src"
        if normalized.endswith("/**") and (
            candidate == normalized[:-3] or candidate.startswith(normalized[:-2])
        ):
            return True
    return False


# Local build/test caches are byproducts of KIM OS running verification
# commands, never engine scope escapes; they carry no authority or evidence.
# .NET bin/obj/TestResults are included deliberately: dotnet build/test always
# regenerates them (dll, pdb, *.g.cs, nuget-cache), and in live runs they
# repeatedly produced false SCOPE_VIOLATIONs that exhausted repair budgets.
# Trade-off: generated build output is not delivery — nothing executes from a
# repo's obj/bin as source, and hand-written escapes still land in tracked
# source paths that the scope check sees.
_IGNORED_SNAPSHOT_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "bin",
    "obj",
    "TestResults",
}
_IGNORED_SNAPSHOT_SUFFIXES = (".pyc", ".pyo")


def is_ignorable_workspace_artifact(relative: str) -> bool:
    parts = _norm(relative).split("/")
    if any(part in _IGNORED_SNAPSHOT_DIRS for part in parts):
        return True
    return relative.endswith(_IGNORED_SNAPSHOT_SUFFIXES)


def workspace_snapshot(workspace: Path) -> dict[str, float]:
    """Cheap mtime+size fingerprint; scope decisions rehash only changes."""

    snapshot: dict[str, float] = {}
    for path in workspace.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            relative = _norm(str(path.relative_to(workspace)))
            if is_ignorable_workspace_artifact(relative):
                continue
            stat = path.stat()
            snapshot[relative] = stat.st_mtime_ns + stat.st_size
    return snapshot


def changed_paths(before: dict[str, float], after: dict[str, float]) -> list[str]:
    changed = [key for key, value in after.items() if before.get(key) != value]
    changed.extend(key for key in before if key not in after)
    return sorted(set(changed))


class ExecutionSupervisor:
    def __init__(
        self,
        *,
        router: EngineRouter,
        journal: SupervisorJournal,
        workspace_root: Path,
        stop_requested: Callable[[], bool],
        command_timeout_seconds: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.router = router
        self.journal = journal
        self.workspace_root = workspace_root.resolve(strict=False)
        self.stop_requested = stop_requested
        self.command_timeout_seconds = command_timeout_seconds
        self.clock = clock

    # ------------------------------------------------------------------ state

    def _transition(
        self,
        states: dict[str, dict[str, Any]],
        wp_id: str,
        to_state: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        state = states[wp_id]
        from_state = state["state"]
        validate_wp_transition(from_state, to_state)
        state["state"] = to_state
        if to_state == "RUNNING" and state.get("started-at") is None:
            state["started-at"] = utc_now()
        if to_state in TERMINAL_WP_STATES:
            state["ended-at"] = utc_now()
        self.journal.wp_transition(wp_id, from_state, to_state, payload or {})
        self.journal.save_states(states)
        self.journal.observe({"phase": to_state, "wp-id": wp_id})

    @staticmethod
    def bootstrap_states(work_packages: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {record["wp-id"]: initial_wp_state(record) for record in work_packages}

    @staticmethod
    def recover_states(
        work_packages: list[dict[str, Any]], persisted: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """Fail-closed reconciliation after a crash or restart.

        Interrupted engine work (RUNNING/REPAIRING) returns to READY: writes are
        confined to allowed paths and correctness is re-proven by tests and
        review, so re-invocation is safe. Interrupted TESTING/REVIEWING returns
        to TESTING because those steps are deterministic re-checks.
        """

        states: dict[str, dict[str, Any]] = {}
        notes: list[str] = []
        for record in work_packages:
            verify_work_package(record)
            wp_id = record["wp-id"]
            state = persisted.get(wp_id)
            if state is None:
                states[wp_id] = initial_wp_state(record)
                notes.append(f"{wp_id}: no persisted state; starting from QUEUED")
                continue
            if state.get("record-hash") != record["record-hash"]:
                raise InvalidTransitionError(
                    f"Persisted state for {wp_id} does not bind the immutable record"
                )
            state = dict(state)
            interrupted = state["state"]
            if interrupted in {"RUNNING", "REPAIRING"}:
                state["state"] = "READY"
                notes.append(f"{wp_id}: interrupted {interrupted}; re-queued as READY")
            elif interrupted in {"TESTING", "REVIEWING"}:
                state["state"] = "TESTING"
                notes.append(f"{wp_id}: interrupted {interrupted}; deterministic re-test")
            elif interrupted == "BLOCKED":
                blocker = state.get("blocker") or {}
                violating = (blocker.get("detail") or {}).get("paths") or []
                failure = (blocker.get("detail") or {}).get("failure") or {}
                # The approved write surface of the whole run: what any
                # non-cancelled package may write. A "violation" that stays
                # inside it (tests generating another package's artifact) is
                # wrong-package attribution, not a workspace escape.
                run_surface = [
                    glob
                    for other in work_packages
                    if persisted.get(other["wp-id"], {}).get("state") != "CANCELLED"
                    for glob in other.get("allowed-paths", [])
                ]
                forbidden = record.get("forbidden-paths", [])
                if (
                    blocker.get("blocker-reason") == "SCOPE_VIOLATION"
                    and violating
                    and all(
                        not _matches_any(path, forbidden)
                        and (
                            is_ignorable_workspace_artifact(path)
                            or _matches_any(path, run_surface)
                        )
                        for path in violating
                    )
                ):
                    state["state"] = "READY"
                    state["blocker"] = None
                    notes.append(
                        f"{wp_id}: SCOPE_VIOLATION stayed within the run's "
                        "approved write surface; re-queued as READY"
                    )
                elif (
                    blocker.get("blocker-reason")
                    in {"REVIEW_INVOCATION_FAILED", "ENGINE_INVOCATION_FAILED"}
                    and failure.get("retryability") == "RETRYABLE"
                ):
                    # A transient engine outage (CLI crash, rate limit) is not
                    # a defect in the work: re-check deterministically. Review
                    # failures re-enter at TESTING (tests then a fresh review);
                    # execute failures re-queue the package.
                    state["state"] = (
                        "TESTING"
                        if blocker.get("blocker-reason") == "REVIEW_INVOCATION_FAILED"
                        else "READY"
                    )
                    state["blocker"] = None
                    notes.append(
                        f"{wp_id}: transient RETRYABLE engine failure "
                        f"({blocker.get('blocker-reason')}); re-queued"
                    )
            states[wp_id] = state
        return states, notes

    # ------------------------------------------------------------ invocation

    def _context_package(
        self,
        *,
        role: str,
        run: dict[str, Any],
        contract: dict[str, Any],
        envelope: dict[str, Any],
        record: dict[str, Any],
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        package: dict[str, Any] = {
            "context-package-id": new_id("ctx"),
            "context-role": role,
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": "project.execute.v1",
            "skill-version": "1.0.0",
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "execution-envelope-id": envelope["envelope-id"],
            "workspace-root": str(self.workspace_root),
            "work-package": record,
            "allowed-paths": record["allowed-paths"],
            "forbidden-paths": record["forbidden-paths"],
            "forbidden-actions": [
                "write-outside-allowed-paths",
                "push",
                "remote-mutation",
                "deploy",
                "credential-access",
                "authority-claim",
            ],
            "acceptance-criteria": record["acceptance-criteria"],
            "verification-requirements": record["verification-commands"],
        }
        if extra:
            package.update(extra)
        package["package-hash"] = hash_json(package)
        return package

    def _invoke(
        self,
        *,
        decision: RoutingDecision,
        package: dict[str, Any],
        schema: dict[str, Any],
        instruction: str,
    ) -> dict[str, Any]:
        result = decision.adapter.invoke(
            role=decision.adapter_role,
            context_package=package,
            output_schema=schema,
            instruction=instruction,
        )
        if not result.ok or result.normalized is None:
            failure = dict(result.failure or {"failure-code": "ENGINE_RESULT_MISSING"})
            failure["stderr-tail"] = (result.stderr or "")[-800:]
            failure["stdout-tail"] = (result.stdout or "")[-800:]
            return {"ok": False, "failure": failure, "provenance": result.provenance}
        return {"ok": True, "normalized": result.normalized, "provenance": result.provenance}

    # ------------------------------------------------------------ test phase

    def run_verification_commands(self, record: dict[str, Any]) -> dict[str, Any]:
        """KIM OS runs the tests itself; an engine claim is never the evidence."""

        outcomes: list[dict[str, Any]] = []
        all_pass = True
        for command in record["verification-commands"]:
            argv = shlex.split(command, posix=False)
            try:
                completed = subprocess.run(
                    argv,
                    cwd=self.workspace_root,
                    capture_output=True,
                    timeout=self.command_timeout_seconds,
                    check=False,
                    creationflags=NO_WINDOW_CREATIONFLAGS,
                )
                exit_code = completed.returncode
                try:
                    stdout = (completed.stdout or b"").decode("utf-8", errors="strict")
                    stderr = (completed.stderr or b"").decode("utf-8", errors="strict")
                    tail = (stdout + "\n" + stderr)[-4000:]
                except UnicodeError:
                    # Non-UTF-8 evidence is a verification failure, not something
                    # to silently repair into lossy text.
                    exit_code = exit_code if exit_code != 0 else -3
                    tail = "NON_UTF8_TEST_OUTPUT"
            except subprocess.TimeoutExpired:
                exit_code = -1
                tail = f"TIMEOUT after {self.command_timeout_seconds}s"
            except OSError as exc:
                exit_code = -2
                tail = f"LAUNCH_FAILED: {exc}"
            outcomes.append({"command": command, "exit-code": exit_code, "output-tail": tail})
            if exit_code != 0:
                all_pass = False
        return {"pass": all_pass, "outcomes": outcomes}

    # ------------------------------------------------------------- main loop

    def execute(
        self,
        *,
        run: dict[str, Any],
        contract: dict[str, Any],
        envelope: dict[str, Any],
        work_packages: list[dict[str, Any]],
        states: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        by_id = {record["wp-id"]: record for record in work_packages}
        by_number = {record["wp-number"]: record for record in work_packages}
        for record in work_packages:
            verify_work_package(record, run_id=run["run-id"])
        stopped = False
        while True:
            if self.stop_requested():
                stopped = True
                break
            progressed = False
            for record in sorted(work_packages, key=lambda item: item["wp-number"]):
                wp_id = record["wp-id"]
                state = states[wp_id]
                if state["state"] == "QUEUED" and self._deps_verified(record, by_number, states):
                    self._transition(states, wp_id, "READY", {"reason": "DEPENDENCIES_VERIFIED"})
                    progressed = True
            ready = [
                record
                for record in sorted(work_packages, key=lambda item: item["wp-number"])
                if states[record["wp-id"]]["state"] in {"READY", "TESTING"}
            ]
            if not ready:
                break
            for record in ready:
                if self.stop_requested():
                    stopped = True
                    break
                outcome = self._drive_work_package(
                    run=run,
                    contract=contract,
                    envelope=envelope,
                    record=record,
                    states=states,
                )
                if outcome != "NO_PROGRESS":
                    progressed = True
            if stopped or not progressed:
                break
        summary = {
            "stopped": stopped,
            "states": {wp_id: state["state"] for wp_id, state in states.items()},
            "verified": [
                wp_id for wp_id, state in states.items() if state["state"] == "VERIFIED"
            ],
            "blocked": [
                {"wp-id": wp_id, "blocker": state.get("blocker")}
                for wp_id, state in states.items()
                if state["state"] == "BLOCKED"
            ],
            "failed": [wp_id for wp_id, state in states.items() if state["state"] == "FAILED"],
        }
        # Work packages cancelled by a replan are superseded, not outstanding.
        active_count = sum(
            1 for state in states.values() if state["state"] != "CANCELLED"
        )
        summary["complete"] = (
            not stopped
            and not summary["blocked"]
            and not summary["failed"]
            and len(summary["verified"]) == active_count
        )
        return summary

    @staticmethod
    def _deps_verified(
        record: dict[str, Any],
        by_number: dict[int, dict[str, Any]],
        states: dict[str, dict[str, Any]],
    ) -> bool:
        for dep in record.get("dependencies", []):
            dep_record = by_number.get(dep + 1)
            if dep_record is None or states[dep_record["wp-id"]]["state"] != "VERIFIED":
                return False
        return True

    def _block(
        self,
        states: dict[str, dict[str, Any]],
        wp_id: str,
        reason: str,
        detail: dict[str, Any],
    ) -> None:
        blocker = {
            "blocker-id": new_id("blocker"),
            "blocker-reason": reason,
            "blocked-from-state": states[wp_id]["state"],
            "resolution-condition": "OWNER_DECISION_REQUIRED",
            "detail": detail,
            "created-at": utc_now(),
        }
        states[wp_id]["blocker"] = blocker
        self._transition(states, wp_id, "BLOCKED", {"blocker": blocker})

    def _drive_work_package(
        self,
        *,
        run: dict[str, Any],
        contract: dict[str, Any],
        envelope: dict[str, Any],
        record: dict[str, Any],
        states: dict[str, dict[str, Any]],
    ) -> str:
        wp_id = record["wp-id"]
        state = states[wp_id]
        loop_start = self.clock()

        if state["state"] == "READY":
            outcome = self._execute_step(run, contract, envelope, record, states)
            if outcome != "CONTINUE":
                return outcome

        while states[wp_id]["state"] == "TESTING":
            if self.stop_requested():
                return "STOPPED"
            test_result = self.run_verification_commands(record)
            if test_result["pass"]:
                # The green outcomes belong to the record of work: a clean
                # first-try pass must be visible in the report, not only in
                # the event payload.
                states[wp_id]["last-tests"] = test_result["outcomes"]
                self._transition(
                    states, wp_id, "REVIEWING", {"tests": test_result["outcomes"]}
                )
                return self._review_step(run, contract, envelope, record, states, test_result)
            signature = failure_signature(
                commands=[item["command"] for item in test_result["outcomes"]],
                exit_codes=[item["exit-code"] for item in test_result["outcomes"]],
                summary="\n".join(item["output-tail"][-500:] for item in test_result["outcomes"]),
            )
            state = states[wp_id]
            state["attempts"].append(
                {
                    "attempt": len(state["attempts"]) + 1,
                    "phase": "TEST",
                    "failure-signature": signature,
                    "tests": test_result["outcomes"],
                    "recorded-at": utc_now(),
                }
            )
            exhausted = budget_exhaustion(
                state, record["budget"], elapsed_seconds=self.clock() - loop_start
            )
            if exhausted:
                self._block(states, wp_id, exhausted, {"failure-signature": signature})
                return "BLOCKED"
            repair = self._repair_step(
                run, contract, envelope, record, states, test_result, signature
            )
            if repair != "CONTINUE":
                return repair
        return "NO_PROGRESS"

    # ------------------------------------------------------------ WP phases

    def _execute_step(self, run, contract, envelope, record, states) -> str:
        wp_id = record["wp-id"]
        role = record["engine-requirement"]["role"]
        if role not in {"EXECUTION", "TEST", "REVIEW", "FALSIFICATION"}:
            role = "EXECUTION"
        try:
            decision = self.router.route(role=role if role != "EXECUTION" else "EXECUTION")
        except Exception as exc:
            self._block(states, wp_id, "NO_CAPABLE_ENGINE", {"error": str(exc)})
            return "BLOCKED"
        states[wp_id]["assigned-engine"] = decision.engine_id
        self._transition(
            states, wp_id, "RUNNING", {"engine-selection": decision.as_event_payload()}
        )
        before = workspace_snapshot(self.workspace_root)
        invocation = self._invoke(
            decision=decision,
            package=self._context_package(
                role="EXECUTION",
                run=run,
                contract=contract,
                envelope=envelope,
                record=record,
            ),
            schema=WP_RESULT_SCHEMA,
            instruction=(
                "Execute exactly this work package inside the approved workspace. "
                "Write only within allowed-paths. Never touch forbidden paths, "
                "remote systems, credentials or authority records. Report honestly."
            ),
        )
        after = workspace_snapshot(self.workspace_root)
        violations = [
            path
            for path in changed_paths(before, after)
            if not _matches_any(path, record["allowed-paths"])
            or _matches_any(path, record["forbidden-paths"])
        ]
        if violations:
            self._block(
                states,
                wp_id,
                "SCOPE_VIOLATION",
                {"paths": violations, "engine": decision.engine_id},
            )
            return "BLOCKED"
        if not invocation["ok"]:
            state = states[wp_id]
            state["attempts"].append(
                {
                    "attempt": len(state["attempts"]) + 1,
                    "phase": "EXECUTE",
                    "failure-signature": hash_json(invocation["failure"]),
                    "failure": invocation["failure"],
                    "recorded-at": utc_now(),
                }
            )
            retryable = invocation["failure"].get("retryability") == "RETRYABLE"
            if retryable and len(state["attempts"]) < record["budget"]["max-repair-loops"]:
                self._transition(states, wp_id, "BLOCKED", {"transient": True, "failure": invocation["failure"]})
                states[wp_id]["blocker"] = None
                self._transition(states, wp_id, "READY", {"reason": "RETRY_AFTER_ENGINE_FAILURE"})
                return "CONTINUE_LATER"
            self._block(states, wp_id, "ENGINE_INVOCATION_FAILED", {"failure": invocation["failure"]})
            return "BLOCKED"
        states[wp_id]["last-result"] = invocation["normalized"]
        self._transition(
            states,
            wp_id,
            "TESTING",
            {"engine-result-status": invocation["normalized"].get("status")},
        )
        return "CONTINUE"

    def _repair_step(
        self, run, contract, envelope, record, states, test_result, signature
    ) -> str:
        wp_id = record["wp-id"]
        self._transition(states, wp_id, "REPAIRING", {"failure-signature": signature})
        states[wp_id]["repair-loops"] = states[wp_id].get("repair-loops", 0) + 1
        try:
            decision = self.router.route(role="REPAIR")
        except Exception as exc:
            self._block(states, wp_id, "NO_CAPABLE_ENGINE", {"error": str(exc)})
            return "BLOCKED"
        failure_context = {
            "failed-tests": test_result["outcomes"],
            "failure-signature": signature,
            "prior-attempts": [
                {
                    "attempt": item["attempt"],
                    "phase": item["phase"],
                    "failure-signature": item.get("failure-signature"),
                    "hypothesis": item.get("hypothesis"),
                    "change-summary": item.get("change-summary"),
                }
                for item in states[wp_id]["attempts"]
            ],
            "identical-retry-rule": (
                "A change identical to one that already failed with the same "
                "failure signature is forbidden; propose a different hypothesis."
            ),
        }
        before = workspace_snapshot(self.workspace_root)
        invocation = self._invoke(
            decision=decision,
            package=self._context_package(
                role="EXECUTION",
                run=run,
                contract=contract,
                envelope=envelope,
                record=record,
                extra={"repair-context": failure_context},
            ),
            schema=WP_RESULT_SCHEMA,
            instruction=(
                "Repair the failing work package. Diagnose from the failed test "
                "evidence, state your hypothesis in `assumptions`, apply the "
                "smallest correct fix within allowed-paths, and report files "
                "changed honestly."
            ),
        )
        after = workspace_snapshot(self.workspace_root)
        violations = [
            path
            for path in changed_paths(before, after)
            if not _matches_any(path, record["allowed-paths"])
            or _matches_any(path, record["forbidden-paths"])
        ]
        if violations:
            self._block(states, wp_id, "SCOPE_VIOLATION", {"paths": violations})
            return "BLOCKED"
        if not invocation["ok"]:
            self._block(states, wp_id, "ENGINE_INVOCATION_FAILED", {"failure": invocation["failure"]})
            return "BLOCKED"
        change_summary = "; ".join(invocation["normalized"].get("files_changed", [])) or "no files changed"
        if identical_attempt_refused(
            states[wp_id], change_summary=change_summary, failure_sig=signature
        ):
            self._block(
                states,
                wp_id,
                "IDENTICAL_REPAIR_REFUSED",
                {"change-summary": change_summary, "failure-signature": signature},
            )
            return "BLOCKED"
        attempts = states[wp_id]["attempts"]
        if attempts:
            attempts[-1]["hypothesis"] = "; ".join(
                invocation["normalized"].get("assumptions", [])
            )
            attempts[-1]["change-summary"] = change_summary
        self._transition(states, wp_id, "RUNNING", {"repair-loop": states[wp_id]["repair-loops"]})
        self._transition(states, wp_id, "TESTING", {"after-repair": True})
        return "CONTINUE"

    def _review_step(self, run, contract, envelope, record, states, test_result) -> str:
        wp_id = record["wp-id"]
        executor = states[wp_id].get("assigned-engine") or ""
        decision = self.router.route_verification(executor_engine_id=executor)
        invocation = self._invoke(
            decision=decision,
            package=self._context_package(
                role="VERIFICATION",
                run=run,
                contract=contract,
                envelope=envelope,
                record=record,
                extra={
                    "review-inputs": {
                        "tests": test_result["outcomes"],
                        "engine-result": states[wp_id].get("last-result"),
                        "independence-level": decision.independence_level,
                    }
                },
            ),
            schema=WP_REVIEW_SCHEMA,
            instruction=(
                "Independently review this work package result against its "
                "acceptance criteria. Try to falsify it. Report findings with "
                "severity BLOCKING only for real acceptance violations."
            ),
        )
        if not invocation["ok"]:
            self._block(
                states, wp_id, "REVIEW_INVOCATION_FAILED", {"failure": invocation["failure"]}
            )
            return "BLOCKED"
        review = invocation["normalized"]
        states[wp_id]["last-review"] = {
            "review": review,
            "engine-id": decision.engine_id,
            "independence-level": decision.independence_level,
        }
        blocking = [
            finding
            for finding in review.get("findings", [])
            if finding.get("severity") == "BLOCKING"
        ]
        if review.get("result") == "PASS" and not blocking:
            self._transition(
                states,
                wp_id,
                "VERIFIED",
                {
                    "review-result": review.get("result"),
                    "independence-level": decision.independence_level,
                    "reviewer-engine": decision.engine_id,
                },
            )
            return "VERIFIED"
        signature = failure_signature(
            commands=["review"],
            exit_codes=[1],
            summary="; ".join(finding["description"] for finding in blocking) or review.get("result", "FAIL"),
        )
        state = states[wp_id]
        state["attempts"].append(
            {
                "attempt": len(state["attempts"]) + 1,
                "phase": "REVIEW",
                "failure-signature": signature,
                "findings": blocking,
                "recorded-at": utc_now(),
            }
        )
        exhausted = budget_exhaustion(state, record["budget"], elapsed_seconds=0.0)
        if exhausted:
            self._block(states, wp_id, exhausted, {"findings": blocking})
            return "BLOCKED"
        return self._repair_step(
            run,
            contract,
            envelope,
            record,
            states,
            {"outcomes": [{"command": "review", "exit-code": 1, "output-tail": finding["description"]} for finding in blocking]},
            signature,
        )
