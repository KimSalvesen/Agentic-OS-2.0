"""FRÅGA GROK — Command Center-assistenten.

En icke-modal chatt som förstår vad ägaren tittar på (kanonisk state för den
fokuserade körningen eller hela systemet) och svarar rådgivande på svenska.
Assistenten har ingen beslutsrätt: den utför inget, godkänner inget och
skickar inget — den förklarar och pekar på rätt knapp.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..widgets import selectable, vbox


class AssistantDialog(QDialog):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app
        self.conversation: list[dict[str, str]] = []
        self._busy = False
        self.setWindowTitle("Fråga Grok — KIM OS-assistenten")
        self.setMinimumSize(640, 520)
        self.setModal(False)

        outer = QVBoxLayout(self)
        self.context_label = QLabel("")
        self.context_label.setObjectName("Dim")
        outer.addWidget(self.context_label)

        note = QLabel(
            "Assistenten är rådgivande och kan inte utföra åtgärder — "
            "alla beslut fattar du med knapparna i Command Center."
        )
        note.setObjectName("Dim")
        note.setWordWrap(True)
        outer.addWidget(note)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.thread_host = QWidget()
        self.thread_box = vbox(self.thread_host, margin=8, spacing=10)
        self.thread_box.addStretch(1)
        self.scroll.setWidget(self.thread_host)
        outer.addWidget(self.scroll, 1)

        input_row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText(
            "T.ex. Varför blockerade körningen? Vad betyder rapporten?"
        )
        self.ask = QPushButton("FRÅGA")
        self.ask.setObjectName("Primary")
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.ask)
        outer.addLayout(input_row)

        self.ask.clicked.connect(self._send)
        self.input.returnPressed.connect(self._send)

    # ------------------------------------------------------------------ UI

    def open_for_context(self) -> None:
        run_id, label = self.app.assistant_context()
        self._run_id = run_id
        self.context_label.setText(f"Kontext: {label}")
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def _append(self, who: str, text: str, *, dim: bool = False) -> None:
        label = QLabel(f"{who}: {text}")
        label.setWordWrap(True)
        if dim:
            label.setObjectName("Dim")
        selectable(label)
        self.thread_box.insertWidget(self.thread_box.count() - 1, label)
        bar = self.scroll.verticalScrollBar()
        from PySide6.QtCore import QTimer

        QTimer.singleShot(50, lambda: bar.setValue(bar.maximum()))

    def _send(self) -> None:
        if self._busy:
            return
        message = self.input.text().strip()
        if not message:
            return
        self.input.clear()
        self._busy = True
        self.ask.setEnabled(False)
        self._append("Du", message)
        self._append("…", "Assistenten funderar", dim=True)
        thinking_index = self.thread_box.count() - 2
        services = self.app.services
        run_id = self._run_id
        conversation = list(self.conversation)

        def finish(remove_thinking: bool = True) -> None:
            if remove_thinking:
                item = self.thread_box.takeAt(thinking_index)
                if item.widget():
                    item.widget().deleteLater()
            self._busy = False
            self.ask.setEnabled(True)

        def done(result: dict) -> None:
            finish()
            engine = str(result.get("engine-id", "grok")).capitalize()
            answer = str(result.get("answer", "")).strip()
            self.conversation.append({"owner": message, "assistant": answer})
            self._append(engine, answer)

        def failed(error_text: str, _technical: str) -> None:
            finish()
            self._append("Fel", f"Assistenten kunde inte svara: {error_text}", dim=True)

        self.app.invoker.run(
            lambda: services.ask_bot(run_id, conversation, message),
            on_done=done,
            on_error=failed,
        )
