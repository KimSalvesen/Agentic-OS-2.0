"""ToolHolderVision pilot: KIM OS autonomous execution over the real package.

Consumes C:/Users/Admin/Documents/00_Projekt/ToolHolderVision-001/KIM-BOOTSTRAP
as the approved contract input, plans work packages with the real Claude CLI,
executes/repairs with the real Codex CLI, and falsifies/reviews with the real
Grok CLI. Ends at AWAITING_OWNER_RESULT_TEST (or BLOCKED with parked owner
decisions). Uses the default KIM OS state root so the run is inspectable by
the normal launcher.

    python scripts/run_toolholdervision_pilot.py [--resume RUN_ID]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from kim_os.engines.claude import ClaudeAdapter  # noqa: E402
from kim_os.engines.codex import CodexAdapter  # noqa: E402
from kim_os.engines.grok import GrokAdapter  # noqa: E402
from kim_os.execution import ExecutionRuntime  # noqa: E402
from kim_os.state import RuntimePaths  # noqa: E402

WORKSPACE = Path(r"C:\Users\Admin\Documents\00_Projekt\ToolHolderVision-001")


def main() -> int:
    resume_id = None
    if "--resume" in sys.argv:
        resume_id = sys.argv[sys.argv.index("--resume") + 1]
    paths = RuntimePaths.create(None)
    adapters = {
        "claude": ClaudeAdapter(paths, REPO, timeout_seconds=900),
        "codex": CodexAdapter(paths, REPO, timeout_seconds=1800),
        "grok": GrokAdapter(paths, REPO, timeout_seconds=900),
    }
    for engine_id, adapter in adapters.items():
        capability = adapter.detect()
        print(f"[pilot] {engine_id}: {capability.status} {capability.client_version}")
        if capability.status != "AVAILABLE":
            print(f"[pilot] FAIL: engine unavailable: {engine_id}")
            return 2
    execution = ExecutionRuntime(paths=paths, adapters=adapters, command_timeout_seconds=1200)
    execution.progress_observer = lambda update: print(
        f"[pilot][{update.get('run-id','')[:12]}] {update.get('phase')} {update.get('wp-id','')}",
        flush=True,
    )

    if resume_id:
        resumed = execution.resume(resume_id)
        print(f"[pilot] resume-type: {resumed['resume-type']}")
        if resumed["resume-type"] == "EXECUTE":
            run_state = execution.run_store.get(resume_id)
            if run_state["current-state"] == "BLOCKED" and "--replan" in sys.argv:
                new_records = execution.replan_blocked(resume_id)
                print(f"[pilot] replanned: {len(new_records)} new work packages")
                outcome = execution.execute(resume_id)
            else:
                outcome = execution.execute(resume_id, resumed=True)
        elif resumed["resume-type"] == "PLAN_REQUIRED":
            execution.plan(resume_id)
            outcome = execution.execute(resume_id)
        else:
            print("[pilot] nothing to execute")
            return 0
        run_id = resume_id
    else:
        run = execution.create_execution_run_from_package(
            workspace=WORKSPACE, actor_label="kim-owner-approved-pilot"
        )
        run_id = run["run-id"]
        print(f"[pilot] execution run: {run_id}")
        records = execution.plan(run_id)
        planned = execution.run_store.get(run_id)
        print(f"[pilot] plan source: {planned['planner']['source']}, WPs: {len(records)}")
        for record in records:
            print(f"[pilot]   {record['wp-id']}: {record['goal'][:100]}")
        outcome = execution.execute(run_id)

    final = outcome["run"]
    print(f"[pilot] final state: {final['current-state']}")
    print(f"[pilot] next action: {final['next-action']}")
    for wp_id, state in final.get("work-packages", {}).items():
        print(f"[pilot]   {wp_id}: {state['state']} engine={state.get('assigned-engine')} repairs={state.get('repair-loops')}")
    if final.get("report-path"):
        print(f"[pilot] report: {final['report-path']}")
    if outcome.get("receipt"):
        print(f"[pilot] receipt: {outcome['receipt']['receipt-id']}")
    engines_used = set()
    for state in final.get("work-packages", {}).values():
        if state.get("assigned-engine"):
            engines_used.add(state["assigned-engine"])
        if state.get("last-review", {}).get("engine-id"):
            engines_used.add(state["last-review"]["engine-id"])
    print(f"[pilot] engines used: {sorted(engines_used)}")
    print(f"[pilot] run id (for resume/decision): {run_id}")
    return 0 if final["current-state"] == "AWAITING_OWNER_RESULT_TEST" else 1


if __name__ == "__main__":
    raise SystemExit(main())
