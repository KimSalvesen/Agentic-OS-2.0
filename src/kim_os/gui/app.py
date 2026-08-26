"""Command Center main window: sidebar, navigation, polling, error surface.

The window is an observer: a poll timer reads canonical state through the
services layer in a worker thread and every view re-renders from the snapshot.
Closing the window never cancels an autonomous run — the detached runner and
the canonical stores carry the truth.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import texts, theme
from .services import CommandCenter
from .viewmodels import SnapshotVM
from .widgets import StatusChip, hbox, vbox
from .workers import Invoker
from .views.contract import ContractView
from .views.decisions import DecisionsView
from .views.engines import EnginesView
from .views.history import HistoryView
from .views.new_project import NewProjectView
from .views.overview import OverviewView
from .views.projects import ProjectDetailView, ProjectsView
from .views.results import ResultDetailView, ResultsView
from .views.runs import RunDetailView, RunsView
from .views.assistant import AssistantPanel

POLL_INTERVAL_MS = 2000
AUTOPILOT_RETRY_SECONDS = 180


class MainWindow(QMainWindow):
    def __init__(self, services: CommandCenter) -> None:
        super().__init__()
        self.services = services
        self.invoker = Invoker(self)
        self.current_snapshot: SnapshotVM | None = None
        self.current_engines = services.engine_vms()
        self._poll_inflight = False
        self._gui_prefs_path = services.paths.config / "gui.json"
        prefs = self._load_prefs()
        self.theme_name: str = prefs.get("theme", "dark")
        self.show_technical: bool = bool(prefs.get("show-technical", False))
        self.palette_map = theme.DARK if self.theme_name == "dark" else theme.LIGHT

        self.setWindowTitle(f"{texts.APP_TITLE} — Command Center")
        self.resize(1280, 820)
        self.setMinimumSize(1024, 680)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------------------------------------------------------- sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        side_box = QVBoxLayout(sidebar)
        side_box.setContentsMargins(16, 18, 16, 16)
        side_box.setSpacing(4)
        app_title = QLabel("KIM / CADCAM")
        app_title.setObjectName("AppTitle")
        app_subtitle = QLabel("AGENTIC OS · EXPERIMENTAL")
        app_subtitle.setObjectName("AppSubtitle")
        side_box.addWidget(app_title)
        side_box.addWidget(app_subtitle)
        side_box.addSpacing(14)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self._nav_ids: list[str] = []
        self._nav_rows: dict[str, int] = {}
        self._nav_id_by_row: dict[int, str] = {}
        self._nav_group_rows: list[int] = []
        for group, items in texts.NAV_GROUPS:
            group_item = QListWidgetItem(group)
            group_item.setFlags(Qt.ItemFlag.NoItemFlags)
            group_font = group_item.font()
            group_font.setBold(True)
            group_font.setPointSize(8)
            group_item.setFont(group_font)
            group_item.setForeground(QColor(self.palette_map["dim"]))
            self.nav.addItem(group_item)
            self._nav_group_rows.append(self.nav.count() - 1)
            for nav_id, label in items:
                self.nav.addItem(QListWidgetItem(label))
                row = self.nav.count() - 1
                self._nav_ids.append(nav_id)
                self._nav_rows[nav_id] = row
                self._nav_id_by_row[row] = nav_id
        self.nav.currentRowChanged.connect(self._nav_changed)
        side_box.addWidget(self.nav, 1)
        outer.addWidget(sidebar)

        # ------------------------------------------------------------- main
        main = QWidget()
        main_box = QVBoxLayout(main)
        main_box.setContentsMargins(0, 0, 0, 0)
        main_box.setSpacing(0)
        top = QFrame()
        top.setObjectName("TopBar")
        top.setFixedHeight(56)
        top_box = QHBoxLayout(top)
        top_box.setContentsMargins(24, 0, 24, 0)
        self.view_title = QLabel("Översikt")
        self.view_title.setObjectName("ViewTitle")
        self.system_chip = StatusChip("", "idle", self.palette_map)
        self._autopilot_busy = False
        # run-id -> monotonic time when the autopilot may try again;
        # float("inf") means paused until the owner intervenes.
        self._autopilot_paused: dict[str, float] = {}
        self.autopilot_button = QPushButton(texts.AUTOPILOT_OFF)
        self.autopilot_button.setObjectName("Ghost")
        self.autopilot_button.setCheckable(True)
        self.autopilot_button.clicked.connect(self._toggle_autopilot)
        self.assistant_button = QPushButton("ASSISTENT")
        self.assistant_button.setObjectName("Ghost")
        self.assistant_button.setCheckable(True)
        self.assistant_button.clicked.connect(self._toggle_assistant)
        top_box.addWidget(self.view_title)
        top_box.addStretch(1)
        top_box.addWidget(self.autopilot_button)
        top_box.addWidget(self.assistant_button)
        top_box.addWidget(self.system_chip)
        main_box.addWidget(top)

        self.stack = QStackedWidget()
        main_box.addWidget(self.stack, 1)
        outer.addWidget(main, 1)

        self.view_overview = OverviewView(self)
        self.view_new_project = NewProjectView(self)
        self.view_projects = ProjectsView(self)
        self.view_runs = RunsView(self)
        self.view_decisions = DecisionsView(self)
        self.view_results = ResultsView(self)
        self.view_engines = EnginesView(self)
        self.view_history = HistoryView(self)
        from .views.settings_view import SettingsView

        self.view_settings = SettingsView(self)
        self.view_contract = ContractView(self)
        self.view_run_detail = RunDetailView(self)
        self.view_result_detail = ResultDetailView(self)
        self.view_project_detail = ProjectDetailView(self)

        self._pages: dict[str, QWidget] = {
            "overview": self.view_overview,
            "new-project": self.view_new_project,
            "projects": self.view_projects,
            "runs": self.view_runs,
            "decisions": self.view_decisions,
            "results": self.view_results,
            "engines": self.view_engines,
            "history": self.view_history,
            "settings": self.view_settings,
            "contract": self.view_contract,
            "run-detail": self.view_run_detail,
            "result-detail": self.view_result_detail,
            "project-detail": self.view_project_detail,
        }
        for page in self._pages.values():
            self.stack.addWidget(page)

        self.assistant_panel = AssistantPanel(self)
        self.assistant_dock = QDockWidget("KIM-assistent", self)
        self.assistant_dock.setObjectName("AssistantDock")
        self.assistant_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.assistant_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.assistant_dock.setMinimumWidth(410)
        self.assistant_dock.setWidget(self.assistant_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.assistant_dock)
        self.assistant_dock.visibilityChanged.connect(
            self._assistant_visibility_changed
        )
        self.assistant_dock.hide()

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage(
            "Command Center visar kanonisk KIM OS-state. Autonoma körningar "
            "fortsätter även om fönstret stängs."
        )

        self.apply_theme()
        self._sync_autopilot_button(self.services.autopilot_enabled())
        self.navigate("overview")

        # System tray: closing the window while KIM OS works minimizes to the
        # tray instead of disappearing; the detached runs continue either way.
        self._force_quit = False
        self.tray: QSystemTrayIcon | None = None
        icon_path = self.services.repo_root / "assets" / "kim-os.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            tray_menu = QMenu()
            open_action = tray_menu.addAction("Öppna Command Center")
            open_action.triggered.connect(self._restore_from_tray)
            quit_action = tray_menu.addAction("Avsluta KIM OS")
            quit_action.triggered.connect(self._quit_for_real)
            self.tray.setContextMenu(tray_menu)
            self.tray.setToolTip(texts.APP_TITLE)
            self.tray.activated.connect(self._tray_activated)
            self.tray.show()

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._poll()
        self.invoker.run(self.services.probe_engines, on_done=self._engines_ready)

    # ------------------------------------------------------------------ prefs

    def _load_prefs(self) -> dict[str, Any]:
        try:
            return json.loads(self._gui_prefs_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_prefs(self) -> None:
        try:
            self._gui_prefs_path.write_text(
                json.dumps(
                    {"theme": self.theme_name, "show-technical": self.show_technical},
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def set_theme(self, name: str) -> None:
        self.theme_name = "light" if name == "light" else "dark"
        self.palette_map = theme.LIGHT if self.theme_name == "light" else theme.DARK
        self._save_prefs()
        self.apply_theme()
        if self.current_snapshot:
            self._distribute(self.current_snapshot)

    def set_show_technical(self, value: bool) -> None:
        self.show_technical = bool(value)
        self._save_prefs()

    def apply_theme(self) -> None:
        self.setStyleSheet(theme.stylesheet(self.palette_map))
        self.system_chip.set_palette(self.palette_map)
        for row in self._nav_group_rows:
            item = self.nav.item(row)
            if item is not None:
                item.setForeground(QColor(self.palette_map["dim"]))

    # ------------------------------------------------------------- navigation

    def _nav_changed(self, row: int) -> None:
        nav_id = self._nav_id_by_row.get(row)
        if nav_id:
            self._show_page(nav_id)

    def navigate(self, nav_id: str) -> None:
        if nav_id in self._nav_rows:
            self.nav.setCurrentRow(self._nav_rows[nav_id])
        else:
            self._show_page(nav_id)

    def _show_page(self, page_id: str) -> None:
        page = self._pages.get(page_id)
        if page is None:
            return
        titles = dict(texts.NAV_ITEMS)
        detail_titles = {
            "contract": "Förståelsekontrakt",
            "run-detail": "Körning",
            "result-detail": "Resultat",
            "project-detail": "Projekt",
        }
        self.view_title.setText(titles.get(page_id) or detail_titles.get(page_id, ""))
        self.stack.setCurrentWidget(page)
        if self.assistant_dock.isVisible():
            self.assistant_panel.refresh_context()
        if self.current_snapshot is not None and hasattr(page, "refresh"):
            page.refresh(self.current_snapshot)

    def show_contract(self, run_id: str) -> None:
        self._show_page("contract")
        self.view_contract.load(run_id)

    def show_run(self, run_id: str) -> None:
        self._show_page("run-detail")
        self.view_run_detail.load(run_id)

    def show_result(self, run_id: str) -> None:
        self._show_page("result-detail")
        self.view_result_detail.load(run_id)

    def show_project(self, workspace: str) -> None:
        self._show_page("project-detail")
        self.view_project_detail.load(workspace)

    # ---------------------------------------------------------------- polling

    def refresh_now(self) -> None:
        self._poll(force=True)

    def _poll(self, force: bool = False) -> None:
        if self._poll_inflight and not force:
            return
        self._poll_inflight = True
        # Generation counter: a forced poll may overlap an in-flight one, and
        # only the newest result may paint the window — an older snapshot
        # arriving late must never overwrite fresher state.
        self._snapshot_gen = getattr(self, "_snapshot_gen", 0) + 1
        generation = self._snapshot_gen
        self.invoker.run(
            self.services.snapshot,
            on_done=lambda snapshot: self._snapshot_ready(snapshot, generation),
            on_error=lambda msg, tech: self._snapshot_failed(msg, tech, generation),
        )

    def _snapshot_ready(self, snapshot: SnapshotVM, generation: int = 0) -> None:
        if generation and generation != getattr(self, "_snapshot_gen", 0):
            return
        self._poll_inflight = False
        self.current_snapshot = snapshot
        self._distribute(snapshot)

    def _snapshot_failed(
        self, _message: str, _technical: str, generation: int = 0
    ) -> None:
        # Store temporarily unavailable: keep the last snapshot; never guess.
        if generation and generation != getattr(self, "_snapshot_gen", 0):
            return
        self._poll_inflight = False
        self.system_chip.set_status("STATE OTILLGÄNGLIG", "error")

    def _distribute(self, snapshot: SnapshotVM) -> None:
        self.system_chip.set_palette(self.palette_map)
        self.system_chip.set_status(snapshot.system_status_label, snapshot.system_tone)
        if self.tray is not None:
            self.tray.setToolTip(
                f"{texts.APP_TITLE} — {snapshot.system_status_label}"
            )
        self._set_nav_count("runs", len(snapshot.active_runs))
        self._set_nav_count("decisions", len(snapshot.decisions))
        self._set_nav_count("results", len(snapshot.results_waiting))
        current = self.stack.currentWidget()
        for page in self._pages.values():
            if page is current and hasattr(page, "refresh"):
                page.refresh(snapshot)
        # The run-detail page follows live state while visible.
        if current is self.view_run_detail:
            self.view_run_detail.refresh_if_current()
        self._autopilot_tick(snapshot)

    def _engines_ready(self, engines) -> None:
        self.current_engines = engines
        if self.current_snapshot:
            self._distribute(self.current_snapshot)

    # -------------------------------------------------------------- autopilot

    def _sync_autopilot_button(self, enabled: bool) -> None:
        self.autopilot_button.setChecked(enabled)
        stuck = sum(
            1 for until in self._autopilot_paused.values() if until == float("inf")
        )
        if enabled and stuck:
            plural = "pausade" if stuck != 1 else "pausad"
            self.autopilot_button.setText(f"{texts.AUTOPILOT_ON} ({stuck} {plural})")
            self.autopilot_button.setToolTip(texts.AUTOPILOT_PAUSED_TOOLTIP)
        else:
            self.autopilot_button.setText(
                texts.AUTOPILOT_ON if enabled else texts.AUTOPILOT_OFF
            )
            self.autopilot_button.setToolTip("")

    def _toggle_autopilot(self) -> None:
        try:
            enabled = self.services.autopilot_enabled()
        except Exception as exc:
            self._sync_autopilot_button(False)
            self.show_error("Autopiloten kunde inte läsas", str(exc))
            return
        try:
            if enabled:
                self.services.set_autopilot(False)
                self.toast("Autopiloten är avstängd — besluten väntar på dig igen.")
            else:
                if not self.confirm("AUTOPILOT", texts.AUTOPILOT_DISCLOSURE):
                    self._sync_autopilot_button(False)
                    return
                self.services.set_autopilot(True)
                self._autopilot_paused.clear()
                self.toast(
                    "Autopiloten är PÅ — en AI svarar i ditt ställe tills du "
                    "stänger av den."
                )
        except Exception as exc:
            self.show_error("Autopiloten kunde inte ändras", str(exc))
        self._sync_autopilot_button(self.services.autopilot_enabled())
        self.refresh_now()

    def _autopilot_tick(self, snapshot: SnapshotVM) -> None:
        """One pending owner decision at a time goes to the autopilot."""

        try:
            enabled = self.services.autopilot_enabled()
        except Exception:
            return
        self._sync_autopilot_button(enabled)
        if not enabled or self._autopilot_busy:
            return
        now = time.monotonic()
        for decision in snapshot.decisions:
            until = self._autopilot_paused.get(decision.run_id)
            if until is not None:
                if now < until:
                    continue
                # Transient pause elapsed: try again.
                self._autopilot_paused.pop(decision.run_id, None)
            self._autopilot_dispatch(decision.run_id, decision.kind)
            break

    def _autopilot_dispatch(self, run_id: str, kind: str) -> None:
        self._autopilot_busy = True
        self.invoker.run(
            lambda: self.services.autopilot_handle(run_id, kind),
            on_done=self._autopilot_done,
            on_error=lambda msg, tech: self._autopilot_failed(run_id, msg),
        )

    def _autopilot_done(self, outcome: dict) -> None:
        self._autopilot_busy = False
        action = str(outcome.get("action", ""))
        run_id = str(outcome.get("run-id", ""))
        if run_id:
            if action == "LIMIT_REACHED":
                self._autopilot_paused[run_id] = float("inf")
            elif action == "RETRY_LATER":
                self._autopilot_paused[run_id] = (
                    time.monotonic() + AUTOPILOT_RETRY_SECONDS
                )
            elif action not in {"SUPERSEDED"}:
                # A real decision went through; forget any old pause.
                self._autopilot_paused.pop(run_id, None)
        self.toast(
            texts.AUTOPILOT_ACTION_LABELS.get(action, f"Autopiloten: {action}")
        )
        self.refresh_now()

    def _autopilot_failed(self, run_id: str, message: str) -> None:
        # Unexpected failure: no modal dialogs from the autopilot loop — pause
        # the run until the owner intervenes, and say so on the button.
        self._autopilot_busy = False
        self._autopilot_paused[run_id] = float("inf")
        self._sync_autopilot_button(True)
        self.toast(f"Autopiloten pausades för en körning: {message}")

    # -------------------------------------------------------------- assistant

    def _set_nav_count(self, nav_id: str, count: int) -> None:
        row = self._nav_rows.get(nav_id)
        if row is None:
            return
        label = dict(texts.NAV_ITEMS)[nav_id]
        item = self.nav.item(row)
        if item is not None:
            item.setText(f"{label}  ({count})" if count else label)

    def assistant_context(self) -> tuple[str | None, str]:
        """What the owner is looking at right now: (run_id | None, label)."""

        current = self.stack.currentWidget()
        for view, label in (
            (self.view_run_detail, "körning"),
            (self.view_result_detail, "resultat"),
            (self.view_contract, "kontrakt"),
        ):
            if current is view and getattr(view, "run_id", None):
                run_id = view.run_id
                try:
                    raw = self.services.run_store.get(run_id)
                    from .viewmodels import project_name_of

                    return run_id, f"{project_name_of(raw)} ({label})"
                except Exception:
                    return run_id, label
        if (
            self.current_snapshot is not None
            and self.current_snapshot.current_execution is not None
        ):
            run = self.current_snapshot.current_execution
            return run.run_id, f"{run.project_name} (pågående körning)"
        return None, "hela systemet"

    def _assistant_visibility_changed(self, visible: bool) -> None:
        self.assistant_button.setChecked(visible)
        if visible:
            self.assistant_panel.refresh_context()

    def _toggle_assistant(self) -> None:
        if self.assistant_dock.isVisible():
            self.assistant_dock.hide()
        else:
            self._open_assistant()

    def _open_assistant(self, prefill: str = "") -> None:
        self.assistant_panel.open_for_context(prefill)
        self.assistant_dock.show()
        preferred_width = min(520, max(410, self.width() // 3))
        self.resizeDocks(
            [self.assistant_dock],
            [preferred_width],
            Qt.Orientation.Horizontal,
        )
        self.assistant_dock.raise_()

    # ------------------------------------------------------------------ misc

    def toast(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    def confirm(self, title: str, message: str) -> bool:
        result = QMessageBox.question(
            self,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return result == QMessageBox.StandardButton.Yes

    def show_error(self, title: str, message: str, technical: str = "") -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(f"{title}\n\n{message}")
        if technical:
            box.setDetailedText(technical)
        ask_assistant = box.addButton(
            "FRÅGA ASSISTENTEN", QMessageBox.ButtonRole.ActionRole
        )
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is ask_assistant:
            self._open_assistant(
                "Jag fick detta fel i Command Center:\n\n"
                f"{title}\n{message}\n\n"
                "Förklara vad det betyder och vad jag bör göra härnäst."
            )

    # -------------------------------------------------------------- tray/close

    def _tray_activated(self, reason) -> None:
        if reason in {
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        }:
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_for_real(self) -> None:
        self._force_quit = True
        self.close()

    def _system_is_working(self) -> bool:
        snapshot = self.current_snapshot
        if snapshot is None:
            return False
        if snapshot.system_status == "WORKING":
            return True
        return self.view_new_project.busy or getattr(self.view_contract, "_busy", False)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        # While KIM OS works, closing minimizes to the tray instead of
        # disappearing; runs continue in the detached runner either way.
        if (
            not self._force_quit
            and self.tray is not None
            and self._system_is_working()
        ):
            event.ignore()
            self.hide()
            self.tray.showMessage(
                texts.APP_TITLE,
                "KIM OS arbetar vidare i bakgrunden. Klicka på ikonen för att "
                "öppna fönstret igen; Avsluta finns i högerklicksmenyn.",
                QSystemTrayIcon.MessageIcon.Information,
                6000,
            )
            return
        busy_work = None
        if self.view_new_project.busy:
            busy_work = "Projektanalysen"
        elif getattr(self.view_contract, "_busy", False):
            busy_work = "Kontraktsarbetet (godkännande eller ändring)"
        if busy_work:
            if not self.confirm(
                "Arbete pågår i detta fönster",
                f"{busy_work} pågår i detta fönster och kan avbrytas om du "
                "stänger nu; körningen kan senare återupptas från Väntande "
                "beslut eller Aktiva körningar.\n\nStänga ändå?",
            ):
                event.ignore()
                return
        if self.tray is not None:
            self.tray.hide()
        # Autonomous runs live in the detached runner process and continue.
        event.accept()
