"""Väntande beslut: central inbox för allt som väntar på ägaren."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QScrollArea, QWidget

from .. import texts
from ..viewmodels import SnapshotVM
from ..widgets import Card, StatusChip, hbox, vbox


class DecisionsView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._last_key: tuple | None = None
        outer = vbox(self, margin=24, spacing=12)
        title = QLabel("VÄNTAR PÅ DIG")
        title.setObjectName("H1")
        outer.addWidget(title)
        self.empty = QLabel(texts.NO_PENDING_DECISIONS)
        self.empty.setObjectName("Dim")
        outer.addWidget(self.empty)
        self.cards_host = QWidget()
        self.cards_box = vbox(self.cards_host, margin=0, spacing=10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.cards_host)
        outer.addWidget(scroll, 1)

    def refresh(self, snapshot: SnapshotVM) -> None:
        key = tuple(
            (item.run_id, item.kind, item.waiting_text) for item in snapshot.decisions
        )
        if key == self._last_key:
            return
        self._last_key = key
        while self.cards_box.count():
            item = self.cards_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        decisions = list(snapshot.decisions)
        self.empty.setVisible(not decisions)
        palette = self.app.palette_map
        for decision in decisions:
            card = Card(clickable=True)
            head = hbox()
            project = QLabel(decision.project_name)
            project.setObjectName("H2")
            chip = StatusChip(f"VÄNTAT {decision.waiting_text.upper()}", "waiting", palette)
            head.addWidget(project)
            head.addStretch(1)
            head.addWidget(chip)
            card.box.addLayout(head)
            title = QLabel(decision.title)
            title.setStyleSheet("font-weight: 600;")
            card.box.addWidget(title)
            why = QLabel(decision.why)
            why.setWordWrap(True)
            why.setObjectName("Dim")
            card.box.addWidget(why)
            card.clicked.connect(
                lambda d=decision: self._open(d.kind, d.run_id)
            )
            self.cards_box.addWidget(card)
        self.cards_box.addStretch(1)

    def _open(self, kind: str, run_id: str) -> None:
        if kind == "CONTRACT_APPROVAL":
            self.app.show_contract(run_id)
        elif kind == "RESULT_TEST":
            self.app.show_result(run_id)
        else:
            self.app.show_run(run_id)
