"""Small Swedish terminal UI. It forwards actions but owns no authority."""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from .contracts import blocking_questions
from .core import (
    CONTINUE_CURRENT_STATE,
    RESUME_CHECKPOINT,
    RESUME_NOT_RESUMABLE,
    RESUME_PRE_EXECUTION_UNBLOCK,
    KimRuntime,
)
from .errors import KimOSError


MENU = """KIM / CADCAM AGENTIC OS
Mode: EXPERIMENTAL

1. Starta nytt projekt
2. Visa aktiva körningar
3. Visa väntande beslut
4. Visa körningskvitto
5. Inställningar
0. Avsluta"""


class ConsoleUI:
    def __init__(
        self,
        runtime: KimRuntime,
        *,
        input_fn: Callable[[str], str] = input,
        output_fn: Callable[[str], None] = print,
        progress_interval_seconds: float = 12.0,
    ) -> None:
        self.runtime = runtime
        self.input = input_fn
        self.output = output_fn
        self.current_run_id: str | None = None
        # Even test seams are rate-limited so a slow terminal cannot be flooded.
        self.progress_interval_seconds = max(0.1, progress_interval_seconds)
        self._progress_engine_display: str | None = None

    def _progress_line(
        self, phase: str, elapsed: float, context_id: str | None = None
    ) -> str:
        if phase == "VERIFYING":
            label = "Verifierar — VERIFYING"
        elif phase == "WAITING_FOR_OWNER":
            label = "Väntar på ägare — WAITING_FOR_OWNER"
        elif phase == "BLOCKED":
            label = "Blockerad — BLOCKED"
        elif phase == "UNDERSTANDING":
            label = "Arbetar — UNDERSTANDING"
        else:
            label = f"Arbetar — {phase}"
        if self._progress_engine_display is None:
            adapter = getattr(self.runtime, "adapter", None)
            if adapter is not None:
                self._progress_engine_display = adapter.detect().display_name
            else:
                self._progress_engine_display = str(
                    getattr(self.runtime, "engine_id", "configured engine")
                )
        line = (
            f"{label} | Elapsed: {elapsed:.1f} s | "
            f"Engine: {self._progress_engine_display}"
        )
        if context_id:
            line += f" | Context: {context_id}"
        return line

    @contextmanager
    def _progress(self, phase: str, run_id: str | None = None) -> Iterator[None]:
        """Display bounded process progress without touching authority or stdin."""

        stopped = threading.Event()
        state_lock = threading.Lock()
        progress_state: dict[str, Any] = {"phase": phase, "context-id": None}
        started = time.monotonic()
        self.output(self._progress_line(phase, 0.0))

        def observe(update: dict[str, Any]) -> None:
            if run_id and update.get("run-id") not in {None, run_id}:
                return
            with state_lock:
                progress_state["phase"] = update.get("phase", progress_state["phase"])
                progress_state["context-id"] = update.get("context-id")

        set_observer = getattr(self.runtime, "set_progress_observer", None)
        previous_observer = set_observer(observe) if callable(set_observer) else None

        def heartbeat() -> None:
            while not stopped.wait(self.progress_interval_seconds):
                try:
                    with state_lock:
                        current_phase = str(progress_state["phase"])
                        context_id = progress_state.get("context-id")
                    self.output(
                        self._progress_line(
                            current_phase,
                            time.monotonic() - started,
                            context_id,
                        )
                    )
                except Exception:
                    # Progress is best-effort UI only.  It must never produce a
                    # background traceback or influence persistent run state.
                    return

        worker = threading.Thread(
            target=heartbeat,
            name="kim-os-progress",
            daemon=True,
        )
        worker.start()
        try:
            yield
        finally:
            stopped.set()
            worker.join(timeout=min(1.0, self.progress_interval_seconds + 0.1))
            if callable(set_observer):
                set_observer(previous_observer)

    @staticmethod
    def render_menu() -> str:
        return MENU

    def run(self) -> int:
        while True:
            try:
                self.output("\n" + MENU)
                choice = self.input("\nVal: ").strip()
                if not choice:
                    continue
                if choice == "1":
                    self.start_project()
                elif choice == "2":
                    self.show_active_runs()
                elif choice == "3":
                    self.show_pending_decisions()
                elif choice == "4":
                    self.show_receipts()
                elif choice == "5":
                    self.show_settings()
                elif choice == "0":
                    return 0
                else:
                    self.output("Ogiltigt val.")
            except (KimOSError, OSError, ValueError) as exc:
                self.output(f"Fel: {exc}")
            except KeyboardInterrupt:
                self.report_interrupted()
                return 130

    def report_interrupted(self) -> None:
        if self.current_run_id:
            self.output(f"Körningen pausades säkert. Run-id: {self.current_run_id}")
        else:
            self.output("Åtgärden avbröts. Ingen run skapades.")

    def _ask_optional(self, prompt: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        value = self.input(f"{prompt}{suffix}: ").strip()
        return value or default

    def _ask_multiline(self, prompt: str) -> str:
        """Read free text until KLAR appears by itself, preserving internal whitespace."""

        self.output(prompt)
        self.output("Klistra in eller skriv hela beskrivningen.")
        self.output("Tomrader är tillåtna.")
        self.output("Skriv KLAR på en egen rad när du är färdig.")
        lines: list[str] = []
        while True:
            line = self.input("> ")
            if line.strip().casefold() == "klar":
                return "\n".join(lines)
            lines.append(line)

    def start_project(self) -> None:
        settings = self.runtime.settings.load()
        known_run_ids = {run["run-id"] for run in self.runtime.run_store.list()}
        purpose = self._ask_multiline("Vad vill du skapa?")
        if not purpose.strip():
            raise ValueError("Beskriv vad projektet ska åstadkomma")
        default_path = str(Path(settings["default-project-root"]) / "nytt-projekt")
        workspace = self._ask_optional("Var ska projektet ligga?", default_path)
        constraints_text = self._ask_multiline("Kända begränsningar?")
        actor = os.environ.get("USERNAME", "local-owner")
        project_name = Path(workspace).name
        risk = "STANDARD"
        engine = settings["default-engine"]
        technical = "Inte angiven"
        context = ""
        constraints = [
            item.strip()
            for line in constraints_text.splitlines()
            for item in line.split(";")
            if item.strip()
        ]
        self.output("\nSkapar immutable intent och startar separat UNDERSTANDING-context …")
        try:
            with self._progress("UNDERSTANDING"):
                contract = self.runtime.create_project_run(
                    {
                        "project-purpose": purpose,
                        "requested-workspace": workspace,
                        "constraints-raw": constraints_text,
                        "constraints": constraints,
                        "constraints-derived": {
                            "items": constraints,
                            "source-field": "constraints-raw",
                            "derivation": "split-lines-then-semicolons-and-trim-items",
                        },
                        "actor-label": actor,
                        "project-name": project_name,
                        "risk-level": risk,
                        "desired-engine": engine,
                        "technical-environment": technical,
                        "additional-context": context,
                    }
                )
        except KeyboardInterrupt:
            created = [
                run["run-id"]
                for run in self.runtime.run_store.list()
                if run["run-id"] not in known_run_ids
            ]
            if created:
                self.current_run_id = created[-1]
            raise
        run_id = contract["run-id"]
        self.current_run_id = run_id
        self._decision_loop(run_id, actor, contract)

    def _resolve_blocking(
        self, run_id: str, actor: str, contract: dict[str, Any]
    ) -> dict[str, Any]:
        return contract

    @staticmethod
    def _lines(title: str, values: list[Any]) -> list[str]:
        lines = [title]
        if not values:
            return [title, "  (inga)"]
        for value in values:
            if isinstance(value, dict):
                lines.append("  - " + "; ".join(f"{key}: {item}" for key, item in value.items()))
            else:
                lines.append(f"  - {value}")
        return lines

    def render_contract(self, contract: dict[str, Any]) -> str:
        payload = contract["payload"]
        run = self.runtime.run_store.get(contract["run-id"])
        selected_defaults = [
            item
            for item in payload["reversible_defaults"]
            if item.get("selection_status") == "AUTO_SELECTED"
        ]
        questions = blocking_questions(payload)
        lines = [
            "",
            f"FÖRSTÅELSE — {run['project-name']}",
            f"REVISION {contract['revision-number']}",
            f"ID: {contract['contract-revision-id']}",
            f"Hash: {contract['contract-hash']}",
            "",
            f"JAG FÖRSTÅR ATT DU VILL:\n  {payload['goal']}",
        ]
        lines.extend(self._lines("DETTA SKA BYGGAS:", payload["scope"]))
        lines.extend(self._lines("DETTA SKA INTE GÖRAS:", payload["out_of_scope"]))
        lines.extend(self._lines("TEKNISKA STANDARDVAL:", selected_defaults))
        lines.extend(self._lines("RESULTATET ÄR GODKÄNT NÄR:", payload["acceptance_criteria"]))
        lines.extend(self._lines("SÄKERHET / BEGRÄNSNINGAR:", payload["risks"]))
        lines.extend(self._lines("FRÅGOR SOM VERKLIGEN KRÄVER DITT BESLUT:", questions))
        lines.extend(self._lines("FRAMTIDA SYSTEMGATES:", payload["future_system_gates"]))
        lines.append(f"EXAKT NY PROJEKTROT:\n  {payload['workspace_root']}")
        lines.extend(
            [
                "",
                "Experimental approval — formal owner signing not yet implemented.",
                "",
                "[1] GODKÄNN OCH KÖR",
                "[2] ÄNDRA",
                "[3] AVVISA",
                "[0] Avbryt",
            ]
        )
        return "\n".join(lines)

    def _decision_loop(
        self, run_id: str, actor: str, contract: dict[str, Any], *, allow_back: bool = False
    ) -> None:
        while True:
            self.output(self.render_contract(contract))
            if self.runtime.settings.load().get("autonomous-execution") is True:
                self.output(
                    "GODKÄNN OCH KÖR omfattar: bootstrap-paketet och därefter autonom "
                    "exekvering (plan, bygge, test, repair, oberoende review) i exakt "
                    "den visade projektroten. Push, deploy, externa konton och "
                    "CAD/CAM-write förblir spärrade."
                )
            if allow_back:
                self.output("[B] Tillbaka")
            choice = self.input("Val: ").strip()
            if allow_back and choice.lower() == "b":
                return
            if choice == "1":
                if blocking_questions(contract["payload"]):
                    self.output("Alla verkligt blockerande frågor måste lösas via ÄNDRA före godkännande.")
                    continue
                self.runtime.approve_and_run(run_id, actor)
                self._execute_approved(run_id)
                return
            if choice == "2":
                change = self._ask_multiline("Vad vill du ändra?")
                if not change:
                    self.output("Ändringstext krävs.")
                    continue
                with self._progress("UNDERSTANDING", run_id):
                    contract = self.runtime.request_change(run_id, actor, change)
                continue
            if choice == "3":
                self.runtime.reject_contract(run_id, actor)
                self.output("Revisionen avvisades. Ingen execution har skett.")
                return
            if choice == "0":
                self.runtime.cancel_run(run_id, actor)
                self.output("Run avslutades säkert med CANCELLED.")
                return
            self.output("Ogiltigt val.")

    def _execute_approved(self, run_id: str, *, allow_owned_resume: bool = False) -> None:
        run = self.runtime.run_store.get(run_id)
        target = run["project-workspace"]
        with self._progress("WORKING", run_id):
            result = self.runtime.execute_confirmed(
                run_id, allow_owned_resume=allow_owned_resume
            )
        receipt = result["receipt"]
        self.output(f"\nResultat: {receipt['verification-result']}")
        self.output(f"Receipt: {receipt['receipt-id']}")
        self.output(f"Projektstartpaket: {Path(target) / 'KIM-BOOTSTRAP'}")
        if self.runtime.settings.load()["auto-open-result"]:
            try:
                os.startfile(str(Path(target) / "KIM-BOOTSTRAP"))  # type: ignore[attr-defined]
            except OSError as exc:
                self.output(f"Kunde inte öppna resultatet automatiskt: {exc}")
        if (
            receipt["verification-result"] == "PASS"
            and self.runtime.settings.load().get("autonomous-execution") is True
        ):
            self._autonomous_takeover(run_id)

    def _autonomous_takeover(self, bootstrap_run_id: str) -> None:
        """KIM OS continues from the approved bootstrap into autonomous execution."""

        from .engines.claude import ClaudeAdapter
        from .engines.codex import CodexAdapter
        from .engines.grok import GrokAdapter
        from .execution import ExecutionRuntime

        adapters = {}
        for engine_id, factory in (
            ("claude", ClaudeAdapter),
            ("codex", CodexAdapter),
            ("grok", GrokAdapter),
        ):
            adapter = factory(self.runtime.paths, self.runtime.repo_root)
            if adapter.detect().status == "AVAILABLE":
                adapters[engine_id] = adapter
        if not adapters:
            self.output(
                "Autonom exekvering: ingen riktig engine tillgänglig. "
                "Bootstrap-paketet är klart; kör exekvering senare."
            )
            return
        execution = ExecutionRuntime(paths=self.runtime.paths, adapters=adapters)
        execution.progress_observer = lambda update: None
        self.output("\nKIM OS tar över: planerar och exekverar autonomt …")
        run = execution.create_execution_run(
            bootstrap_runtime=self.runtime,
            bootstrap_run_id=bootstrap_run_id,
            actor_label=os.environ.get("USERNAME", "local-owner"),
        )
        with self._progress("WORKING", run["run-id"]):
            execution.plan(run["run-id"])
            outcome = execution.execute(run["run-id"])
        final = outcome["run"]
        self.output(f"\nAutonom exekvering: {final['current-state']}")
        self.output(f"Nästa steg: {final['next-action']}")
        if final.get("report-path"):
            self.output(f"Rapport: {final['report-path']}")

    def _confirm_and_execute(self, run_id: str, actor: str) -> None:
        run = self.runtime.run_store.get(run_id)
        target = run["project-workspace"]
        git_init = self.input("Git-init? [j/N]: ").strip().lower() in {"j", "ja", "y", "yes"}
        self.output("\nEXPERIMENTELL WORKSPACE WRITE")
        self.output(f"Projektrot: {target}")
        self.output(f"Write set: {ProjectBootstrapSkillName.value()}")
        self.output(f"Git init: {'JA' if git_init else 'NEJ'}")
        self.output("Remote: NEJ | Push: NEJ")
        self.output("Experimental approval — not cryptographically owner-signed")
        confirm = self.input("Skriv JA för att bekräfta exakt write proposal, annars lämnas run väntande: ").strip()
        if confirm != "JA":
            self.output("Ingen workspace-write utfördes. Run är kvar för senare beslut/resume.")
            return
        self.runtime.confirm_workspace(run_id, actor, git_init=git_init)
        with self._progress("WORKING", run_id):
            result = self.runtime.execute_confirmed(run_id)
        receipt = result["receipt"]
        self.output(f"\nResultat: {receipt['verification-result']}")
        self.output(f"Receipt: {receipt['receipt-id']}")
        self.output(f"Projektstartpaket: {Path(target) / 'KIM-BOOTSTRAP'}")
        if self.runtime.settings.load()["auto-open-result"]:
            try:
                os.startfile(str(Path(target) / "KIM-BOOTSTRAP"))  # type: ignore[attr-defined]
            except OSError as exc:
                self.output(f"Kunde inte öppna resultatet automatiskt: {exc}")

    def show_active_runs(self) -> None:
        records = self.runtime.active_runs()
        if not records:
            self.output("Inga aktiva körningar.")
            return
        self.output("AKTIVA KÖRNINGAR")
        for index, run in enumerate(records, start=1):
            self.output(
                f"[{index}] {run['project-name']} — {run['run-id']} — {run['current-state']} — "
                f"NEXT ACTION: {run['next-action']}"
            )
        choice = self.input("Välj run (tomt = tillbaka): ").strip()
        if not choice:
            return
        try:
            run = records[int(choice) - 1]
        except (ValueError, IndexError):
            self.output("Ogiltigt val.")
            return
        self.current_run_id = run["run-id"]
        while True:
            self.output("\nAKTIV KÖRNING")
            self.output(f"Project: {run['project-name']}")
            self.output(f"State: {run['current-state']}")
            self.output(f"Next action: {run['next-action']}")
            self.output(f"Last event: {run['last-event']}")
            self.output("\n[1] Fortsätt\n[2] Visa detaljer\n[0] Tillbaka")
            action = self.input("Val: ").strip()
            if action == "1":
                self._continue_active_run(run["run-id"])
                return
            if action == "2":
                self._show_run_details(run)
            elif action == "0":
                return
            else:
                self.output("Ogiltigt val.")

    def _show_run_details(self, run: dict[str, Any]) -> None:
        for key in (
            "run-id",
            "intent-id",
            "skill-id",
            "project-workspace",
            "current-state",
            "contract-revision-id",
            "last-event",
            "next-action",
            "event-chain-head",
        ):
            self.output(f"{key}: {run.get(key)}")

    def _continue_active_run(self, run_id: str) -> None:
        classification = self.runtime.classify_dispatch(run_id)
        self.output(f"Continue type: {classification['dispatch-type']}")
        if classification["dispatch-type"] == CONTINUE_CURRENT_STATE:
            with self._progress("WORKING", run_id):
                outcome = self.runtime.continue_current_state(run_id)
            run = outcome["run"]
            if run["current-state"] == "APPROVED":
                self._execute_approved(run_id)
                return
            intent = self.runtime.run_store.get_intent(run_id)
            actor = intent["content"].get("actor-label", os.environ.get("USERNAME", "local-owner"))
            self._decision_loop(run_id, actor, outcome["contract"], allow_back=True)
            return
        if classification["dispatch-type"] in {RESUME_PRE_EXECUTION_UNBLOCK, RESUME_CHECKPOINT}:
            self.resume(run_id)
            return
        self.output(f"Körningen kan inte fortsättas: {classification['reason']}")

    def show_pending_decisions(self) -> None:
        pending = self.runtime.pending_decisions()
        if not pending:
            self.output("Inga väntande beslut.")
            return
        for index, item in enumerate(pending, start=1):
            run = item["run"]
            self.output(f"[{index}] {item['type']} — {run['run-id']} — {run['project-name']}")
        choice = self.input("Öppna post (tomt = tillbaka): ").strip()
        if not choice:
            return
        try:
            selected = pending[int(choice) - 1]
        except (ValueError, IndexError):
            self.output("Ogiltigt val.")
            return
        run = selected["run"]
        actor = self._ask_optional("Actor label", os.environ.get("USERNAME", "local-owner"))
        if selected["type"] == "UNDERSTANDING_APPROVAL":
            contract = self.runtime.run_store.get_contract(run["run-id"], run["contract-revision-id"])
            self._decision_loop(run["run-id"], actor, contract, allow_back=True)
        else:
            self._workspace_decision_loop(run["run-id"], actor)

    def _workspace_decision_loop(self, run_id: str, actor: str) -> None:
        run = self.runtime.run_store.get(run_id)
        self.output("\nVÄNTANDE EXPERIMENTELL WORKSPACE-ACTION")
        self.output(f"Projektrot: {run['project-workspace']}")
        self.output("Experimental approval — not cryptographically owner-signed")
        self.output("[1] Godkänn\n[2] Ändra\n[3] Avvisa\n[0] Avbryt\n[B] Tillbaka")
        choice = self.input("Val: ").strip().lower()
        if choice == "1":
            self._confirm_and_execute(run_id, actor)
        elif choice == "2":
            workspace = self.input("Ny exakt project workspace: ").strip()
            if not workspace:
                self.output("Ingen ändring registrerades.")
                return
            contract = self.runtime.change_workspace_proposal(run_id, actor, workspace)
            contract = self._resolve_blocking(run_id, actor, contract)
            self._decision_loop(run_id, actor, contract, allow_back=True)
        elif choice == "3":
            self.runtime.reject_workspace_proposal(run_id, actor)
            self.output("Workspace-proposal avvisades. Ingen write utfördes.")
        elif choice == "0":
            self.runtime.cancel_run(run_id, actor, "Workspace action cancelled")
            self.output("Run avslutades säkert med CANCELLED.")
        elif choice != "b":
            self.output("Ogiltigt val.")

    def show_receipts(self) -> None:
        receipts = self.runtime.receipts()
        if not receipts:
            self.output("Inga körningskvitton.")
            return
        for index, receipt in enumerate(receipts, start=1):
            self.output(f"[{index}] {receipt['run-id']} — {receipt['verification-result']} — {receipt['issued-at']}")
        choice = self.input("Visa kvitto (tomt = tillbaka): ").strip()
        if not choice:
            return
        try:
            receipt = receipts[int(choice) - 1]
        except (ValueError, IndexError):
            self.output("Ogiltigt val.")
            return
        self.output(self.render_receipt(receipt))

    @staticmethod
    def render_receipt(receipt: dict[str, Any]) -> str:
        artifacts = "\n".join(
            f"  - {item['relative-path']} {item['sha256']}" for item in receipt["artifact-hashes"]
        )
        criteria = "\n".join(
            f"  - {item['criterion-id']}: {item['result']}" for item in receipt["criterion-results"]
        )
        verification_target = receipt.get("verification-target", "LEGACY_UNSPECIFIED")
        bootstrap_result = receipt.get("bootstrap-result", receipt["verification-result"])
        project_status = receipt.get("project-implementation-status", "LEGACY_UNSPECIFIED")
        project_criteria_status = receipt.get(
            "project-acceptance-criteria-status", "LEGACY_UNSPECIFIED"
        )
        owner_result_acceptance = receipt.get(
            "owner-result-acceptance", "LEGACY_UNSPECIFIED"
        )
        independence = receipt.get("verifier", {}).get("independence-level", "UNKNOWN")
        return f"""KÖRNINGSKVITTO
Run: {receipt['run-id']}
Skill: {receipt['skill-id']}
Skill version: {receipt['skill-version']}
Intent: {receipt['intent-id']}
Contract revision: {receipt['contract-revision-id']}
Experimental approval: {receipt.get('experimental-approval-action-id', 'LEGACY_UNSPECIFIED')}
Execution envelope: {receipt.get('execution-envelope-id', 'LEGACY_UNSPECIFIED')}
Execution envelope hash: {receipt.get('execution-envelope-record-hash', 'LEGACY_UNSPECIFIED')}
Executor: {receipt['executor']}
Verifier: {receipt['verifier']}
Result: {receipt['verification-result']}
Verification target: {verification_target}
Bootstrap result: {bootstrap_result}
Project implementation status: {project_status}
Project acceptance criteria: {project_criteria_status}
Owner result acceptance: {owner_result_acceptance}
Verification independence: {independence}
Artifacts:
{artifacts}
Criteria:
{criteria}
Checkpoint: {receipt['checkpoint-id']}
Bootstrap manifest hash: {receipt.get('bootstrap-manifest-hash', 'LEGACY_UNSPECIFIED')}
Event-chain head: {receipt['event-chain-head']}
Start: {receipt['start']}
End: {receipt['end']}
Mode: EXPERIMENTAL
Formal owner signing: NOT IMPLEMENTED
Persistent governing memory: DISABLED"""

    def show_settings(self) -> None:
        settings = self.runtime.settings.load()
        self.output("INSTÄLLNINGAR — endast ofarliga execution preferences")
        for key in ("default-engine", "default-project-root", "verbosity", "auto-open-result"):
            self.output(f"{key}: {settings[key]}")
        self.output("\nMotorstatus:")
        for engine in self.runtime.engines.statuses():
            self.output(
                f"{engine['display-name']}: {engine['status']} ({engine['implementation-status']})"
            )
        self.output("\n[1] Standard projektrot\n[2] Verbosity\n[3] Auto-open result\n[0] Tillbaka")
        choice = self.input("Val: ").strip()
        if choice == "1":
            value = self.input("Ny standard projektrot: ").strip()
            if value:
                self.runtime.settings.update({"default-project-root": value})
        elif choice == "2":
            value = self.input("quiet/normal/verbose: ").strip()
            if value:
                self.runtime.settings.update({"verbosity": value})
        elif choice == "3":
            value = self.input("Auto-open [j/N]: ").strip().lower() in {"j", "ja", "y", "yes"}
            self.runtime.settings.update({"auto-open-result": value})

    def resume(self, run_id: str) -> None:
        self.current_run_id = run_id
        classification = self.runtime.classify_resume(run_id)
        self.output(f"Resume type: {classification['resume-type']}")
        self.output(f"Previous state: {classification['previous-state']}")
        if classification.get("blocked-phase"):
            self.output(f"Blocked phase: {classification['blocked-phase']}")
        self.output(f"Reason: {classification['reason']}")
        if classification["resume-type"] == RESUME_NOT_RESUMABLE:
            self.output("Blocker status: NOT_RESUMABLE")
            self.runtime.resume_run(run_id)
            return
        try:
            outcome = self.runtime.resume_run(run_id)
        except (KimOSError, OSError, ValueError):
            status = "ACTIVE" if classification["resume-type"] == RESUME_PRE_EXECUTION_UNBLOCK else "REFUSED"
            self.output(f"Blocker status: {status}")
            raise
        self.output(f"Blocker status: {outcome['blocker-status']}")

        if classification["resume-type"] == RESUME_PRE_EXECUTION_UNBLOCK:
            contract = outcome.get("contract")
            if contract is None:
                self.output(f"Run återgick säkert till {outcome['run']['current-state']}.")
                return
            if blocking_questions(contract["payload"]):
                self.output(self.render_contract(contract))
                self.output(
                    "Understanding contract producerades. Avgörande frågor kräver separat explicit input; "
                    "ingen approval eller workspace-write genomfördes."
                )
                return
            intent = self.runtime.run_store.get_intent(run_id)
            actor = intent.get("content", {}).get(
                "actor-label", os.environ.get("USERNAME", "local-owner")
            )
            self._decision_loop(run_id, actor, contract, allow_back=True)
            return

        if classification["resume-type"] == RESUME_CHECKPOINT:
            resumed = outcome["run"]
            self.output(f"Checkpoint verifierat. Run återupptagen till {resumed['current-state']}.")
            self._execute_approved(run_id, allow_owned_resume=True)


class ProjectBootstrapSkillName:
    @staticmethod
    def value() -> str:
        return "KIM-BOOTSTRAP/ (initialt ofarligt dokumentpaket)"
