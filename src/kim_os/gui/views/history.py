"""Historik / Kvitton: alla körningar och kvitton, läsbara men aldrig ändringsbara."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..viewmodels import ReceiptVM, SnapshotVM, format_datetime
from ..widgets import Disclosure, KeyValueRow, vbox


class ReceiptDialog(QDialog):
    def __init__(self, parent: QWidget, receipt: ReceiptVM) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Kvitto {receipt.receipt_id[:24]}")
        self.setMinimumSize(640, 480)
        box = QVBoxLayout(self)
        title = QLabel("KÖRNINGSKVITTO")
        title.setObjectName("H2")
        box.addWidget(title)
        for key, value in (
            ("Kvitto-ID", receipt.receipt_id),
            ("Run", receipt.run_id),
            ("Resultat", receipt.result),
            ("Utfärdat", format_datetime(receipt.issued_at)),
            ("Ägargodkännande", receipt.owner_acceptance or "—"),
            ("Verifieringsmål", receipt.verification_target or "—"),
            ("Oberoende", receipt.independence or "—"),
            ("Integritet", receipt.integrity),
        ):
            box.addWidget(KeyValueRow(key, value))
        if receipt.criteria:
            crit_lines = "\n".join(
                f"•  {item.get('criterion_id', item.get('criterion-id', '?'))}: {item.get('result', '')}"
                for item in receipt.criteria
            )
            box.addWidget(KeyValueRow("Kriterier", crit_lines))
        tech = Disclosure("Visa tekniska detaljer")
        body = QLabel(json.dumps(receipt.technical, indent=2, ensure_ascii=False)[:8000])
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tech.content_box.addWidget(body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        holder_box = QVBoxLayout(holder)
        holder_box.addWidget(tech)
        holder_box.addStretch(1)
        scroll.setWidget(holder)
        box.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Stäng")
        buttons.rejected.connect(self.reject)
        buttons.clicked.connect(lambda _b: self.accept())
        box.addWidget(buttons)


class HistoryView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._receipts: list[ReceiptVM] = []
        outer = vbox(self, margin=24, spacing=12)
        from PySide6.QtWidgets import QCheckBox, QHBoxLayout

        head = QHBoxLayout()
        runs_label = QLabel("KÖRNINGAR")
        runs_label.setObjectName("Dim")
        self.show_archived = QCheckBox("Visa arkiverade")
        self.show_archived.toggled.connect(lambda _c: self._invalidate())
        head.addWidget(runs_label)
        head.addStretch(1)
        head.addWidget(self.show_archived)
        outer.addLayout(head)
        self.runs_table = QTableWidget(0, 4)
        self.runs_table.setHorizontalHeaderLabels(["Projekt", "Typ", "Status", "Startad"])
        self.runs_table.horizontalHeader().setStretchLastSection(True)
        self.runs_table.verticalHeader().setVisible(False)
        self.runs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.runs_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.runs_table.cellClicked.connect(self._open_run)
        outer.addWidget(self.runs_table, 2)

        receipts_label = QLabel("KVITTON")
        receipts_label.setObjectName("Dim")
        outer.addWidget(receipts_label)
        self.receipts_table = QTableWidget(0, 4)
        self.receipts_table.setHorizontalHeaderLabels(
            ["Kvitto", "Resultat", "Integritet", "Utfärdat"]
        )
        self.receipts_table.horizontalHeader().setStretchLastSection(True)
        self.receipts_table.verticalHeader().setVisible(False)
        self.receipts_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.receipts_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.receipts_table.cellClicked.connect(self._open_receipt)
        outer.addWidget(self.receipts_table, 2)
        self._runs: list = []

    def _invalidate(self) -> None:
        self._last_key = None
        if self.app.current_snapshot is not None:
            self.refresh(self.app.current_snapshot)

    def refresh(self, snapshot: SnapshotVM) -> None:
        runs = sorted(snapshot.runs, key=lambda r: str(r.started_at or ""), reverse=True)
        if not self.show_archived.isChecked():
            runs = [run for run in runs if not run.archived]
        key = tuple(
            (run.run_id, run.state, run.updated_at, run.archived) for run in runs
        )
        if key == getattr(self, "_last_key", None):
            return
        self._last_key = key
        self._runs = runs
        self.runs_table.setRowCount(len(runs))
        for row, run in enumerate(runs):
            kind = "Bootstrap" if run.kind == "BOOTSTRAP" else "Exekvering"
            status = run.state_label + ("  (arkiverad)" if run.archived else "")
            for column, value in enumerate(
                (run.project_name, kind, status, format_datetime(run.started_at))
            ):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.runs_table.setItem(row, column, item)
        self.app.invoker.run(
            self.app.services.receipts,
            on_done=self._render_receipts,
            on_error=lambda msg, tech: self.app.show_error(
                "Kvitton kunde inte läsas", msg, tech
            ),
        )

    def _render_receipts(self, receipts: list[ReceiptVM]) -> None:
        receipts = sorted(receipts, key=lambda r: str(r.issued_at or ""), reverse=True)
        self._receipts = receipts
        self.receipts_table.setRowCount(len(receipts))
        for row, receipt in enumerate(receipts):
            for column, value in enumerate(
                (
                    receipt.receipt_id[:28] + "…",
                    receipt.result,
                    receipt.integrity,
                    format_datetime(receipt.issued_at),
                )
            ):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.receipts_table.setItem(row, column, item)

    def _open_run(self, row: int, _column: int) -> None:
        if 0 <= row < len(self._runs):
            run = self._runs[row]
            if run.kind == "EXECUTION" and run.state == "AWAITING_OWNER_RESULT_TEST":
                self.app.show_result(run.run_id)
            else:
                self.app.show_run(run.run_id)

    def _open_receipt(self, row: int, _column: int) -> None:
        if 0 <= row < len(self._receipts):
            ReceiptDialog(self, self._receipts[row]).exec()
