"""Small Swedish terminal UI. It forwards actions but owns no authority."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from .contracts import blocking_questions
from .core import (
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
    ) -> None:
        self.runtime = runtime
        self.input = input_fn
        self.output = output_fn

    @staticmethod
    def render_menu() -> str:
        return MENU

    def run(self) -> int:
        while True:
            self.output("\n" + MENU)
            choice = self.input("\nVal: ").strip()
            try:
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

    def _ask_optional(self, prompt: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        value = self.input(f"{prompt}{suffix}: ").strip()
        return value or default

    def start_project(self) -> None:
        settings = self.runtime.settings.load()
        purpose = self.input("Vad vill du skapa? ").strip()
        default_path = str(Path(settings["default-project-root"]) / "nytt-projekt")
        workspace = self._ask_optional("Var ska projektet ligga?", default_path)
        constraints_text = self.input("Kända begränsningar? ").strip()
        actor = self._ask_optional("Actor label", os.environ.get("USERNAME", "local-owner"))
        project_name = self._ask_optional("Projektnamn", Path(workspace).name)
        risk = self._ask_optional("Risknivå", "STANDARD").upper()
        engine = self._ask_optional("Önskad motor", settings["default-engine"])
        technical = self._ask_optional("Teknisk miljö", "Inte angiven")
        context = self._ask_optional("Ytterligare kontext", "")
        constraints = [item.strip() for item in constraints_text.split(";") if item.strip()]
        self.output("\nSkapar immutable intent och startar separat UNDERSTANDING-context …")
        contract = self.runtime.create_project_run(
            {
                "project-purpose": purpose,
                "requested-workspace": workspace,
                "constraints": constraints,
                "actor-label": actor,
                "project-name": project_name,
                "risk-level": risk,
                "desired-engine": engine,
                "technical-environment": technical,
                "additional-context": context,
            }
        )
        run_id = contract["run-id"]
        contract = self._resolve_blocking(run_id, actor, contract)
        self._decision_loop(run_id, actor, contract)

    def _resolve_blocking(
        self, run_id: str, actor: str, contract: dict[str, Any]
    ) -> dict[str, Any]:
        attempts = 0
        while blocking_questions(contract["payload"]):
            attempts += 1
            if attempts > 3:
                raise ValueError("Avgörande frågor förblev blockerande efter tre revisioner")
            self.output(self.render_contract(contract))
            answers: dict[str, str] = {}
            for question in blocking_questions(contract["payload"]):
                answer = self.input(f"Svar på {question['question_id']}: {question['question']}\n> ").strip()
                if not answer:
                    raise ValueError("En blockerande fråga kräver ett explicit svar")
                answers[question["question_id"]] = answer
            contract = self.runtime.answer_decisive_questions(run_id, actor, answers)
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
        lines = [
            "",
            f"FÖRSTÅELSEKONTRAKT — REVISION {contract['revision-number']}",
            f"ID: {contract['contract-revision-id']}",
            f"Hash: {contract['contract-hash']}",
            "",
            f"Mål\n  {payload['goal']}",
        ]
        lines.extend(self._lines("Verifierade fakta", payload["verified_facts"]))
        lines.extend(self._lines("Antaganden", payload["assumptions"]))
        lines.extend(self._lines("Avgörande frågor", payload["decisive_questions"]))
        lines.extend(self._lines("Reversibla standardval", payload["reversible_defaults"]))
        lines.extend(self._lines("Scope", payload["scope"]))
        lines.extend(self._lines("Out of scope", payload["out_of_scope"]))
        lines.extend(self._lines("Risker", payload["risks"]))
        lines.extend(self._lines("Föreslagen projektstruktur", payload["project_structure"]))
        lines.extend(self._lines("Acceptanskriterier", payload["acceptance_criteria"]))
        lines.extend(self._lines("Verifieringsplan", payload["verification_plan"]))
        lines.extend(
            [
                "",
                "Experimental approval — not cryptographically owner-signed",
                "",
                "[1] Godkänn",
                "[2] Ändra",
                "[3] Avvisa",
                "[0] Avbryt",
            ]
        )
        return "\n".join(lines)

    def _decision_loop(
        self, run_id: str, actor: str, contract: dict[str, Any], *, allow_back: bool = False
    ) -> None:
        while True:
            self.output(self.render_contract(contract))
            if allow_back:
                self.output("[B] Tillbaka")
            choice = self.input("Val: ").strip()
            if allow_back and choice.lower() == "b":
                return
            if choice == "1":
                self.runtime.approve_contract(run_id, actor)
                self._confirm_and_execute(run_id, actor)
                return
            if choice == "2":
                change = self.input("Beskriv exakt ändring: ").strip()
                if not change:
                    self.output("Ändringstext krävs.")
                    continue
                contract = self.runtime.request_change(run_id, actor, change)
                contract = self._resolve_blocking(run_id, actor, contract)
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
        self.output("RUN-ID | PROJECT | SKILL | STATE | ENGINE | LAST EVENT | NEXT ACTION")
        for run in records:
            self.output(
                " | ".join(
                    str(run.get(key, ""))
                    for key in (
                        "run-id",
                        "project-name",
                        "skill-id",
                        "current-state",
                        "engine",
                        "last-event",
                        "next-action",
                    )
                )
            )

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
        return f"""KÖRNINGSKVITTO
Run: {receipt['run-id']}
Skill: {receipt['skill-id']}
Skill version: {receipt['skill-version']}
Intent: {receipt['intent-id']}
Contract revision: {receipt['contract-revision-id']}
Executor: {receipt['executor']}
Verifier: {receipt['verifier']}
Result: {receipt['verification-result']}
Artifacts:
{artifacts}
Criteria:
{criteria}
Checkpoint: {receipt['checkpoint-id']}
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
        run = self.runtime.run_store.get(run_id)
        if run["current-state"] == "AWAITING_OWNER_APPROVAL":
            actor = self._ask_optional("Actor label", os.environ.get("USERNAME", "local-owner"))
            contract = self.runtime.run_store.get_contract(run_id, run["contract-revision-id"])
            self._decision_loop(run_id, actor, contract)
            return
        if run["current-state"] == "APPROVED":
            actor = self._ask_optional("Actor label", os.environ.get("USERNAME", "local-owner"))
            if run.get("workspace-confirmation-action-id"):
                result = self.runtime.execute_confirmed(run_id)
                self.output(f"Resultat: {result['receipt']['verification-result']}")
            else:
                self._confirm_and_execute(run_id, actor)
            return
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
            result = self.runtime.execute_confirmed(run_id, allow_owned_resume=True)
            self.output(f"Resultat: {result['receipt']['verification-result']}")


class ProjectBootstrapSkillName:
    @staticmethod
    def value() -> str:
        return "KIM-BOOTSTRAP/ (initialt ofarligt dokumentpaket)"
