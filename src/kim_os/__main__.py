"""Command-line entry point for KIM OS Launcher v0.1 EXPERIMENTAL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import KimRuntime
from .errors import KimOSError
from .ui import ConsoleUI


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="KIM OS Launcher v0.1 EXPERIMENTAL")
    parser.add_argument(
        "--resume",
        metavar="RUN_ID",
        help="Continue using verified persistent run evidence (pre-execution unblock or checkpoint resume)",
    )
    parser.add_argument("--state-root", type=Path, help="Override runtime state root (mainly for tests)")
    parser.add_argument("--mock-e2e", type=Path, metavar="PROJECT_PATH", help=argparse.SUPPRESS)
    parser.add_argument(
        "--mock-verification-result",
        choices=("PASS", "FAIL", "INCONCLUSIVE"),
        default="PASS",
        help=argparse.SUPPRESS,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo_root = Path(__file__).resolve().parents[2]
    runtime = KimRuntime.create(
        repo_root,
        state_root=args.state_root,
        use_mock=args.mock_e2e is not None,
        mock_verification_result=args.mock_verification_result,
    )
    if args.mock_e2e is not None:
        contract = runtime.create_project_run(
            {
                "project-purpose": "Mock end-to-end bootstrap",
                "requested-workspace": str(args.mock_e2e),
                "constraints": ["Test only"],
                "actor-label": "mock-owner-action",
                "project-name": args.mock_e2e.name,
            }
        )
        run_id = runtime.run_store.list()[-1]["run-id"]
        runtime.approve_and_run(run_id, "mock-owner-action", git_init=False)
        result = runtime.execute_confirmed(run_id)
        print(f"MOCK_E2E {run_id} {result['receipt']['verification-result']}")
        return 0 if result["receipt"]["verification-result"] == "PASS" else 1
    ui = ConsoleUI(runtime)
    try:
        if args.resume:
            ui.resume(args.resume)
            return 0
        return ui.run()
    except (KimOSError, OSError, ValueError) as exc:
        print(f"KIM OS error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        ui.report_interrupted()
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
