"""Aktiva körningar: lista, run-detaljer, arbetspaket, agenter, händelser."""

from __future__ import annotations

import re

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..services import RunDetail
from ..viewmodels import RunVM, WorkPackageVM, format_age, format_datetime
from ..widgets import (
    AgentPanel,
    Card,
    Disclosure,
    KeyValueRow,
    StatusChip,
    Timeline,
    WorkPackageList,
    hbox,
    selectable,
    vbox,
)


_NUMBERED_CHECKPOINT = re.compile(r"(?:^|\s)\((\d{1,2})\)\s+")


def _split_work_package_goal(goal: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Split planner prose into its lead and explicit ``(n)`` checkpoints."""

    normalized = re.sub(r"\s+", " ", goal or "").strip()
    matches = list(_NUMBERED_CHECKPOINT.finditer(normalized))
    if not matches:
        return normalized, ()

    lead = normalized[: matches[0].start()].strip()
    checkpoints: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(normalized)
        body = normalized[match.end() : end].strip()
        if body:
            checkpoints.append((match.group(1), body))
    return lead, tuple(checkpoints)


class RunsView(QWidget):
    """Kortlista över alla aktiva körningar."""

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._last_key: tuple | None = None
        outer = vbox(self, margin=24, spacing=12)
        self.empty = QLabel("Inga aktiva körningar.")
        self.empty.setObjectName("Dim")
        outer.addWidget(self.empty)
        self.cards_host = QWidget()
        self.cards_box = vbox(self.cards_host, margin=0, spacing=10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.cards_host)
        outer.addWidget(scroll, 1)

    def refresh(self, snapshot) -> None:
        key = tuple(
            (run.run_id, run.state, run.updated_at, run.progress_text)
            for run in snapshot.active_runs
        )
        if key == self._last_key:
            return
        self._last_key = key
        while self.cards_box.count():
            item = self.cards_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        active = list(snapshot.active_runs)
        self.empty.setVisible(not active)
        palette = self.app.palette_map
        for run in active:
            card = Card(clickable=True)
            head = hbox()
            name = QLabel(run.project_name)
            name.setObjectName("H2")
            chip = StatusChip(run.state_label, run.tone, palette)
            head.addWidget(name)
            head.addStretch(1)
            head.addWidget(chip)
            card.box.addLayout(head)
            info_parts = [
                "Bootstrap" if run.kind == "BOOTSTRAP" else "Autonom exekvering",
                run.progress_text,
                f"Tid: {run.elapsed}",
            ]
            info = QLabel("  ·  ".join(part for part in info_parts if part))
            info.setObjectName("Dim")
            card.box.addWidget(info)
            last = QLabel(f"Senaste händelse: {run.last_event_label}")
            last.setWordWrap(True)
            card.box.addWidget(last)
            run_id = run.run_id
            card.clicked.connect(lambda rid=run_id: self.app.show_run(rid))
            self.cards_box.addWidget(card)
        self.cards_box.addStretch(1)


class WorkPackageDialog(QDialog):
    """Skannbara arbetspaketdetaljer med full spårbarhet vid behov."""

    def __init__(self, parent: QWidget, wp: WorkPackageVM) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{wp.number} — detaljer")
        self.setMinimumSize(680, 500)
        self.resize(760, 640)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 18, 18, 14)
        box.setSpacing(12)

        head = hbox()
        heading = QVBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(2)
        eyebrow = QLabel("ARBETSPAKET")
        eyebrow.setObjectName("Dim")
        title = QLabel(wp.number)
        title.setObjectName("WorkPackageTitle")
        heading.addWidget(eyebrow)
        heading.addWidget(title)
        head.addLayout(heading)
        head.addStretch(1)
        app = getattr(parent, "app", None)
        palette = getattr(app, "palette_map", {})
        head.addWidget(StatusChip(f"{wp.symbol} {wp.state_label}", wp.tone, palette))
        box.addLayout(head)

        scroll = QScrollArea()
        scroll.setObjectName("WorkPackageScroll")
        scroll.setWidgetResizable(True)
        content = QWidget()
        content_box = vbox(content, margin=0, spacing=10)
        scroll.setWidget(content)
        box.addWidget(scroll, 1)

        if wp.state == "BLOCKED" or wp.blocker_label:
            blocked = Card()
            blocked.setObjectName("BlockedCard")
            blocked_title = QLabel("VARFÖR DET STANNADE")
            blocked_title.setObjectName("H2")
            blocked.box.addWidget(blocked_title)
            reason = QLabel(wp.blocker_label or "Arbetspaketet är blockerat.")
            reason.setObjectName("WorkPackageBlocker")
            reason.setWordWrap(True)
            selectable(reason)
            blocked.box.addWidget(reason)
            tried = QLabel(
                f"Försökt: {wp.attempts} körning(ar) · "
                f"{wp.repair_loops} reparationsloop(ar)"
            )
            tried.setObjectName("Dim")
            blocked.box.addWidget(tried)
            content_box.addWidget(blocked)

        overview = Card()
        overview_title = QLabel("ÖVERSIKT")
        overview_title.setObjectName("H2")
        overview.box.addWidget(overview_title)
        for key, value in (
            ("Motor", wp.engine_name),
            ("Startad", format_datetime(wp.started_at)),
            ("Avslutad", format_datetime(wp.ended_at)),
            ("Försök", str(wp.attempts)),
            ("Reparationsloopar", str(wp.repair_loops)),
        ):
            overview.box.addWidget(KeyValueRow(key, value))
        content_box.addWidget(overview)

        lead, checkpoints = _split_work_package_goal(wp.goal)
        assignment = Card()
        assignment_title = QLabel("UPPDRAG")
        assignment_title.setObjectName("H2")
        assignment.box.addWidget(assignment_title)
        assignment_text = QLabel(lead or "Ingen uppdragsbeskrivning sparades.")
        assignment_text.setObjectName("WorkPackageLead")
        assignment_text.setWordWrap(True)
        selectable(assignment_text)
        assignment.box.addWidget(assignment_text)
        if checkpoints:
            points = Disclosure(f"Visa {len(checkpoints)} kontrollpunkter")
            points.setObjectName("WorkPackageCheckpoints")
            for number, checkpoint in checkpoints:
                point = QLabel(f"{number}.  {checkpoint}")
                point.setObjectName("WorkPackageCheckpoint")
                point.setWordWrap(True)
                selectable(point)
                points.content_box.addWidget(point)
            assignment.box.addWidget(points)
        content_box.addWidget(assignment)

        tech = Disclosure("Visa tekniska detaljer")
        tech.content_box.addWidget(KeyValueRow("WP id", wp.wp_id))
        tech.content_box.addWidget(
            KeyValueRow("Tillåtna sökvägar", "\n".join(wp.allowed_paths) or "—")
        )
        tech.content_box.addWidget(
            KeyValueRow(
                "Verifieringskommandon", "\n".join(wp.verification_commands) or "—"
            )
        )
        if wp.last_result:
            summary = str(wp.last_result.get("status", ""))
            tech.content_box.addWidget(KeyValueRow("Senaste resultat", summary))
        if wp.last_review:
            review = f"{wp.last_review.get('engine-id', '')}: {wp.last_review.get('result', '')}"
            tech.content_box.addWidget(KeyValueRow("Senaste granskning", review))
        content_box.addWidget(tech)
        content_box.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Stäng")
        if app is not None and callable(getattr(app, "_open_assistant", None)):
            ask = buttons.addButton(
                "FRÅGA ASSISTENTEN", QDialogButtonBox.ButtonRole.ActionRole
            )
            ask.clicked.connect(lambda: self._ask_assistant(app, wp))
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        box.addWidget(buttons)

    def _ask_assistant(self, app, wp: WorkPackageVM) -> None:
        state = wp.state_label.lower()
        reason = f" Blockeringsorsaken är: {wp.blocker_label}." if wp.blocker_label else ""
        app._open_assistant(
            f"Hjälp mig förstå {wp.number}, som är {state}.{reason}\n\n"
            "Sammanfatta vad arbetspaketet försöker göra och förklara nästa rimliga steg."
        )
        self.accept()


class RunDetailView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.run_id: str | None = None
        self._rendered_key: tuple | None = None
        self._action_busy = False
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
        self.state_chip = StatusChip("", "idle", app.palette_map)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.state_chip)
        box.addLayout(head)

        self.summary = QLabel("")
        self.summary.setObjectName("Dim")
        self.summary.setWordWrap(True)
        selectable(self.summary)
        box.addWidget(self.summary)

        self.blocked_card = QWidget()
        blocked_holder = vbox(self.blocked_card, margin=0, spacing=0)
        self._blocked_inner = Card()
        self._blocked_inner.setObjectName("BlockedCard")
        self.blocked_title = QLabel("KÖRNING BLOCKERAD")
        self.blocked_title.setObjectName("H2")
        self._blocked_inner.box.addWidget(self.blocked_title)
        self.blocked_what = QLabel("")
        self.blocked_what.setWordWrap(True)
        selectable(self.blocked_what)
        self.blocked_tried = QLabel("")
        self.blocked_tried.setWordWrap(True)
        selectable(self.blocked_tried)
        self.blocked_needed = QLabel("")
        self.blocked_needed.setWordWrap(True)
        selectable(self.blocked_needed)
        for heading, label in (
            ("VAD HAR HÄNT?", self.blocked_what),
            ("VAD HAR SYSTEMET REDAN PROVAT?", self.blocked_tried),
            ("VAD BEHÖVS FRÅN DIG?", self.blocked_needed),
        ):
            h = QLabel(heading)
            h.setObjectName("Dim")
            self._blocked_inner.box.addWidget(h)
            self._blocked_inner.box.addWidget(label)
        blocked_holder.addWidget(self._blocked_inner)
        self.blocked_card.setVisible(False)
        box.addWidget(self.blocked_card)

        body = hbox(spacing=12)
        left = QWidget()
        left_box = vbox(left, margin=0, spacing=8)
        self.wp_title = QLabel("ARBETSPAKET")
        self.wp_title.setObjectName("Dim")
        left_box.addWidget(self.wp_title)
        self.bootstrap_info = QLabel("")
        self.bootstrap_info.setWordWrap(True)
        selectable(self.bootstrap_info)
        self.bootstrap_info.setVisible(False)
        left_box.addWidget(self.bootstrap_info)
        self.wp_list = WorkPackageList(self._open_wp)
        self.wp_list.setMinimumHeight(260)
        left_box.addWidget(self.wp_list)
        right = QWidget()
        right_box = vbox(right, margin=0, spacing=8)
        self.agent_panel = AgentPanel()
        right_box.addWidget(self.agent_panel)
        self.heartbeat = QLabel("")
        self.heartbeat.setObjectName("Dim")
        right_box.addWidget(self.heartbeat)
        right_box.addStretch(1)
        body.addWidget(left, 3)
        body.addWidget(right, 2)
        box.addLayout(body)

        actions = hbox(spacing=10)
        self.contract_button = QPushButton("ÖPPNA KONTRAKTET")
        self.contract_button.setObjectName("Success")
        self.replan_button = QPushButton("PLANERA OM OCH FORTSÄTT")
        self.replan_button.setObjectName("Primary")
        self.resume_button = QPushButton("ÅTERUPPTA")
        self.resume_button.setObjectName("Primary")
        self.stop_button = QPushButton("STOPPA")
        self.stop_button.setObjectName("Warn")
        self.cancel_button = QPushButton("AVBRYT KÖRNINGEN")
        self.cancel_button.setObjectName("Danger")
        self.result_button = QPushButton("VISA RESULTAT")
        self.result_button.setObjectName("Success")
        self.archive_button = QPushButton("ARKIVERA")
        self.archive_button.setObjectName("Ghost")
        self.unarchive_button = QPushButton("ÅTERSTÄLL FRÅN ARKIV")
        self.unarchive_button.setObjectName("Ghost")
        actions.addWidget(self.contract_button)
        actions.addWidget(self.result_button)
        actions.addWidget(self.replan_button)
        actions.addWidget(self.resume_button)
        actions.addWidget(self.stop_button)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.archive_button)
        actions.addWidget(self.unarchive_button)
        actions.addStretch(1)
        box.addLayout(actions)

        self.timeline_disclosure = Disclosure("Visa händelser")
        self.timeline = Timeline()
        self.timeline.setMinimumHeight(220)
        self.timeline_disclosure.content_box.addWidget(self.timeline)
        box.addWidget(self.timeline_disclosure)

        tech = Disclosure("Visa tekniska detaljer")
        self.tech_run = KeyValueRow("Run id")
        self.tech_next = KeyValueRow("Next action")
        self.tech_workspace = KeyValueRow("Projektrot")
        self.tech_start = KeyValueRow("Starttid")
        for row in (self.tech_run, self.tech_next, self.tech_workspace, self.tech_start):
            tech.content_box.addWidget(row)
        box.addWidget(tech)
        box.addStretch(1)

        self.contract_button.clicked.connect(self._show_contract)
        self.result_button.clicked.connect(self._show_result)
        self.replan_button.clicked.connect(self._replan)
        self.resume_button.clicked.connect(self._resume)
        self.stop_button.clicked.connect(self._stop)
        self.cancel_button.clicked.connect(self._cancel)
        self.archive_button.clicked.connect(self._archive)
        self.unarchive_button.clicked.connect(self._unarchive)

    # ---------------------------------------------------------------- loading

    def load(self, run_id: str) -> None:
        self.run_id = run_id
        self.app.invoker.run(
            lambda: self.app.services.run_detail(run_id),
            on_done=self._render,
            on_error=lambda msg, tech: self.app.show_error(
                "Körningen kunde inte läsas", msg, tech
            ),
        )

    def refresh_if_current(self, run_id: str | None = None) -> None:
        """Follow live state while visible, but only reload on real change so

        the work-package list and timeline do not flicker every poll."""

        if not self.run_id or (run_id is not None and run_id != self.run_id):
            return
        snapshot = self.app.current_snapshot
        if snapshot is not None:
            current = next(
                (run for run in snapshot.runs if run.run_id == self.run_id), None
            )
            if current is not None:
                key = (current.updated_at, current.state, current.runner_heartbeat)
                if key == self._rendered_key:
                    return
        self.load(self.run_id)

    def _render(self, detail: RunDetail) -> None:
        run = detail.run
        if run.run_id != self.run_id:
            return  # stale async result after the owner navigated elsewhere
        self._rendered_key = (run.updated_at, run.state, run.runner_heartbeat)
        palette = self.app.palette_map
        self.title.setText(run.project_name)
        self.state_chip.set_palette(palette)
        self.state_chip.set_status(run.state_label, run.tone)
        parts = [
            "Autonom exekvering" if run.kind == "EXECUTION" else "Bootstrap",
            run.progress_text,
            f"Tid: {run.elapsed}",
            f"Nästa steg: {run.next_action_label}",
        ]
        self.summary.setText("  ·  ".join(part for part in parts if part))

        blocker = run.blocker
        self.blocked_card.setVisible(blocker is not None)
        if blocker is not None:
            self.blocked_what.setText(blocker.what_happened or blocker.reason_label)
            self.blocked_tried.setText(
                "\n".join(blocker.already_tried) or "Automatiska reparationsförsök, se händelser."
            )
            self.blocked_needed.setText(blocker.needed_from_owner)

        is_bootstrap = run.kind == "BOOTSTRAP"
        if is_bootstrap:
            # Bootstrap runs have no work packages; show the contract state
            # and the way forward instead of an empty panel.
            self.wp_title.setText("KONTRAKT")
            self.wp_list.setVisible(False)
            self.bootstrap_info.setVisible(True)
            if detail.contract is not None:
                questions = len(detail.contract.blocking_questions)
                lines = [f"Mål: {detail.contract.goal[:300]}"]
                lines.append(f"Revision: {detail.contract.revision}")
                if questions:
                    lines.append(
                        f"⚠ {questions} avgörande fråga(or) väntar på dina svar — "
                        "öppna kontraktet och svara via BEGÄR ÄNDRING."
                    )
                else:
                    lines.append("Inga öppna frågor.")
                self.bootstrap_info.setText("\n".join(lines))
            else:
                self.bootstrap_info.setText(
                    "Analysen har inte producerat något kontrakt ännu."
                )
        else:
            self.wp_title.setText("ARBETSPAKET")
            self.wp_list.setVisible(True)
            self.bootstrap_info.setVisible(False)
        self.wp_list.set_work_packages(list(run.work_packages), palette)
        working: dict[str, str] = {}
        for wp in run.work_packages:
            if wp.engine and wp.state in {"RUNNING", "TESTING", "REPAIRING", "REVIEWING"}:
                working[wp.engine] = f"{wp.number} — {wp.state_label.lower()}"
        self.agent_panel.set_engines(
            self.app.services.engine_vms(working=working), palette
        )
        if run.runner_active:
            self.heartbeat.setText(
                f"Övervakare aktiv  ·  heartbeat {format_age(run.runner_heartbeat)} sedan"
            )
        elif run.kind == "EXECUTION" and run.state in {"PLANNED", "RUNNING", "VERIFYING"}:
            self.heartbeat.setText("Ingen aktiv körningsprocess — ÅTERUPPTA för att fortsätta.")
        else:
            self.heartbeat.setText("")

        self.timeline.set_events(list(detail.events))
        if detail.events_error:
            self.timeline.clear()
            self.timeline.addItem(
                "Händelserna kunde inte läsas — ledgerfel. Se Visa tekniska detaljer."
            )
        self.tech_run.set_value(run.run_id)
        self.tech_next.set_value(run.next_action or "—")
        self.tech_workspace.set_value(run.workspace)
        self.tech_start.set_value(format_datetime(run.started_at))

        is_execution = run.kind == "EXECUTION"
        terminal = run.state in {"COMPLETE", "FAILED", "CANCELLED", "SUPERSEDED"}
        self.contract_button.setVisible(
            not is_execution and not terminal and detail.contract is not None
        )
        self.result_button.setVisible(
            is_execution and run.state == "AWAITING_OWNER_RESULT_TEST"
        )
        self.stop_button.setVisible(is_execution and not terminal and run.runner_active)
        self.cancel_button.setVisible(not terminal)
        can_resume = (
            is_execution
            and not terminal
            and not run.runner_active
            and run.state in {"APPROVED", "PLANNED", "RUNNING", "VERIFYING", "BLOCKED"}
        )
        self.resume_button.setVisible(can_resume)
        needs_owner = blocker is not None and blocker.needs_owner
        self.replan_button.setVisible(
            is_execution
            and not terminal
            and not run.runner_active
            and run.state == "BLOCKED"
            and needs_owner
        )
        self.archive_button.setVisible(terminal and not run.archived)
        self.unarchive_button.setVisible(run.archived)
        for button in (
            self.replan_button,
            self.resume_button,
            self.stop_button,
            self.cancel_button,
            self.archive_button,
            self.unarchive_button,
        ):
            button.setEnabled(not self._action_busy)
        if self.app.show_technical:
            for disclosure in (self.timeline_disclosure,):
                if not disclosure.toggle.isChecked():
                    disclosure.toggle.setChecked(True)

    # ---------------------------------------------------------------- actions

    def _open_wp(self, wp: WorkPackageVM) -> None:
        WorkPackageDialog(self, wp).exec()

    def _archive(self) -> None:
        if not self.run_id or self._action_busy:
            return
        if not self.app.confirm(
            "ARKIVERA",
            "Körningen döljs från arbetsvyerna men all historik, alla kvitton "
            "och hela händelseloggen finns kvar under Historik. Fortsätt?",
        ):
            return
        run_id = self.run_id
        services = self.app.services
        self._set_action_busy(True)
        self.app.invoker.run(
            lambda: services.archive_run(run_id, services.actor_label()),
            on_done=lambda _r: (
                self._set_action_busy(False),
                self.app.toast("Körningen arkiverades."),
                self.load(run_id),
                self.app.refresh_now(),
            ),
            on_error=lambda msg, tech: (
                self._set_action_busy(False),
                self.app.show_error("Kunde inte arkivera", msg, tech),
            ),
        )

    def _unarchive(self) -> None:
        if not self.run_id or self._action_busy:
            return
        run_id = self.run_id
        services = self.app.services
        self._set_action_busy(True)
        self.app.invoker.run(
            lambda: services.unarchive_run(run_id, services.actor_label()),
            on_done=lambda _r: (
                self._set_action_busy(False),
                self.app.toast("Körningen återställdes från arkivet."),
                self.load(run_id),
                self.app.refresh_now(),
            ),
            on_error=lambda msg, tech: (
                self._set_action_busy(False),
                self.app.show_error("Kunde inte återställa", msg, tech),
            ),
        )

    def _show_contract(self) -> None:
        if self.run_id:
            self.app.show_contract(self.run_id)

    def _show_result(self) -> None:
        if self.run_id:
            self.app.show_result(self.run_id)

    def _set_action_busy(self, busy: bool) -> None:
        self._action_busy = busy
        for button in (self.resume_button, self.stop_button, self.cancel_button):
            button.setEnabled(not busy)

    def _replan(self) -> None:
        """Owner decision on a blocked run: replan autonomously and continue.

        The instruction text is optional — an empty box means "replan from
        the blocker evidence alone"."""

        if not self.run_id or self._action_busy:
            return
        from .contract import ChangeDialog
        from PySide6.QtWidgets import QDialog

        run_id = self.run_id
        services = self.app.services

        def helper(message, done, failed):
            self.app.invoker.run(
                lambda: services.change_helper(
                    run_id,
                    "Ägarens körning är blockerad och ska planeras om. Ägaren "
                    "vill formulera en instruktion till omplaneringen.",
                    message,
                ),
                on_done=done,
                on_error=failed,
            )

        dialog = ChangeDialog(
            self,
            "Planera om — instruktion till planeringen (valfritt)",
            helper=helper,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        change_text = dialog.change_text()
        self._set_action_busy(True)
        self.app.invoker.run(
            lambda: services.replan_blocked_run(
                run_id, services.actor_label(), change_text
            ),
            on_done=lambda _outcome: (
                self._set_action_busy(False),
                self.app.toast(
                    "Beslutet är registrerat — KIM OS planerar om och fortsätter autonomt."
                ),
                self.load(run_id),
                self.app.refresh_now(),
            ),
            on_error=lambda msg, tech: (
                self._set_action_busy(False),
                self.app.show_error("Omplaneringen kunde inte startas", msg, tech),
            ),
        )

    def _resume(self) -> None:
        if not self.run_id or self._action_busy:
            return
        run_id = self.run_id
        services = self.app.services
        self._set_action_busy(True)
        self.app.invoker.run(
            lambda: services.resume_execution(run_id),
            on_done=lambda pid: (
                self._set_action_busy(False),
                self.app.toast(f"Körningen återupptas (process {pid})."),
                self.load(run_id),
            ),
            on_error=lambda msg, tech: (
                self._set_action_busy(False),
                self.app.show_error("Kunde inte återuppta", msg, tech),
            ),
        )

    def _stop(self) -> None:
        if not self.run_id or self._action_busy:
            return
        if not self.app.confirm(
            "STOPPA",
            "Körningen stoppas säkert och avslutas med CANCELLED. "
            "Redan verifierat arbete finns kvar i projektmappen. Fortsätt?",
        ):
            return
        run_id = self.run_id
        services = self.app.services
        self._set_action_busy(True)
        self.app.invoker.run(
            lambda: services.stop_execution(run_id, services.actor_label()),
            on_done=lambda _run: (
                self._set_action_busy(False),
                self.app.toast("Stopp begärt — körningen avslutas."),
                self.load(run_id),
            ),
            on_error=lambda msg, tech: (
                self._set_action_busy(False),
                self.app.show_error("Kunde inte stoppa", msg, tech),
            ),
        )

    def _cancel(self) -> None:
        if not self.run_id or self._action_busy:
            return
        if not self.app.confirm(
            "AVBRYT KÖRNINGEN",
            "Körningen avslutas med CANCELLED. Detta kan inte ångras. Fortsätt?",
        ):
            return
        run_id = self.run_id
        services = self.app.services

        def do_cancel():
            raw = services.run_store.get(run_id)
            if raw.get("skill-id") == "project.execute.v1":
                return services.stop_execution(run_id, services.actor_label())
            return services.cancel_bootstrap(run_id, services.actor_label())

        self._set_action_busy(True)
        self.app.invoker.run(
            lambda: do_cancel(),
            on_done=lambda _run: (
                self._set_action_busy(False),
                self.app.toast("Körningen avbröts."),
                self.load(run_id),
                self.app.refresh_now(),
            ),
            on_error=lambda msg, tech: (
                self._set_action_busy(False),
                self.app.show_error("Kunde inte avbryta", msg, tech),
            ),
        )
