"""Nytt projekt: naturlig beskrivning in, UNDERSTANDING med live-aktivitet."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from .. import texts
from ..widgets import Card, StatusChip, hbox, vbox


class NewProjectView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._busy = False
        self._started_at: float | None = None

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        outer = vbox(self, margin=0, spacing=0)
        outer.addWidget(scroll)
        scroll.setWidget(inner)
        box = vbox(inner, margin=24, spacing=12)

        purpose_label = QLabel("VAD VILL DU SKAPA?")
        purpose_label.setObjectName("Dim")
        box.addWidget(purpose_label)
        self.purpose = QPlainTextEdit()
        self.purpose.setPlaceholderText(
            "Beskriv fritt vad du vill ha. Stycken, tomrader, punktlistor och "
            "inklistrad text fungerar. Ingen KLAR-rad behövs."
        )
        self.purpose.setMinimumHeight(180)
        box.addWidget(self.purpose)

        where_label = QLabel("VAR SKA PROJEKTET LIGGA?")
        where_label.setObjectName("Dim")
        box.addWidget(where_label)
        where_row = hbox(spacing=8)
        self.workspace = QLineEdit()
        self.workspace.setPlaceholderText("Välj en mapp för det nya projektet …")
        browse = QPushButton("Bläddra …")
        browse.clicked.connect(self._browse)
        where_row.addWidget(self.workspace, 1)
        where_row.addWidget(browse)
        box.addLayout(where_row)

        constraints_label = QLabel("KÄNDA BEGRÄNSNINGAR (valfritt)")
        constraints_label.setObjectName("Dim")
        box.addWidget(constraints_label)
        self.constraints = QPlainTextEdit()
        self.constraints.setMinimumHeight(90)
        self.constraints.setPlaceholderText("T.ex. budget, teknik som ska undvikas, krav …")
        box.addWidget(self.constraints)

        self.analyze = QPushButton("ANALYSERA PROJEKT")
        self.analyze.setObjectName("Primary")
        self.analyze.clicked.connect(self._start)
        box.addWidget(self.analyze)

        self.activity = Card()
        self.activity.setVisible(False)
        activity_head = hbox()
        self.activity_title = QLabel("Analyserar projektet …")
        self.activity_title.setObjectName("H2")
        self.activity_chip = StatusChip("AI ARBETAR", "working", app.palette_map)
        activity_head.addWidget(self.activity_title)
        activity_head.addStretch(1)
        activity_head.addWidget(self.activity_chip)
        self.activity.box.addLayout(activity_head)
        self.activity_engine = QLabel("")
        self.activity_engine.setObjectName("Dim")
        self.activity_phase = QLabel("Aktuell fas: UNDERSTANDING")
        self.activity_elapsed = QLabel("Tid: 00:00:00")
        self.activity_last = QLabel("")
        self.activity_last.setWordWrap(True)
        for label in (
            self.activity_engine,
            self.activity_phase,
            self.activity_elapsed,
            self.activity_last,
        ):
            self.activity.box.addWidget(label)
        box.addWidget(self.activity)
        box.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    def _browse(self) -> None:
        settings = self.app.services.load_settings()
        start_dir = self.workspace.text().strip() or settings["default-project-root"]
        chosen = QFileDialog.getExistingDirectory(self, "Välj projektmapp", start_dir)
        if chosen:
            self.workspace.setText(chosen)

    def _tick(self) -> None:
        if self._started_at is None:
            return
        seconds = int(time.monotonic() - self._started_at)
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        self.activity_elapsed.setText(f"Tid: {hours:02d}:{minutes:02d}:{secs:02d}")

    def _progress(self, update: dict) -> None:
        phase = update.get("phase")
        if phase:
            self.activity_phase.setText(f"Aktuell fas: {phase}")
        engine = update.get("engine")
        if engine:
            name = texts.ENGINE_NAMES.get(str(engine), str(engine))
            self.activity_engine.setText(f"{name}: WORKING")
        context = update.get("context-id")
        if context:
            self.activity_last.setText(f"Senaste aktivitet: context {context}")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.analyze.setEnabled(not busy)
        self.activity.setVisible(busy)
        if busy:
            self._started_at = time.monotonic()
            self.activity_chip.set_palette(self.app.palette_map)
            self.activity_chip.set_status("AI ARBETAR", "working")
            self._timer.start()
        else:
            self._timer.stop()
            self._started_at = None

    @property
    def busy(self) -> bool:
        return self._busy

    def _start(self) -> None:
        purpose = self.purpose.toPlainText()
        workspace = self.workspace.text().strip()
        constraints = self.constraints.toPlainText()
        if not purpose.strip():
            self.app.show_error(
                "Beskrivning saknas", "Beskriv först vad du vill skapa."
            )
            return
        if not workspace:
            self.app.show_error(
                "Mapp saknas", "Välj var projektet ska ligga."
            )
            return
        services = self.app.services

        # Non-empty folders are real projects: offer continue-on-existing
        # instead of refusing after the fact.
        existing_project = False
        kind = services.classify_workspace(workspace)
        if kind == "KIM_PROJECT":
            self.app.show_error(
                "Redan ett KIM OS-projekt",
                "Mappen innehåller redan KIM-BOOTSTRAP och hanteras under "
                "Projekt. Öppna projektet där för att fortsätta eller begära "
                "ändringar.",
            )
            self.app.show_project(str(Path(workspace).resolve(strict=False)))
            return
        if kind == "EXISTING":
            if not self.app.confirm(
                "Fortsätta på existerande projekt?",
                "Mappen innehåller redan filer.\n\n"
                "KIM OS analyserar det befintliga innehållet och lägger bara "
                "till dokumentmappen KIM-BOOTSTRAP. Befintliga filer ändras "
                "först efter ditt GODKÄNN OCH KÖR, och bara inom projektroten.\n\n"
                "Fortsätta på det existerande projektet?",
            ):
                return
            existing_project = True

        actor = services.actor_label()
        self._set_busy(True)
        self.activity_engine.setText("")
        self.activity_last.setText(
            "Läser in det existerande projektet och startar UNDERSTANDING …"
            if existing_project
            else "Skapar immutable intent och startar separat UNDERSTANDING-context …"
        )
        self.app.invoker.run(
            lambda emit: services.start_understanding(
                purpose=purpose,
                workspace=workspace,
                constraints_text=constraints,
                actor=actor,
                existing_project=existing_project,
                progress=emit,
            ),
            on_done=self._done,
            on_error=self._failed,
            on_progress=self._progress,
            pass_progress=True,
        )

    def _done(self, contract: dict) -> None:
        self._set_busy(False)
        self.purpose.clear()
        self.constraints.clear()
        run_id = contract.get("run-id")
        if run_id:
            self.app.toast("Förståelsekontrakt klart.")
            self.app.show_contract(run_id)

    def _failed(self, message: str, technical: str) -> None:
        self._set_busy(False)
        self.app.show_error(
            "Analysen kunde inte slutföras",
            f"{message}\n\nIngenting har godkänts eller byggts. "
            "Du kan försöka igen, eller hitta körningen under Väntande beslut om den skapades.",
            technical,
        )
