"""Command Center dogfood qualification (KIM-OS-GUI-Qualification-001).

Drives the REAL GUI offscreen against the default state root with REAL
engines: new project via the form -> UNDERSTANDING -> contract view ->
GODKÄNN OCH KÖR -> bootstrap -> detached autonomous execution. The GUI is
then closed mid-run to prove the run survives, canonical state is polled
without any GUI, and finally the GUI is reopened to render the result.

    python scripts/gui_qualification_driver.py

Screenshots and a JSONL progress log land in the directory given by
KIM_GUI_QUAL_OUT (default: alongside this script under ../qualification-out).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

OUT = Path(
    os.environ.get("KIM_GUI_QUAL_OUT", str(REPO.parent / "kim-gui-qualification-out"))
)
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "driver-log.jsonl"

WORKSPACE = Path(r"C:\Users\Admin\Documents\00_Projekt\KIM-OS-GUI-Qualification-001")

PURPOSE = """Skapa ett litet lokalt Python-kommandoradsverktyg 'unitconv' som konverterar mått.

Konverteringar som ska stödjas:
- mm till inch (mm-in)
- inch till mm (in-mm)
- Celsius till Fahrenheit (c-f)
- Fahrenheit till Celsius (f-c)

Krav:
- Körs helt offline med endast Python 3 standardbibliotek.
- Kommandorad: python -m unitconv <värde> <konvertering>
- Exempel: python -m unitconv 25.4 mm-in skriver 1.0
- Felaktig konvertering eller icke-numeriskt värde ger tydligt felmeddelande och exit-kod 2.
- pytest-tester som täcker alla fyra konverteringarna och felfallen.
- README.md med användningsexempel.
- Ingen GUI, inga externa beroenden, ingen nätverksåtkomst."""

CONSTRAINTS = "offline; endast Python standardbibliotek; ingen nätverksåtkomst"

# Ägarens (driverns) svar om KIM OS ställer verkligt blockerande frågor.
OWNER_ANSWER = (
    "Svar på blockerande fråga om testramverk: Välj alternativ A — använd "
    "Python-standardbibliotekets unittest med testfall som även är "
    "pytest-upptäckbara. Auktoritativt verifieringskommando: "
    "python -m unittest discover -s tests -v. Inga tredjepartsberoenden alls; "
    "kravet på 'pytest-tester' ersätts därmed av 'unittest-tester "
    "(pytest-kompatibla)'. Alla övriga krav är oförändrade."
)

RESUME_BOOTSTRAP = os.environ.get("KIM_GUI_QUAL_RESUME", "").strip() or None


def log(phase: str, **extra) -> None:
    record = {"at": time.strftime("%H:%M:%S"), "phase": phase, **extra}
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(record, flush=True)


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from kim_os.gui.app import MainWindow
    from kim_os.gui.services import CommandCenter

    if WORKSPACE.exists():
        log("FAIL", error=f"Workspace already exists: {WORKSPACE}")
        return 2

    app = QApplication([])

    def pump(seconds: float, predicate=None) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            app.processEvents()
            if predicate is not None and predicate():
                return True
            time.sleep(0.03)
        return predicate() if predicate is not None else True

    def shot(window, name: str) -> None:
        for _ in range(30):
            app.processEvents()
        window.grab().save(str(OUT / f"{name}.png"))
        log("SHOT", name=name)

    services = CommandCenter(REPO)
    services.ensure_gui_defaults()
    if services.load_settings().get("autonomous-execution") is not True:
        services.update_settings({"autonomous-execution": True})
    window = MainWindow(services)
    window.confirm = lambda *a, **k: True  # driver stands in for the owner's click
    errors: list = []
    window.show_error = lambda title, message, technical="": (
        errors.append((title, message)),
        log("GUI_ERROR", title=title, message=message),
    )
    window.show()
    if not pump(10, lambda: window.current_snapshot is not None):
        log("FAIL", error="snapshot never loaded")
        return 2
    shot(window, "q1-overview")

    def contract_rendered() -> bool:
        return bool(window.view_contract.tech_hash.value_label.text().strip("—"))

    if RESUME_BOOTSTRAP:
        bootstrap_run_id = RESUME_BOOTSTRAP
        log("RESUMING_BOOTSTRAP", run_id=bootstrap_run_id)
        window.show_contract(bootstrap_run_id)
        if not pump(30, contract_rendered):
            log("FAIL", error="resumed contract never rendered")
            return 2
    else:
        # ---- Nytt projekt via formuläret
        window.navigate("new-project")
        view = window.view_new_project
        view.purpose.setPlainText(PURPOSE)
        view.workspace.setText(str(WORKSPACE))
        view.constraints.setPlainText(CONSTRAINTS)
        log("UNDERSTANDING_STARTED", workspace=str(WORKSPACE))
        view.analyze.click()
        shot(window, "q2-understanding-live")
        if not pump(
            1500, lambda: window.stack.currentWidget() is window.view_contract
        ):
            log("FAIL", error=f"contract view never appeared; errors={errors}")
            return 2
        if not pump(30, contract_rendered):
            log("FAIL", error="contract never rendered")
            return 2
        bootstrap_run_id = window.view_contract.run_id
    log("CONTRACT_READY", run_id=bootstrap_run_id)
    shot(window, "q3-contract")

    # ---- Verkligt blockerande frågor besvaras som ägaren skulle: via
    # BEGÄR ÄNDRING-flödet, vilket ger en ny immutable revision.
    answer_rounds = 0
    while not window.view_contract.approve.isEnabled() and answer_rounds < 3:
        answer_rounds += 1
        contract_vm = services.latest_contract(bootstrap_run_id)
        log(
            "BLOCKING_QUESTIONS",
            round=answer_rounds,
            questions=[
                q.get("question_id", "?") for q in contract_vm.blocking_questions
            ],
        )
        result = services.request_contract_change(
            bootstrap_run_id, services.actor_label(), OWNER_ANSWER
        )
        new_revision = f"REVISION r{result.get('revision-number', '?')}"
        window.view_contract.load(bootstrap_run_id)
        if not pump(
            30, lambda: window.view_contract.revision_chip.text() == new_revision
        ):
            log("FAIL", error=f"revision {new_revision} never rendered")
            return 2
        shot(window, f"q3-contract-r{result.get('revision-number', '?')}")
    if not window.view_contract.approve.isEnabled():
        log("FAIL", error="approve still disabled after answering blocking questions")
        return 2

    # ---- GODKÄNN OCH KÖR -> bootstrap + detached autonomous execution
    log("APPROVE_CLICKED")
    window.view_contract.approve.click()

    def execution_run_id():
        for run in services.run_store.list():
            if (
                run.get("skill-id") == "project.execute.v1"
                and run.get("project-workspace") == str(WORKSPACE)
            ):
                return run["run-id"]
        return None

    if not pump(1200, lambda: execution_run_id() is not None):
        log("FAIL", error=f"execution run never created; errors={errors}")
        return 2
    run_id = execution_run_id()
    log("EXECUTION_RUN_CREATED", run_id=run_id)
    pump(5)
    shot(window, "q4-run-started")

    # Låt GUI:t visa live-progress en stund
    pump(45)
    shot(window, "q5-progress")

    # ---- Stäng GUI:t mitt under körningen — den ska överleva
    log("GUI_CLOSED_MID_RUN")
    window._timer.stop()
    window.close()
    del window
    app.processEvents()

    terminal_states = {
        "AWAITING_OWNER_RESULT_TEST",
        "BLOCKED",
        "CANCELLED",
        "FAILED",
        "COMPLETE",
    }
    deadline = time.time() + 60 * 60
    last_report = 0.0
    final_state = None
    while time.time() < deadline:
        raw = services.run_store.get(run_id)
        state = raw["current-state"]
        if time.time() - last_report > 30:
            wps = {k[-3:]: v["state"] for k, v in raw.get("work-packages", {}).items()}
            log("POLL", state=state, wps=wps)
            last_report = time.time()
        if state in terminal_states:
            final_state = state
            break
        time.sleep(5)
    log("EXECUTION_FINISHED", state=final_state)
    if final_state is None:
        log("FAIL", error="execution never reached a terminal/awaiting state")
        return 2

    # ---- Öppna GUI:t igen — state ska rekonstrueras från kanoniska stores
    services2 = CommandCenter(REPO)
    window2 = MainWindow(services2)
    window2.confirm = lambda *a, **k: False
    window2.show_error = lambda title, message, technical="": log(
        "GUI_ERROR", title=title, message=message
    )
    window2.show()
    if not pump(10, lambda: window2.current_snapshot is not None):
        log("FAIL", error="reopened snapshot never loaded")
        return 2
    shot(window2, "q6-reopened-overview")
    window2.show_run(run_id)
    pump(4)
    shot(window2, "q7-run-after-reopen")
    if final_state == "AWAITING_OWNER_RESULT_TEST":
        window2.navigate("results")
        pump(2)
        shot(window2, "q8-results-list")
        window2.show_result(run_id)
        pump(4)
        shot(window2, "q9-result-detail")
    window2._timer.stop()
    window2.close()

    raw = services2.run_store.get(run_id)
    log(
        "DONE",
        final_state=final_state,
        verification=raw.get("verification-status"),
        wps={k[-3:]: v["state"] for k, v in raw.get("work-packages", {}).items()},
        report=raw.get("report-path"),
    )
    return 0 if final_state == "AWAITING_OWNER_RESULT_TEST" else 1


if __name__ == "__main__":
    raise SystemExit(main())
