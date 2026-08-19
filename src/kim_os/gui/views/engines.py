"""Agenter: motorstatus, versioner, roller och säker capability-test."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QWidget

from ..viewmodels import EngineVM
from ..widgets import Card, KeyValueRow, StatusChip, hbox, vbox


class EnginesView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._probing = False
        outer = vbox(self, margin=24, spacing=12)
        head = hbox()
        title = QLabel("Agenter")
        title.setObjectName("H1")
        self.test_button = QPushButton("TESTA ENGINES")
        self.test_button.setObjectName("Primary")
        self.test_button.clicked.connect(self._probe)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.test_button)
        outer.addLayout(head)
        note = QLabel(
            "Testet gör en säker capability-kontroll av varje CLI. "
            "Ingen projektfil ändras."
        )
        note.setObjectName("Dim")
        outer.addWidget(note)

        self.cards_host = QWidget()
        self.cards_box = vbox(self.cards_host, margin=0, spacing=10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.cards_host)
        outer.addWidget(scroll, 1)
        self._render(self.app.services.engine_vms())

    def _probe(self) -> None:
        if self._probing:
            return
        self._probing = True
        self.test_button.setEnabled(False)
        self.test_button.setText("TESTAR …")
        self.app.invoker.run(
            self.app.services.probe_engines,
            on_done=self._probed,
            on_error=lambda msg, tech: (
                self._probe_finished(),
                self.app.show_error("Testet misslyckades", msg, tech),
            ),
        )

    def _probed(self, engines: list[EngineVM]) -> None:
        self._probe_finished()
        self._render(engines)
        self.app.refresh_now()

    def _probe_finished(self) -> None:
        self._probing = False
        self.test_button.setEnabled(True)
        self.test_button.setText("TESTA ENGINES")

    def refresh(self, _snapshot) -> None:
        if not self._probing:
            self._render(self.app.services.engine_vms())

    def _render(self, engines: list[EngineVM]) -> None:
        while self.cards_box.count():
            item = self.cards_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        palette = self.app.palette_map
        for engine in engines:
            card = Card()
            head = hbox()
            name = QLabel(engine.name)
            name.setObjectName("H2")
            chip = StatusChip(engine.status_label, engine.tone, palette)
            head.addWidget(name)
            head.addStretch(1)
            head.addWidget(chip)
            card.box.addLayout(head)
            detected = "JA" if engine.status in {"AVAILABLE", "WORKING"} else (
                "SÖKER …" if engine.status == "PROBING" else "NEJ"
            )
            card.box.addWidget(KeyValueRow("Detected", detected))
            card.box.addWidget(KeyValueRow("Version", engine.version or "—"))
            card.box.addWidget(
                KeyValueRow("Capabilities", ", ".join(engine.role_labels) or "—")
            )
            if engine.detail:
                card.box.addWidget(KeyValueRow("Fel", engine.detail))
            self.cards_box.addWidget(card)
        self.cards_box.addStretch(1)
