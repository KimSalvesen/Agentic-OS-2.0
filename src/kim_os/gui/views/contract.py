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
    """Stor multiline-dialog för BEGÄR ÄNDRING.

    Kan visa frågorna som ska besvaras (markerbara), förifylla en svarsmall
    att skriva/klistra in i, och erbjuda en rådgivande AI-hjälp (Grok) som
    förklarar frågor och föreslår svarsutkast. Hjälpen har ingen beslutsrätt:
    dess text hamnar i ägarens redigerbara svar och skickas aldrig själv."""

    def __init__(
        self,
        parent: QWidget,
        title: str = "Vad vill du ändra?",
        *,
        context_text: str = "",
        prefill: str = "",
        helper=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(720, 520)
        self._helper = helper
        box = QVBoxLayout(self)
        label = QLabel(title)
        label.setObjectName("H2")
        box.addWidget(label)

        if context_text:
            context_label = QLabel("FRÅGOR SOM SKA BESVARAS")
            context_label.setObjectName("Dim")
            box.addWidget(context_label)
            context_body = QLabel(context_text)
            context_body.setWordWrap(True)
            selectable(context_body)
            box.addWidget(context_body)

        if helper is not None:
            helper_label = QLabel("FRÅGA ASSISTENTEN (rådgivande — du bestämmer)")
            helper_label.setObjectName("Dim")
            box.addWidget(helper_label)
            helper_row = QVBoxLayout()
            from PySide6.QtWidgets import QHBoxLayout, QLineEdit

            ask_row = QHBoxLayout()
            self.helper_input = QLineEdit()
            self.helper_input.setPlaceholderText(
                "T.ex. Förklara frågan enkelt — vad innebär alternativen för mig?"
            )
            self.helper_ask = QPushButton("FRÅGA")
            self.helper_ask.setObjectName("Primary")
            ask_row.addWidget(self.helper_input, 1)
            ask_row.addWidget(self.helper_ask)
            helper_row.addLayout(ask_row)
            self.helper_answer = QLabel("")
            self.helper_answer.setWordWrap(True)
            selectable(self.helper_answer)
            helper_row.addWidget(self.helper_answer)
            self.helper_use = QPushButton("LÄGG IN UTKASTET I SVARET")
            self.helper_use.setVisible(False)
            helper_row.addWidget(self.helper_use)
            box.addLayout(helper_row)
            self._suggested_reply = ""
            self.helper_ask.clicked.connect(self._ask_helper)
            self.helper_input.returnPressed.connect(self._ask_helper)
            self.helper_use.clicked.connect(self._use_suggestion)

        answer_label = QLabel("DITT SVAR / DIN ÄNDRING")
        answer_label.setObjectName("Dim")
        box.addWidget(answer_label)
        hint = QLabel("Skriv eller klistra in naturligt. Stycken och tomrader fungerar.")
        hint.setObjectName("Dim")
        box.addWidget(hint)
        self.text = QPlainTextEdit()
        if prefill:
            self.text.setPlainText(prefill)
        box.addWidget(self.text, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Skicka")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Avbryt")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _ask_helper(self) -> None:
        if self._helper is None:
            return
        message = self.helper_input.text().strip()
        if not message:
            return
        self.helper_ask.setEnabled(False)
        self.helper_answer.setText("Grok funderar …")

        def done(result: dict) -> None:
            engine = str(result.get("engine-id", "grok")).capitalize()
            self.helper_answer.setText(
                f"{engine}: {result.get('explanation', '')}"
            )
            self._suggested_reply = str(result.get("suggested_reply", "")).strip()
            self.helper_use.setVisible(bool(self._suggested_reply))
            self.helper_ask.setEnabled(True)

        def failed(message_text: str, _technical: str) -> None:
            self.helper_answer.setText(f"Hjälpen kunde inte svara: {message_text}")
            self.helper_ask.setEnabled(True)

        self._helper(message, done, failed)

    def _use_suggestion(self) -> None:
        if not self._suggested_reply:
            return
        existing = self.text.toPlainText().rstrip()
        addition = self._suggested_reply
        self.text.setPlainText(
            f"{existing}\n\n{addition}" if existing else addition
        )

    def change_text(self) -> str:
        return self.text.toPlainText()


class ContractView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.run_id: str | None = None
        self._busy = False
        self._run_state = ""
        self._state_message = ""
        self._open_questions = 0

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
        self.contract = None
        self._run_state = ""
        self._state_message = ""
        self._open_questions = 0
        self._set_busy(True, "Läser kontraktets aktuella status …")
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
        self._run_state = contract.run_state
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

        if contract.run_state in {"COMPLETE", "CANCELLED", "SUPERSEDED", "FAILED"}:
            state_label = texts.BOOTSTRAP_STATE_LABELS.get(
                contract.run_state, contract.run_state
            )
            self._state_message = (
                f"Kontraktet är redan behandlat ({state_label}). "
                "Öppna AKTIVA KÖRNINGAR för att följa det fortsatta arbetet."
            )
        elif contract.run_state != "AWAITING_OWNER_APPROVAL":
            state_label = texts.BOOTSTRAP_STATE_LABELS.get(
                contract.run_state, contract.run_state
            )
            self._state_message = f"Kontraktets aktuella status är {state_label}."
        else:
            self._state_message = ""
        self._set_busy(False)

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
        available = not busy and bool(self._run_state)
        awaiting = self._run_state == "AWAITING_OWNER_APPROVAL"
        understanding = self._run_state == "UNDERSTANDING"
        changeable = self._run_state in {
            "UNDERSTANDING",
            "AWAITING_OWNER_APPROVAL",
            "APPROVED",
            "PLANNED",
            "VERIFICATION_FAILED",
        }
        terminal = self._run_state in {"COMPLETE", "CANCELLED", "SUPERSEDED", "FAILED"}

        # With open questions, APPROVE remains clickable only to show the
        # existing guidance; no canonical approval action is sent.
        self.approve.setEnabled(
            available and (awaiting or (understanding and self._open_questions > 0))
        )
        self.change.setEnabled(available and changeable)
        self.reject.setEnabled(available and (understanding or awaiting))
        self.cancel.setEnabled(available and not terminal)
        self.busy_label.setText(message or self._state_message)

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
        if self._run_state != "AWAITING_OWNER_APPROVAL":
            self.app.show_error(
                "Kontraktet kan inte godkännas igen",
                self._state_message
                or "Kontraktet väntar inte längre på ägarens godkännande.",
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
        self._run_state = "COMPLETE"
        self._state_message = (
            "Kontraktet är godkänt och bootstrap-körningen är slutförd."
        )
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
        contract = getattr(self, "contract", None)
        context_lines: list[str] = []
        prefill_lines: list[str] = []
        if contract is not None:
            for question in contract.blocking_questions:
                if isinstance(question, dict):
                    qid = question.get("question_id", "?")
                    qtext = question.get("question", "")
                    context_lines.append(f"{qid}: {qtext}")
                    prefill_lines.append(f"Svar på {qid}: ")
                else:
                    context_lines.append(str(question))
        run_id = self.run_id
        services = self.app.services
        questions_text = "\n\n".join(context_lines)

        def helper(message, done, failed):
            self.app.invoker.run(
                lambda: services.question_helper(run_id, questions_text, message),
                on_done=done,
                on_error=failed,
            )

        dialog = ChangeDialog(
            self,
            "Besvara frågorna / begär ändring"
            if context_lines
            else "Vad vill du ändra?",
            context_text=questions_text,
            prefill="\n\n".join(prefill_lines),
            helper=helper if context_lines else None,
        )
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
