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
        outer.addWidget(title)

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
        from PySide6.QtWidgets import QProgressBar

        self.current_bar = QProgressBar()
        self.current_bar.setTextVisible(False)
        self.current_bar.setFixedHeight(10)
        self.current_bar.setVisible(False)
        self.current_card.box.addWidget(self.current_bar)
        self.current_progress = QLabel("")
        self.current_progress.setObjectName("Dim")
        self.current_wp = QLabel("")
        self.current_wp.setObjectName("WorkingTitle")
        self.current_wp.setWordWrap(True)
        selectable(self.current_wp)
        self.current_goal = QLabel("")
        self.current_goal.setObjectName("Dim")
        self.current_goal.setWordWrap(True)
        selectable(self.current_goal)
        self.current_next = QLabel("")
        self.current_next.setWordWrap(True)
        self.current_elapsed = QLabel("")
        self.current_elapsed.setObjectName("Dim")
        self.current_events_title = QLabel("SENASTE HÄNDELSER")
        self.current_events_title.setObjectName("Dim")
        self.current_events = QLabel("")
        self.current_events.setWordWrap(True)
        selectable(self.current_events)
        self.current_card.box.addWidget(self.current_progress)
        self.current_card.box.addWidget(self.current_wp)
        self.current_card.box.addWidget(self.current_goal)
        self.current_card.box.addWidget(self.current_next)
        self.current_card.box.addWidget(self.current_elapsed)
        self.current_card.box.addWidget(self.current_events_title)
        self.current_card.box.addWidget(self.current_events)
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
            self.current_bar.setVisible(False)
            self.current_progress.setText("")
            self.current_wp.setText("")
            self.current_goal.setText("")
            self.current_next.setText("")
            self.current_elapsed.setText("")
            self.current_events_title.setVisible(False)
            self.current_events.setText(
                "Starta ett nytt projekt eller öppna ett väntande beslut."
            )
        else:
            self._current_run_id = current.run_id
            self.current_title.setText(current.project_name)
            self.current_state.set_status(current.state_label, current.tone)
            if current.wp_total_active:
                self.current_bar.setVisible(True)
                self.current_bar.setMaximum(current.wp_total_active)
                self.current_bar.setValue(current.wp_verified)
            else:
                self.current_bar.setVisible(False)
            progress = current.progress_text
            phase_label = texts.RUNNER_PHASE_LABELS.get(
                str(current.runner_phase), ""
            )
            phase = f"Fas: {phase_label}" if phase_label and current.runner_active else ""
            self.current_progress.setText(
                "  ·  ".join(part for part in (progress, phase) if part)
            )
            active_wp = next(
                (
                    wp
                    for wp in current.work_packages
                    if wp.state in {"RUNNING", "TESTING", "REPAIRING", "REVIEWING"}
                ),
                None,
            )
            if active_wp is not None:
                self.current_wp.setText(
                    f"{active_wp.number} · {active_wp.state_label}"
                    + (f" ({active_wp.engine_name})" if active_wp.engine else "")
                )
                goal = active_wp.goal[:220] + ("…" if len(active_wp.goal) > 220 else "")
                self.current_goal.setText(goal)
            else:
                self.current_wp.setText("")
                self.current_goal.setText("")
            self.current_next.setText(
                f"Nästa steg: {current.next_action_label}"
                if current.next_action_label
                else ""
            )
            self.current_elapsed.setText(f"Tid: {current.elapsed}")
            self.current_events_title.setVisible(bool(snapshot.recent_events))
            self.current_events.setText(
                "\n".join(
                    f"{event.clock}  {event.label}"
                    + (f" — {event.detail}" if event.detail else "")
                    for event in snapshot.recent_events
                )
                or f"Senaste händelse: {current.last_event_label}"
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
