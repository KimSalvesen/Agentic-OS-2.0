"""Översikt: systemstatus, kort, agenter och aktuell autonom körning."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QWidget

from .. import texts
from ..viewmodels import SnapshotVM
from ..widgets import AgentPanel, Card, StatCard, StatusChip, hbox, selectable, vbox


class OverviewView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        outer = vbox(self, margin=24, spacing=14)

        title = QLabel(texts.APP_TITLE)
        title.setObjectName("H1")
        self.status_chip = StatusChip("", "idle", app.palette_map)
        head = hbox()
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.status_chip)
        outer.addLayout(head)

        cards = hbox(spacing=12)
        self.card_projects = StatCard("AKTIVA PROJEKT")
        self.card_runs = StatCard("AKTIVA KÖRNINGAR")
        self.card_decisions = StatCard("VÄNTANDE BESLUT")
        self.card_results = StatCard("RESULTAT SOM VÄNTAR PÅ TEST")
        self.card_projects.clicked.connect(lambda: app.navigate("projects"))
        self.card_runs.clicked.connect(lambda: app.navigate("runs"))
        self.card_decisions.clicked.connect(lambda: app.navigate("decisions"))
        self.card_results.clicked.connect(lambda: app.navigate("results"))
        for card in (
            self.card_projects,
            self.card_runs,
            self.card_decisions,
            self.card_results,
        ):
            cards.addWidget(card)
        outer.addLayout(cards)

        body = hbox(spacing=12)
        self.current_card = Card(clickable=True)
        self.current_title = QLabel("Ingen autonom körning pågår")
        self.current_title.setObjectName("H2")
        self.current_state = StatusChip("", "idle", app.palette_map)
        current_head = hbox()
        current_head.addWidget(self.current_title)
        current_head.addStretch(1)
        current_head.addWidget(self.current_state)
        self.current_card.box.addLayout(current_head)
        self.current_progress = QLabel("")
        self.current_progress.setObjectName("Dim")
        self.current_elapsed = QLabel("")
        self.current_elapsed.setObjectName("Dim")
        self.current_last_event = QLabel("")
        self.current_last_event.setWordWrap(True)
        selectable(self.current_last_event)
        self.current_card.box.addWidget(self.current_progress)
        self.current_card.box.addWidget(self.current_elapsed)
        self.current_card.box.addWidget(self.current_last_event)
        self.current_card.clicked.connect(self._open_current)
        self._current_run_id: str | None = None

        self.agent_panel = AgentPanel()
        body.addWidget(self.current_card, 3)
        body.addWidget(self.agent_panel, 2)
        outer.addLayout(body)
        outer.addStretch(1)

    def _open_current(self) -> None:
        if self._current_run_id:
            self.app.show_run(self._current_run_id)

    def refresh(self, snapshot: SnapshotVM) -> None:
        palette = self.app.palette_map
        self.status_chip.set_palette(palette)
        self.status_chip.set_status(snapshot.system_status_label, snapshot.system_tone)
        self.card_projects.set_value(snapshot.active_project_count)
        self.card_runs.set_value(len(snapshot.active_runs))
        self.card_decisions.set_value(len(snapshot.decisions))
        self.card_results.set_value(len(snapshot.results_waiting))

        current = snapshot.current_execution
        self.current_state.set_palette(palette)
        if current is None:
            self._current_run_id = None
            self.current_title.setText("Ingen autonom körning pågår")
            self.current_state.set_status("VILANDE", "idle")
            self.current_progress.setText("")
            self.current_elapsed.setText("")
            self.current_last_event.setText(
                "Starta ett nytt projekt eller öppna ett väntande beslut."
            )
        else:
            self._current_run_id = current.run_id
            self.current_title.setText(current.project_name)
            self.current_state.set_status(current.state_label, current.tone)
            progress = current.progress_text
            phase_label = texts.RUNNER_PHASE_LABELS.get(
                str(current.runner_phase), ""
            )
            phase = f"Fas: {phase_label}" if phase_label and current.runner_active else ""
            self.current_progress.setText(
                "  ·  ".join(part for part in (progress, phase) if part)
            )
            self.current_elapsed.setText(f"Tid: {current.elapsed}")
            self.current_last_event.setText(
                f"Senaste händelse: {current.last_event_label}"
            )
        working: dict[str, str] = {}
        if current is not None:
            for wp in current.work_packages:
                if wp.engine and wp.state in {"RUNNING", "TESTING", "REPAIRING", "REVIEWING"}:
                    working[wp.engine] = f"{wp.number} — {wp.state_label.lower()}"
            if current.planner_engine and current.state == "PLANNED":
                working.setdefault(current.planner_engine, "Planering klar")
        self.agent_panel.set_engines(
            self.app.services.engine_vms(working=working), palette
        )
