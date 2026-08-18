"""Disposable real-engine qualification for project.execute.v1.

Runs one autonomous execution run in an isolated state root and a disposable
workspace, using the REAL local engine CLIs (Codex for EXECUTION, Grok for
VERIFICATION). Proves that KIM OS itself starts at least two real engine
processes in one autonomous run, that the scope guard and review independence
operate against real engines, and that the run ends at
AWAITING_OWNER_RESULT_TEST with a receipt and report.

Costs real engine time/tokens; run on demand, never in the default test suite:

    python scripts/qualify_real_engines.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from kim_os.core import KimRuntime  # noqa: E402
from kim_os.engines.codex import CodexAdapter  # noqa: E402
from kim_os.engines.grok import GrokAdapter  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.execution import ExecutionRuntime  # noqa: E402
from kim_os.util import new_id  # noqa: E402

# Execution-relevant deterministic plan: the mock bootstrap contract's own
# acceptance criteria concern the bootstrap package (which execution may not
# touch), so the qualification supplies criteria the executor can actually
# satisfy and the reviewer can actually falsify.
QUALIFICATION_PLAN = {
    "work_packages": [
        {
            "goal": (
                "Skapa exakt två filer i projektroten: HELLO.md med första raden "
                "'# KIM OS real engine qualification' och en rad med dagens datum "
                "i ISO-format (YYYY-MM-DD), samt check_hello.py som avslutar med "
                "exit-kod 0 om HELLO.md uppfyller kraven och annars 1."
            ),
            "inputs": [],
            "allowed_paths": ["HELLO.md", "check_hello.py"],
            "forbidden_paths": [],
            "acceptance_criteria": [
                {
                    "criterion_id": "AC-EXEC-01",
                    "rule": "HELLO.md finns med korrekt rubrik och ISO-datum, verifierat av check_hello.py",
                    "verification_command": "python check_hello.py",
                }
            ],
            "verification_commands": ["python check_hello.py"],
            "dependencies": [],
            "risk": "STANDARD",
            "engine_requirement": {"role": "EXECUTION", "write": True, "structured_output": True},
        }
    ]
}


def main() -> int:
    # Never tempfile.mkdtemp here: its restrictive DACL makes Codex-sandbox-
    # written files unreadable on Windows. A plain directory inherits normal
    # ACLs and stays readable.
    base = Path(tempfile.gettempdir()) / f"kim-qualify-{new_id('q')[2:10]}"
    base.mkdir(parents=True)
    state_root = base / "state"
    workspace = base / "workspaces" / "real-engine-qualification"
    workspace.parent.mkdir(parents=True, exist_ok=True)
    print(f"[qualify] disposable base: {base}")

    runtime = KimRuntime.create(REPO, state_root=state_root, adapter=MockAdapter())
    contract = runtime.create_project_run(
        {
            "project-purpose": (
                "Skapa exakt en fil HELLO.md i projektroten med rubriken "
                "'# KIM OS real engine qualification' och en rad som beskriver "
                "dagens datum i ISO-format. Gör ingenting annat."
            ),
            "requested-workspace": str(workspace),
            "constraints": ["offline", "no remote", "smallest possible change"],
            "actor-label": "autonomous-qualification",
            "project-name": "real-engine-qualification",
            "desired-engine": "mock",
            "risk-level": "STANDARD",
        }
    )
    run_id = contract["run-id"]
    runtime.approve_and_run(run_id, "autonomous-qualification")
    runtime.execute_confirmed(run_id)
    print(f"[qualify] bootstrap COMPLETE: {run_id}")

    codex = CodexAdapter(runtime.paths, REPO, timeout_seconds=600)
    grok = GrokAdapter(runtime.paths, REPO, timeout_seconds=600)
    for adapter in (codex, grok):
        capability = adapter.detect()
        print(
            f"[qualify] engine {capability.engine_id}: {capability.status} "
            f"{capability.client_version} roles={capability.supported_roles}"
        )
        if capability.status != "AVAILABLE":
            print("[qualify] FAIL: required real engine unavailable")
            return 2

    # No PLANNING-capable engine is registered, so the deterministic fallback
    # plan is used; the qualification stays reproducible.
    execution = ExecutionRuntime(
        paths=runtime.paths,
        adapters={"codex": codex, "grok": grok},
        command_timeout_seconds=600,
    )
    execution._fallback_plan = lambda contract: QUALIFICATION_PLAN
    run = execution.create_execution_run(
        bootstrap_runtime=runtime,
        bootstrap_run_id=run_id,
        actor_label="autonomous-qualification",
    )
    execution.plan(run["run-id"])
    planned = execution.run_store.get(run["run-id"])
    print(f"[qualify] plan source: {planned['planner']['source']}")

    outcome = execution.execute(run["run-id"])
    final = outcome["run"]
    print(f"[qualify] final state: {final['current-state']}")
    print(f"[qualify] wp states: {json.dumps({k: v['state'] for k, v in final['work-packages'].items()})}")

    engines_used = set()
    for state in final["work-packages"].values():
        if state.get("assigned-engine"):
            engines_used.add(state["assigned-engine"])
        review = state.get("last-review")
        if review and review.get("engine-id"):
            engines_used.add(review["engine-id"])
    print(f"[qualify] real engines used in run: {sorted(engines_used)}")

    hello = workspace / "HELLO.md"
    print(f"[qualify] HELLO.md exists: {hello.is_file()}")
    if hello.is_file():
        print("[qualify] HELLO.md content:")
        print(hello.read_text(encoding="utf-8"))

    checks = {
        "final-state-awaiting-owner": final["current-state"] == "AWAITING_OWNER_RESULT_TEST",
        "two-real-engines": len(engines_used) >= 2,
        "receipt-issued": bool(outcome.get("receipt")),
        "report-written": bool(outcome.get("report")),
        "ledger-valid": execution.ledger.verify(run["run-id"]).valid,
        "workspace-artifact": hello.is_file(),
    }
    for name, ok in checks.items():
        print(f"[qualify] {name}: {'PASS' if ok else 'FAIL'}")
    if outcome.get("report"):
        print(f"[qualify] report: {outcome['report']['report-path']}")
    all_ok = all(checks.values())
    print(f"[qualify] RESULT: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
