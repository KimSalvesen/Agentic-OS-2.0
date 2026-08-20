"""Resultat: listan över körningar som väntar på ägartest + resultatsidan.

ACCEPTERA / BEGÄR ÄNDRING / AVVISA går genom ExecutionRuntime; kvittot och
verifieringen läses från kanoniska stores. ÖPPNA PROGRAMMET visas bara när en
validerad launcher finns i den kanoniska projektroten.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QWidget,
)

from .. import texts
from ..services import RunDetail
from ..viewmodels import ResultVM, SnapshotVM, format_datetime
from ..widgets import Card, Disclosure, KeyValueRow, StatusChip, hbox, selectable, vbox
from .contract import ChangeDialog


class ResultsView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._last_key: tuple | None = None
        outer = vbox(self, margin=24, spacing=12)
        subtitle = QLabel("RESULTAT SOM VÄNTAR PÅ TEST")
        subtitle.setObjectName("Dim")
        outer.addWidget(subtitle)
        self.empty = QLabel(texts.NO_RESULTS)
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
            (run.run_id, run.verification, run.updated_at)
            for run in snapshot.results_waiting
        )
        if key == self._last_key:
            return
        self._last_key = key
        while self.cards_box.count():
            item = self.cards_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        results = list(snapshot.results_waiting)
        self.empty.setVisible(not results)
        palette = self.app.palette_map
        for run in results:
            card = Card(clickable=True)
            head = hbox()
            name = QLabel(run.project_name)
            name.setObjectName("H2")
            chip = StatusChip(
                f"VERIFIERING {run.verification or '—'}",
                "ok" if run.verification == "PASS" else "waiting",
                palette,
            )
            head.addWidget(name)
            head.addStretch(1)
            head.addWidget(chip)
            card.box.addLayout(head)
            info = QLabel(
                f"{run.progress_text}  ·  Klar {format_datetime(run.updated_at)}"
            )
            info.setObjectName("Dim")
            card.box.addWidget(info)
            card.clicked.connect(lambda rid=run.run_id: self.app.show_result(rid))
            self.cards_box.addWidget(card)
        self.cards_box.addStretch(1)


class ReportDialog(QDialog):
    """Körningsrapporten som läsbar svensk vy; råfilen bakom en knapp."""

    def __init__(self, parent: QWidget, detail: RunDetail, app) -> None:
        super().__init__(parent)
        run = detail.run
        result = detail.result
        self.setWindowTitle(f"Rapport — {run.project_name}")
        self.setMinimumSize(760, 560)
        from PySide6.QtWidgets import QDialogButtonBox, QScrollArea, QVBoxLayout

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        scroll.setWidget(inner)
        box = vbox(inner, margin=12, spacing=8)

        title = QLabel(f"KÖRNINGSRAPPORT — {run.project_name}")
        title.setObjectName("H2")
        box.addWidget(title)
        if result is not None:
            box.addWidget(KeyValueRow("Verifiering", result.verification))
            box.addWidget(
                KeyValueRow("Arbetspaket", f"{result.wp_verified} / {result.wp_total} verifierade")
            )
            box.addWidget(
                KeyValueRow("Tester", f"{result.tests_passed} PASS ({result.tests_total} körningar)")
            )
            box.addWidget(KeyValueRow("Reparationsloopar", str(result.repair_loops)))
            box.addWidget(
                KeyValueRow("Oberoende granskning", ", ".join(result.reviews_by) or "—")
            )
        wp_title = QLabel("ARBETSPAKET")
        wp_title.setObjectName("Dim")
        box.addWidget(wp_title)
        for wp in run.work_packages:
            if wp.state == "CANCELLED":
                continue
            goal = wp.goal[:160] + ("…" if len(wp.goal) > 160 else "")
            line = QLabel(f"{wp.symbol}  {wp.number}  {wp.state_label}"
                          + (f" ({wp.engine_name})" if wp.engine else "")
                          + (f" — {goal}" if goal else ""))
            line.setWordWrap(True)
            selectable(line)
            box.addWidget(line)
        if detail.receipt and detail.receipt.criteria:
            crit_title = QLabel("ACCEPTANSKRITERIER")
            crit_title.setObjectName("Dim")
            box.addWidget(crit_title)
            for item in detail.receipt.criteria:
                cid = item.get("criterion_id", item.get("criterion-id", "?"))
                line = QLabel(f"•  {cid}: {item.get('result', '')}")
                line.setWordWrap(True)
                selectable(line)
                box.addWidget(line)
        if result is not None and result.known_limitations:
            box.addWidget(
                KeyValueRow("Kända begränsningar", "; ".join(result.known_limitations))
            )
        box.addStretch(1)
        outer.addWidget(scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Stäng")
        raw_button = buttons.addButton(
            "ÖPPNA RÅFILEN (JSON)", QDialogButtonBox.ButtonRole.ActionRole
        )
        report_path = run.report_path

        def open_raw() -> None:
            try:
                app.services.open_file(str(report_path))
            except Exception as exc:
                app.show_error("Råfilen kunde inte öppnas", str(exc))

        raw_button.clicked.connect(open_raw)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        outer.addWidget(buttons)


class ResultDetailView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.run_id: str | None = None
        self._detail: RunDetail | None = None
        self._busy = False
        self._awaiting = False
        outer = vbox(self, margin=0, spacing=0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        box = vbox(inner, margin=24, spacing=12)

        head = hbox()
        self.title = QLabel("")
        self.title.setObjectName("H1")
        self.chip = StatusChip("", "ok", app.palette_map)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.chip)
        box.addLayout(head)

        self.banner = QLabel("AUTONOMT ARBETE KLART")
        self.banner.setObjectName("H2")
        box.addWidget(self.banner)

        self.summary_card = Card()
        self.sum_verification = KeyValueRow("Verifiering")
        self.sum_wps = KeyValueRow("Arbetspaket")
        self.sum_tests = KeyValueRow("Tester")
        self.sum_repairs = KeyValueRow("Reparationsloopar")
        self.sum_planner = KeyValueRow("Planering")
        self.sum_engines = KeyValueRow("Implementation")
        self.sum_reviews = KeyValueRow("Oberoende granskning")
        self.sum_elapsed = KeyValueRow("Arbetstid")
        for row in (
            self.sum_verification,
            self.sum_wps,
            self.sum_tests,
            self.sum_repairs,
            self.sum_planner,
            self.sum_engines,
            self.sum_reviews,
            self.sum_elapsed,
        ):
            self.summary_card.box.addWidget(row)
        box.addWidget(self.summary_card)

        self.parked_card = Card()
        parked_title = QLabel("KRÄVER DIN FYSISKA BEVISNING")
        parked_title.setObjectName("H2")
        self.parked_card.box.addWidget(parked_title)
        self.parked_body = QLabel("")
        self.parked_body.setWordWrap(True)
        selectable(self.parked_body)
        self.parked_card.box.addWidget(self.parked_body)
        box.addWidget(self.parked_card)

        self.limitations = QLabel("")
        self.limitations.setWordWrap(True)
        selectable(self.limitations)
        self.limitations.setObjectName("Dim")
        box.addWidget(self.limitations)

        open_row = hbox(spacing=10)
        self.open_app = QPushButton("ÖPPNA PROGRAMMET")
        self.open_app.setObjectName("Primary")
        self.open_folder = QPushButton("ÖPPNA PROJEKTMAPP")
        self.show_report = QPushButton("VISA RAPPORT")
        open_row.addWidget(self.open_app)
        open_row.addWidget(self.open_folder)
        open_row.addWidget(self.show_report)
        open_row.addStretch(1)
        box.addLayout(open_row)

        decide_row = hbox(spacing=10)
        self.accept = QPushButton("ACCEPTERA RESULTAT")
        self.accept.setObjectName("Success")
        self.request_change = QPushButton("BEGÄR ÄNDRING")
        self.request_change.setObjectName("Primary")
        self.reject = QPushButton("AVVISA RESULTAT")
        self.reject.setObjectName("Danger")
        self.stop = QPushButton("STOPPA")
        self.stop.setObjectName("Ghost")
        decide_row.addWidget(self.accept)
        decide_row.addWidget(self.request_change)
        decide_row.addWidget(self.reject)
        decide_row.addWidget(self.stop)
        decide_row.addStretch(1)
        box.addLayout(decide_row)

        self.receipt_card = Card()
        receipt_title = QLabel("RESULTATKVITTO")
        receipt_title.setObjectName("H2")
        self.receipt_card.box.addWidget(receipt_title)
        self.rc_result = KeyValueRow("Resultat")
        self.rc_owner = KeyValueRow("Ägargodkännande")
        self.rc_id = KeyValueRow("Kvitto-ID")
        self.rc_integrity = KeyValueRow("Hash/integritet")
        self.rc_independence = KeyValueRow("Verifieringsoberoende")
        for row in (
            self.rc_result,
            self.rc_owner,
            self.rc_id,
            self.rc_integrity,
            self.rc_independence,
        ):
            self.receipt_card.box.addWidget(row)
        self.receipt_tech = Disclosure("Visa tekniska detaljer")
        self.receipt_tech_body = QLabel("")
        self.receipt_tech_body.setWordWrap(True)
        self.receipt_tech_body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.receipt_tech.content_box.addWidget(self.receipt_tech_body)
        self.receipt_card.box.addWidget(self.receipt_tech)
        box.addWidget(self.receipt_card)

        self.wp_button = QPushButton("VISA ARBETSPAKET OCH AGENTARBETE")
        self.wp_button.setObjectName("Ghost")
        box.addWidget(self.wp_button)
        box.addStretch(1)

        self.open_app.clicked.connect(self._open_app)
        self.open_folder.clicked.connect(self._open_folder)
        self.show_report.clicked.connect(self._show_report)
        self.accept.clicked.connect(lambda: self._decide("ACCEPT_RESULT"))
        self.reject.clicked.connect(lambda: self._decide("REJECT"))
        self.stop.clicked.connect(lambda: self._decide("STOP"))
        self.request_change.clicked.connect(self._request_change)
        self.wp_button.clicked.connect(self._show_run)

    # ---------------------------------------------------------------- loading

    def load(self, run_id: str) -> None:
        self.run_id = run_id
        self.app.invoker.run(
            lambda: self.app.services.run_detail(run_id),
            on_done=self._render,
            on_error=lambda msg, tech: self.app.show_error(
                "Resultatet kunde inte läsas", msg, tech
            ),
        )

    def _render(self, detail: RunDetail) -> None:
        if detail.run.run_id != self.run_id:
            return  # stale async result: the owner opened another result
        self._detail = detail
        run = detail.run
        result = detail.result
        palette = self.app.palette_map
        self.title.setText(run.project_name.upper())
        self.chip.set_palette(palette)
        verification = result.verification if result else (run.verification or "—")
        tone = result.tone if result else "waiting"
        self.chip.set_status(f"VERIFIERING {verification}", tone)
        awaiting = run.state == "AWAITING_OWNER_RESULT_TEST"
        self.banner.setText(
            "AUTONOMT ARBETE KLART — PROVA RESULTATET OCH FATTA DITT BESLUT"
            if awaiting
            else f"Status: {run.state_label}"
        )
        if result:
            self.sum_verification.set_value(verification)
            self.sum_wps.set_value(f"{result.wp_verified} / {result.wp_total} verifierade")
            self.sum_tests.set_value(
                f"{result.tests_passed} PASS ({result.tests_total} körningar)"
            )
            self.sum_repairs.set_value(str(result.repair_loops))
            from .. import texts as _texts

            self.sum_planner.set_value(
                _texts.ENGINE_NAMES.get(run.planner_engine, run.planner_engine)
                if run.planner_engine
                else "KIM OS (deterministisk plan)"
            )
            self.sum_engines.set_value(", ".join(result.engines_used) or "—")
            self.sum_reviews.set_value(", ".join(result.reviews_by) or "—")
            self.sum_elapsed.set_value(run.elapsed)
            if result.parked:
                lines = []
                for item in result.parked:
                    entry = item.get("criterion-parked", item)
                    lines.append(
                        f"•  {entry.get('criterion_id', '?')}: {entry.get('reason', '')}"
                    )
                self.parked_body.setText("\n".join(lines))
                self.parked_card.setVisible(True)
            else:
                self.parked_card.setVisible(False)
            self.limitations.setText(
                "Kända begränsningar: " + "; ".join(result.known_limitations)
                if result.known_limitations
                else ""
            )
            self.open_app.setVisible(bool(result.launcher_path))
        else:
            self.parked_card.setVisible(False)
            self.open_app.setVisible(False)

        receipt = detail.receipt
        if receipt:
            self.receipt_card.setVisible(True)
            self.rc_result.set_value(receipt.result)
            self.rc_owner.set_value(receipt.owner_acceptance or "—")
            self.rc_id.set_value(receipt.receipt_id)
            self.rc_integrity.set_value(receipt.integrity)
            self.rc_independence.set_value(receipt.independence or "—")
            import json

            self.receipt_tech_body.setText(
                json.dumps(receipt.technical, indent=2, ensure_ascii=False)[:6000]
            )
        else:
            self.receipt_card.setVisible(False)

        self._awaiting = awaiting
        for button in (self.accept, self.request_change, self.reject, self.stop):
            button.setEnabled(awaiting and not self._busy)
        if self.app.show_technical and not self.receipt_tech.toggle.isChecked():
            self.receipt_tech.toggle.setChecked(True)

    # ---------------------------------------------------------------- actions

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in (self.accept, self.request_change, self.reject, self.stop):
            button.setEnabled(self._awaiting and not busy)

    def _open_app(self) -> None:
        if not self._detail:
            return
        raw = self._detail.raw_run
        try:
            launcher = self.app.services.open_launcher(raw)
            self.app.toast(f"Startar {launcher}")
        except Exception as exc:
            self.app.show_error("Programmet kunde inte startas", str(exc))

    def _open_folder(self) -> None:
        if not self._detail:
            return
        try:
            self.app.services.open_folder(self._detail.run.workspace)
        except Exception as exc:
            self.app.show_error("Mappen kunde inte öppnas", str(exc))

    def _show_report(self) -> None:
        if not self._detail or not self._detail.run.report_path:
            self.app.show_error("Ingen rapport", "Körningen har ingen rapportfil ännu.")
            return
        ReportDialog(self, self._detail, self.app).exec()

    def _show_run(self) -> None:
        if self.run_id:
            self.app.show_run(self.run_id)

    def _decide(self, decision: str) -> None:
        if not self.run_id:
            return
        prompts = {
            "ACCEPT_RESULT": (
                "ACCEPTERA RESULTAT",
                "Du bekräftar att du provat resultatet och accepterar det. "
                "Körningen avslutas som COMPLETE. Fortsätt?",
            ),
            "REJECT": (
                "AVVISA RESULTAT",
                "Resultatet avvisas och körningen avslutas med CANCELLED. "
                "Filerna i projektmappen ligger kvar. Fortsätt?",
            ),
            "STOP": (
                "STOPPA",
                "Körningen avslutas med CANCELLED utan beslut om resultatet. Fortsätt?",
            ),
        }
        title, message = prompts[decision]
        if self._busy or not self.app.confirm(title, message):
            return
        run_id = self.run_id
        services = self.app.services
        self._set_busy(True)
        self.app.invoker.run(
            lambda: services.owner_result_decision(
                run_id, services.actor_label(), decision
            ),
            on_done=lambda _run: (
                self._set_busy(False),
                self.app.toast("Ditt beslut är registrerat."),
                self.load(run_id),
                self.app.refresh_now(),
            ),
            on_error=lambda msg, tech: (
                self._set_busy(False),
                self.app.show_error("Beslutet kunde inte registreras", msg, tech),
            ),
        )

    def _request_change(self) -> None:
        if not self.run_id or self._busy:
            return
        run_id = self.run_id
        services = self.app.services

        def helper(message, done, failed):
            self.app.invoker.run(
                lambda: services.change_helper(
                    run_id,
                    "Ägaren har testat resultatet av körningen och överväger "
                    "att begära en ändring av det.",
                    message,
                ),
                on_done=done,
                on_error=failed,
            )

        dialog = ChangeDialog(self, "Vad vill du ändra i resultatet?", helper=helper)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        change_text = dialog.change_text()
        if not change_text.strip():
            self.app.show_error("Ändringstext krävs", "Skriv vad du vill ändra.")
            return
        self._set_busy(True)
        self.app.invoker.run(
            lambda: services.request_result_change(
                run_id, services.actor_label(), change_text
            ),
            on_done=lambda _outcome: (
                self._set_busy(False),
                self.app.toast(
                    "Ändringen är registrerad — KIM OS planerar och bygger vidare autonomt."
                ),
                self.app.refresh_now(),
                self.app.show_run(run_id),
            ),
            on_error=lambda msg, tech: (
                self._set_busy(False),
                self.app.show_error("Ändringen kunde inte startas", msg, tech),
            ),
        )
