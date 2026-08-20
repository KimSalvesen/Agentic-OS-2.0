"""Projekt: alla projekt grupperade på projektrot, med projektsida."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QWidget

from ..viewmodels import ProjectVM, SnapshotVM, format_datetime
from ..widgets import Card, KeyValueRow, StatusChip, hbox, vbox


class ProjectsView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._last_key: tuple | None = None
        outer = vbox(self, margin=24, spacing=12)
        self.empty = QLabel("Inga projekt ännu. Skapa ett under Nytt projekt.")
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
            (
                project.workspace,
                project.latest_run.state if project.latest_run else "",
                len(project.runs),
                project.open_decisions,
            )
            for project in snapshot.projects
        )
        if key == self._last_key:
            return
        self._last_key = key
        while self.cards_box.count():
            item = self.cards_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        projects = list(snapshot.projects)
        self.empty.setVisible(not projects)
        palette = self.app.palette_map
        for project in projects:
            card = Card(clickable=True)
            head = hbox()
            name = QLabel(project.name)
            name.setObjectName("H2")
            latest = project.latest_run
            chip = StatusChip(
                latest.state_label if latest else "TOM", project.tone, palette
            )
            head.addWidget(name)
            head.addStretch(1)
            head.addWidget(chip)
            card.box.addLayout(head)
            info = QLabel(
                f"{project.workspace}  ·  {len(project.runs)} körning(ar)"
                + (f"  ·  {project.open_decisions} väntande beslut" if project.open_decisions else "")
            )
            info.setObjectName("Dim")
            info.setWordWrap(True)
            card.box.addWidget(info)
            card.clicked.connect(
                lambda workspace=project.workspace: self.app.show_project(workspace)
            )
            self.cards_box.addWidget(card)
        self.cards_box.addStretch(1)


class ProjectDetailView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.workspace: str | None = None
        self._project: ProjectVM | None = None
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
        self.chip = StatusChip("", "idle", app.palette_map)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.chip)
        box.addLayout(head)

        self.info_card = Card()
        self.info_path = KeyValueRow("Projektrot")
        self.info_state = KeyValueRow("Aktuell status")
        self.info_latest = KeyValueRow("Senaste körning")
        for row in (self.info_path, self.info_state, self.info_latest):
            self.info_card.box.addWidget(row)
        box.addWidget(self.info_card)

        actions = hbox(spacing=10)
        self.open_latest = QPushButton("ÖPPNA SENASTE KÖRNING")
        self.open_latest.setObjectName("Primary")
        self.request_change = QPushButton("BEGÄR ÄNDRING")
        self.request_change.setObjectName("Success")
        self.open_app = QPushButton("STARTA PROGRAMMET")
        self.open_folder = QPushButton("ÖPPNA PROJEKTMAPP")
        actions.addWidget(self.open_latest)
        actions.addWidget(self.request_change)
        actions.addWidget(self.open_app)
        actions.addWidget(self.open_folder)
        actions.addStretch(1)
        box.addLayout(actions)

        cleanup = hbox(spacing=10)
        self.archive_project = QPushButton("ARKIVERA PROJEKT")
        self.archive_project.setObjectName("Ghost")
        self.delete_project = QPushButton("TA BORT PROJEKTMAPP")
        self.delete_project.setObjectName("Danger")
        cleanup.addWidget(self.archive_project)
        cleanup.addWidget(self.delete_project)
        cleanup.addStretch(1)
        box.addLayout(cleanup)
        cleanup_note = QLabel(
            "Arkivering döljer projektet från arbetsvyerna — historik och kvitton "
            "finns kvar under Historik. Ta bort flyttar projektmappen till "
            "Papperskorgen (kan ångras där) och kräver att alla körningar är avslutade."
        )
        cleanup_note.setObjectName("Dim")
        cleanup_note.setWordWrap(True)
        box.addWidget(cleanup_note)

        history_title = QLabel("KÖRNINGSHISTORIK")
        history_title.setObjectName("Dim")
        box.addWidget(history_title)
        self.history_host = QWidget()
        self.history_box = vbox(self.history_host, margin=0, spacing=8)
        box.addWidget(self.history_host)
        box.addStretch(1)

        self.open_latest.clicked.connect(self._open_latest)
        self.request_change.clicked.connect(self._request_change)
        self.open_app.clicked.connect(self._open_app)
        self.open_folder.clicked.connect(self._open_folder)
        self.archive_project.clicked.connect(self._archive_project)
        self.delete_project.clicked.connect(self._delete_project)

    def load(self, workspace: str) -> None:
        self.workspace = workspace
        snapshot = self.app.current_snapshot
        if snapshot is None:
            return
        project = next(
            (item for item in snapshot.projects if item.workspace == workspace), None
        )
        if project is None:
            self.app.show_error("Projektet hittades inte", workspace)
            return
        self._project = project
        palette = self.app.palette_map
        self.title.setText(project.name)
        latest = project.latest_run
        self.chip.set_palette(palette)
        self.chip.set_status(latest.state_label if latest else "TOM", project.tone)
        self.info_path.set_value(project.workspace)
        self.info_state.set_value(latest.state_label if latest else "—")
        self.info_latest.set_value(
            f"{latest.run_id}  ·  {format_datetime(latest.started_at)}" if latest else "—"
        )
        launcher = None
        if latest is not None:
            launcher = self.app.services.validated_launcher(
                {"project-workspace": project.workspace}
            )
        self.open_app.setVisible(bool(launcher))
        # Change requests on a completed project need its frozen contract on
        # disk and no run that is still active.
        has_package = (
            self.app.services.classify_workspace(project.workspace) == "KIM_PROJECT"
        )
        any_active = any(run.is_active for run in project.runs)
        self.request_change.setVisible(has_package and not any_active)

        while self.history_box.count():
            item = self.history_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for run in project.runs:
            card = Card(clickable=True)
            row = hbox()
            kind = "Bootstrap" if run.kind == "BOOTSTRAP" else "Exekvering"
            label = QLabel(f"{kind}  ·  {format_datetime(run.started_at)}")
            chip = StatusChip(run.state_label, run.tone, palette)
            row.addWidget(label)
            row.addStretch(1)
            row.addWidget(chip)
            card.box.addLayout(row)
            run_id = run.run_id
            is_result = run.kind == "EXECUTION" and run.state == "AWAITING_OWNER_RESULT_TEST"
            card.clicked.connect(
                lambda rid=run_id, res=is_result: (
                    self.app.show_result(rid) if res else self.app.show_run(rid)
                )
            )
            self.history_box.addWidget(card)

    def _open_latest(self) -> None:
        if self._project and self._project.latest_run:
            run = self._project.latest_run
            if run.kind == "EXECUTION" and run.state == "AWAITING_OWNER_RESULT_TEST":
                self.app.show_result(run.run_id)
            else:
                self.app.show_run(run.run_id)

    def _open_app(self) -> None:
        if not self._project:
            return
        try:
            self.app.services.open_launcher({"project-workspace": self._project.workspace})
        except Exception as exc:
            self.app.show_error("Programmet kunde inte startas", str(exc))

    def _open_folder(self) -> None:
        if not self._project:
            return
        try:
            self.app.services.open_folder(self._project.workspace)
        except Exception as exc:
            self.app.show_error("Mappen kunde inte öppnas", str(exc))

    def _request_change(self) -> None:
        if not self._project:
            return
        from .contract import ChangeDialog
        from PySide6.QtWidgets import QDialog

        project = self._project
        services = self.app.services
        helper = None
        latest = project.latest_run
        if latest is not None:
            helper_run_id = latest.run_id
            subject = (
                f"Ägaren vill begära en ändring i projektet {project.name} "
                f"(senaste körning: {latest.state})."
            )

            def helper(message, done, failed):
                self.app.invoker.run(
                    lambda: services.change_helper(helper_run_id, subject, message),
                    on_done=done,
                    on_error=failed,
                )

        dialog = ChangeDialog(self, "Vad vill du ändra i projektet?", helper=helper)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        change_text = dialog.change_text()
        if not change_text.strip():
            self.app.show_error("Ändringstext krävs", "Skriv vad du vill ändra.")
            return
        self.app.invoker.run(
            lambda: services.request_project_change(
                project.workspace, services.actor_label(), change_text
            ),
            on_done=lambda run: (
                self.app.toast(
                    "Ändringen är registrerad — KIM OS planerar och bygger autonomt."
                ),
                self.app.refresh_now(),
                self.app.show_run(run["run-id"]),
            ),
            on_error=lambda msg, tech: self.app.show_error(
                "Ändringen kunde inte startas", msg, tech
            ),
        )

    def _archive_project(self) -> None:
        if not self._project:
            return
        project = self._project
        if not self.app.confirm(
            "ARKIVERA PROJEKT",
            f"Alla avslutade körningar för {project.name} döljs från arbetsvyerna. "
            "Historik, kvitton och händelseloggar finns kvar under Historik. "
            "Projektmappen på disk rörs inte. Fortsätt?",
        ):
            return
        services = self.app.services
        self.app.invoker.run(
            lambda: services.archive_project(project.workspace, services.actor_label()),
            on_done=lambda count: (
                self.app.toast(f"{count} körning(ar) arkiverades."),
                self.app.refresh_now(),
                self.app.navigate("projects"),
            ),
            on_error=lambda msg, tech: self.app.show_error(
                "Kunde inte arkivera projektet", msg, tech
            ),
        )

    def _delete_project(self) -> None:
        if not self._project:
            return
        project = self._project
        if not self.app.confirm(
            "TA BORT PROJEKTMAPP",
            f"Mappen\n\n{project.workspace}\n\nflyttas till Papperskorgen och kan "
            "återställas därifrån. Körningshistoriken i KIM OS arkiveras men "
            "raderas aldrig. Alla körningar måste vara avslutade. Fortsätt?",
        ):
            return
        services = self.app.services
        self.app.invoker.run(
            lambda: services.delete_project_folder(
                project.workspace, services.actor_label()
            ),
            on_done=lambda path: (
                self.app.toast(f"Projektmappen flyttades till Papperskorgen: {path}"),
                self.app.refresh_now(),
                self.app.navigate("projects"),
            ),
            on_error=lambda msg, tech: self.app.show_error(
                "Kunde inte ta bort projektmappen", msg, tech
            ),
        )
