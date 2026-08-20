"""Förståelsekontraktet: grafisk kontraktsvy med den enda owner-gaten.

Knapparna skickar ägarens beslut till KimRuntime; vyn äger ingen authority.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import texts
from ..viewmodels import ContractVM, contract_clipboard_text
from ..widgets import Card, Disclosure, KeyValueRow, StatusChip, hbox, selectable, vbox


class ChangeDialog(QDialog):
    """Stor multiline-dialog för BEGÄR ÄNDRING."""

    def __init__(self, parent: QWidget, title: str = "Vad vill du ändra?") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(560, 360)
        box = QVBoxLayout(self)
        label = QLabel(title)
        label.setObjectName("H2")
        box.addWidget(label)
        hint = QLabel("Skriv naturligt. Stycken och tomrader fungerar.")
        hint.setObjectName("Dim")
        box.addWidget(hint)
        self.text = QPlainTextEdit()
        box.addWidget(self.text, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Skicka")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Avbryt")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def change_text(self) -> str:
        return self.text.toPlainText()


class ContractView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.run_id: str | None = None
        self._busy = False

        outer = vbox(self, margin=0, spacing=0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        box = vbox(inner, margin=24, spacing=12)

        head = hbox()
        self.title = QLabel("Förståelsekontrakt")
        self.title.setObjectName("H1")
        self.revision_chip = StatusChip("", "working", app.palette_map)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.revision_chip)
        box.addLayout(head)

        self.sections_host = QWidget()
        self.sections_box = vbox(self.sections_host, margin=0, spacing=10)
        box.addWidget(self.sections_host)

        self.questions_card = Card()
        self.questions_title = QLabel("BEHÖVER DITT BESLUT")
        self.questions_title.setObjectName("H2")
        self.questions_card.box.addWidget(self.questions_title)
        self.questions_body = QLabel("")
        self.questions_body.setWordWrap(True)
        selectable(self.questions_body)
        self.questions_card.box.addWidget(self.questions_body)
        box.addWidget(self.questions_card)

        self.disclosure = Disclosure()
        self.tech_revision = KeyValueRow("Contract revision")
        self.tech_hash = KeyValueRow("Contract hash")
        self.tech_run = KeyValueRow("Run id")
        for row in (self.tech_revision, self.tech_hash, self.tech_run):
            self.disclosure.content_box.addWidget(row)
        box.addWidget(self.disclosure)

        self.disclosure_note = QLabel("")
        self.disclosure_note.setWordWrap(True)
        self.disclosure_note.setObjectName("Dim")
        box.addWidget(self.disclosure_note)

        actions = hbox(spacing=10)
        self.approve = QPushButton("GODKÄNN OCH KÖR")
        self.approve.setObjectName("Success")
        self.change = QPushButton("BEGÄR ÄNDRING")
        self.change.setObjectName("Primary")
        self.reject = QPushButton("AVVISA")
        self.reject.setObjectName("Danger")
        self.cancel = QPushButton("AVBRYT")
        self.cancel.setObjectName("Ghost")
        self.copy_contract = QPushButton("KOPIERA KONTRAKTET")
        self.copy_contract.setObjectName("Ghost")
        actions.addWidget(self.approve)
        actions.addWidget(self.change)
        actions.addWidget(self.reject)
        actions.addWidget(self.cancel)
        actions.addWidget(self.copy_contract)
        actions.addStretch(1)
        box.addLayout(actions)

        self.busy_label = QLabel("")
        self.busy_label.setObjectName("Dim")
        box.addWidget(self.busy_label)
        box.addStretch(1)

        self.approve.clicked.connect(self._approve)
        self.change.clicked.connect(self._request_change)
        self.reject.clicked.connect(self._reject)
        self.cancel.clicked.connect(self._cancel)
        self.copy_contract.clicked.connect(self._copy_contract)

    # ------------------------------------------------------------- rendering

    def load(self, run_id: str) -> None:
        self.run_id = run_id
        self._set_busy(False)
        self.app.invoker.run(
            lambda: self.app.services.latest_contract(run_id),
            on_done=self._render,
            on_error=lambda msg, tech: self.app.show_error(
                "Kontraktet kunde inte läsas", msg, tech
            ),
        )

    def _clear_sections(self) -> None:
        while self.sections_box.count():
            item = self.sections_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _section(self, title: str, values: list[Any]) -> None:
        card = Card()
        heading = QLabel(title)
        heading.setObjectName("H2")
        card.box.addWidget(heading)
        if not values:
            empty = QLabel("(inga)")
            empty.setObjectName("Dim")
            card.box.addWidget(empty)
        for value in values:
            if isinstance(value, dict):
                text = "  ·  ".join(
                    f"{key}: {item}" for key, item in value.items() if item not in (None, "")
                )
            else:
                text = str(value)
            label = QLabel("•  " + text)
            label.setWordWrap(True)
            selectable(label)
            card.box.addWidget(label)
        self.sections_box.addWidget(card)

    def _render(self, contract: ContractVM) -> None:
        if contract.run_id != self.run_id:
            return  # stale async result: the owner opened another contract
        self.contract = contract
        self.title.setText(f"FÖRSTÅELSE — {contract.project_name}")
        self.revision_chip.set_palette(self.app.palette_map)
        self.revision_chip.set_status(f"REVISION {contract.revision}", "working")
        self._clear_sections()
        self._section("JAG FÖRSTÅR ATT DU VILL", [contract.goal])
        self._section("DETTA SKA BYGGAS", list(contract.scope))
        self._section("DETTA SKA INTE GÖRAS", list(contract.out_of_scope))
        self._section("TEKNISKA STANDARDVAL", list(contract.defaults))
        self._section("RESULTATET ÄR GODKÄNT NÄR", list(contract.acceptance_criteria))
        self._section("RISKER / BEGRÄNSNINGAR", list(contract.risks))
        self._section("FRAMTIDA SYSTEMGATES", list(contract.future_gates))
        self._section("PROJEKTROT", [contract.workspace_root])

        self._open_questions = len(contract.blocking_questions)
        if contract.blocking_questions:
            self.questions_card.setVisible(True)
            lines = []
            for question in contract.blocking_questions:
                text = question.get("question") if isinstance(question, dict) else str(question)
                lines.append(f"•  {text}")
            self.questions_body.setText(
                "\n".join(lines)
                + "\n\nBesvara frågorna via BEGÄR ÄNDRING innan godkännande."
            )
        else:
            self.questions_card.setVisible(False)
        # The button stays clickable so a click always answers with guidance
        # instead of silence; the canonical gate refuses regardless.
        self.approve.setEnabled(not self._busy)

        self.tech_revision.set_value(contract.revision_id)
        self.tech_hash.set_value(contract.contract_hash)
        self.tech_run.set_value(contract.run_id)
        if self.app.show_technical and not self.disclosure.toggle.isChecked():
            self.disclosure.toggle.setChecked(True)

        autonomous = self.app.services.load_settings().get("autonomous-execution") is True
        self.disclosure_note.setText(
            texts.APPROVAL_DISCLOSURE_AUTONOMOUS
            if autonomous
            else texts.APPROVAL_DISCLOSURE_BOOTSTRAP_ONLY
        )

    # --------------------------------------------------------------- actions

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        for button in (self.approve, self.change, self.reject, self.cancel):
            button.setEnabled(not busy)
        self.busy_label.setText(message)

    def _approve(self) -> None:
        if not self.run_id or self._busy:
            return
        if getattr(self, "_open_questions", 0):
            self.app.show_error(
                "Frågor kvar att besvara",
                f"Kontraktet har {self._open_questions} obesvarad(e) avgörande "
                "fråga(or) — se BEHÖVER DITT BESLUT längst ned. Klicka BEGÄR "
                "ÄNDRING och skriv dina svar, så skapas en ny revision som kan "
                "godkännas.",
            )
            return
        autonomous = self.app.services.load_settings().get("autonomous-execution") is True
        disclosure = (
            texts.APPROVAL_DISCLOSURE_AUTONOMOUS
            if autonomous
            else texts.APPROVAL_DISCLOSURE_BOOTSTRAP_ONLY
        )
        if not self.app.confirm("GODKÄNN OCH KÖR", disclosure):
            return
        run_id = self.run_id
        services = self.app.services
        actor = services.actor_label()
        self._set_busy(True, "KIM OS bygger bootstrap-paketet och startar autonom exekvering …")
        self.app.invoker.run(
            lambda emit: services.approve_and_run(run_id, actor, progress=emit),
            on_done=self._approved,
            on_error=lambda msg, tech: (
                self._set_busy(False),
                self.app.show_error("Godkännandet kunde inte genomföras", msg, tech),
            ),
            on_progress=lambda update: self.busy_label.setText(
                f"Arbetar — {update.get('phase', '')} …"
            ),
            pass_progress=True,
        )

    def _approved(self, outcome: dict) -> None:
        self._set_busy(False)
        execution_run = outcome.get("execution-run-id")
        receipt = outcome.get("receipt", {})
        if execution_run:
            self.app.toast(
                f"Bootstrap {receipt.get('verification-result', '')} — autonom exekvering startad."
            )
            self.app.refresh_now()
            self.app.show_run(execution_run)
        else:
            self.app.toast(
                f"Bootstrap-resultat: {receipt.get('verification-result', '')}."
            )
            self.app.refresh_now()
            self.app.navigate("runs")

    def _copy_contract(self) -> None:
        contract = getattr(self, "contract", None)
        if contract is None:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(contract_clipboard_text(contract))
        self.app.toast("Kontraktet kopierades till urklipp.")

    def _request_change(self) -> None:
        if not self.run_id or self._busy:
            return
        dialog = ChangeDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        change_text = dialog.change_text()
        if not change_text.strip():
            self.app.show_error("Ändringstext krävs", "Skriv vad du vill ändra.")
            return
        run_id = self.run_id
        services = self.app.services
        actor = services.actor_label()
        self._set_busy(True, "KIM OS arbetar in din ändring i en ny revision …")
        self.app.invoker.run(
            lambda emit: services.request_contract_change(
                run_id, actor, change_text, progress=emit
            ),
            on_done=lambda contract: (self._set_busy(False), self.load(run_id)),
            on_error=lambda msg, tech: (
                self._set_busy(False),
                self.app.show_error("Ändringen kunde inte bearbetas", msg, tech),
            ),
            on_progress=lambda update: self.busy_label.setText(
                f"Arbetar — {update.get('phase', '')} …"
            ),
            pass_progress=True,
        )

    def _reject(self) -> None:
        if not self.run_id or self._busy:
            return
        if not self.app.confirm(
            "AVVISA", "Revisionen avvisas. Ingen execution har skett. Fortsätt?"
        ):
            return
        run_id = self.run_id
        services = self.app.services
        self._set_busy(True, "Registrerar avvisning …")
        self.app.invoker.run(
            lambda: services.reject_contract(run_id, services.actor_label()),
            on_done=lambda _result: (
                self._set_busy(False),
                self.app.toast("Revisionen avvisades."),
                self.app.navigate("overview"),
            ),
            on_error=lambda msg, tech: (
                self._set_busy(False),
                self.app.show_error("Avvisningen misslyckades", msg, tech),
            ),
        )

    def _cancel(self) -> None:
        if not self.run_id or self._busy:
            return
        if not self.app.confirm(
            "AVBRYT", "Körningen avslutas säkert med CANCELLED. Fortsätt?"
        ):
            return
        run_id = self.run_id
        services = self.app.services
        self._set_busy(True, "Avbryter …")
        self.app.invoker.run(
            lambda: services.cancel_bootstrap(run_id, services.actor_label()),
            on_done=lambda _result: (
                self._set_busy(False),
                self.app.toast("Körningen avbröts säkert."),
                self.app.navigate("overview"),
            ),
            on_error=lambda msg, tech: (
                self._set_busy(False),
                self.app.show_error("Kunde inte avbryta", msg, tech),
            ),
        )
