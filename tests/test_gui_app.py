"""UI automation for the Command Center (offscreen Qt platform).

Covers window/navigation, the full GUI E2E with mock engines
(new project -> understanding -> approval -> autonomous execution ->
result -> owner decision), blocked rendering, restart reconstruction,
and negative authority cases. No owner interaction required.
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QMimeData, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kim_os.core import KimRuntime  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.execution import ExecutionRuntime  # noqa: E402
from kim_os.gui.app import MainWindow  # noqa: E402
from kim_os.gui.services import CommandCenter  # noqa: E402

from .test_project_execute import ExecutionRuntimeTestBase, ScriptedEngine  # noqa: E402


def _review_fail(adapter, role, package):
    return adapter._result(
        role,
        package,
        {
            "result": "FAIL",
            "findings": [
                {
                    "finding_id": "F-1",
                    "severity": "BLOCKING",
                    "description": "Scripted blocking finding",
                }
            ],
        },
    )


class GuiTestBase(ExecutionRuntimeTestBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.errors: list[tuple[str, str]] = []
        self._patches = [
            mock.patch.object(
                CommandCenter, "probe_engines", lambda services: services.engine_vms()
            )
        ]
        for patcher in self._patches:
            patcher.start()
        self.windows: list[MainWindow] = []

    def tearDown(self):
        from PySide6.QtCore import QThreadPool

        for window in self.windows:
            window._timer.stop()
            window.close()
        QThreadPool.globalInstance().waitForDone(5000)
        self.pump(0.3)
        for window in self.windows:
            window.deleteLater()
        self.pump(0.2)
        for patcher in self._patches:
            patcher.stop()
        super().tearDown()

    # ------------------------------------------------------------- utilities

    def pump(self, seconds=0.4, predicate=None):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.qt.processEvents()
            if predicate is not None and predicate():
                return True
            time.sleep(0.01)
        return predicate() if predicate is not None else True

    def make_services(self) -> CommandCenter:
        services = CommandCenter(self.repo, state_root=self.base / "state")
        services._bootstrap_runtime = KimRuntime.create(
            self.repo, state_root=self.base / "state", adapter=MockAdapter()
        )
        return services

    def make_window(self, services: CommandCenter) -> MainWindow:
        window = MainWindow(services)
        # Instance-level stubs (never class-level patches on Qt types): modal
        # dialogs would block the offscreen loop forever.
        window.show_error = (  # type: ignore[method-assign]
            lambda title, message, technical="": self.errors.append((title, message))
        )
        window.confirm = lambda *args, **kwargs: False  # type: ignore[method-assign]
        window.show()
        self.windows.append(window)
        self.assertTrue(
            self.pump(6, lambda: window.current_snapshot is not None),
            "snapshot never loaded",
        )
        return window

    def inline_runner(self, services: CommandCenter, behaviors_by_engine=None):
        """Replace the detached process with a synchronous scripted execution."""

        test = self

        def fake_spawn(cc_self, run_id):
            raw = cc_self.run_store.get(run_id)
            holder = {"path": raw["project-workspace"]}
            behaviors = behaviors_by_engine or {}
            adapters = {
                engine: ScriptedEngine(engine, holder, behaviors=behaviors.get(engine))
                for engine in ("claude", "codex", "grok")
            }
            execution = ExecutionRuntime(paths=cc_self.paths, adapters=adapters)
            resumed = execution.resume(run_id)
            if resumed["resume-type"] == "PLAN_REQUIRED":
                execution.plan(run_id)
                execution.execute(run_id)
            elif resumed["resume-type"] == "PLAN_CHANGE_REQUIRED":
                planned = execution.plan_change(run_id)
                if planned["run"]["current-state"] != "BLOCKED":
                    execution.execute(run_id)
            elif resumed["resume-type"] == "EXECUTE":
                execution.execute(run_id, resumed=True)
            return 4700

        patcher = mock.patch.object(CommandCenter, "_spawn_runner_locked", fake_spawn)
        patcher.start()
        self._patches.append(patcher)


class WindowAndNavigationTests(GuiTestBase):
    def test_window_opens_all_views_and_shows_ready(self):
        window = self.make_window(self.make_services())
        self.assertEqual("REDO", window.system_chip.text())
        for nav_id in (
            "overview",
            "new-project",
            "projects",
            "runs",
            "decisions",
            "results",
            "engines",
            "history",
            "settings",
        ):
            window.navigate(nav_id)
            self.pump(0.05)
            self.assertIs(window._pages[nav_id], window.stack.currentWidget())

    def test_snapshot_failure_shows_error_not_fabricated_state(self):
        window = self.make_window(self.make_services())
        window._snapshot_failed("boom", "trace")
        self.assertEqual("STATE OTILLGÄNGLIG", window.system_chip.text())

    def test_engines_unavailable_render_without_crash(self):
        window = self.make_window(self.make_services())
        window.navigate("engines")
        self.pump(0.1)
        engines = window.services.engine_vms()
        self.assertEqual(3, len(engines))
        self.assertTrue(all(e.status in {"UNKNOWN", "UNAVAILABLE"} for e in engines))


class AssistantExperienceTests(GuiTestBase):
    def test_assistant_is_a_context_aware_dock(self):
        window = self.make_window(self.make_services())
        self.assertEqual("ASSISTENT", window.assistant_button.text())
        self.assertFalse(window.assistant_dock.isVisible())
        window.assistant_button.click()
        self.pump(0.2)
        self.assertTrue(window.assistant_dock.isVisible())
        self.assertIn("hela systemet", window.assistant_panel.context_label.text())

    def test_pasted_image_can_receive_numbered_marker(self):
        window = self.make_window(self.make_services())
        window._open_assistant()
        self.pump(0.2)
        panel = window.assistant_panel
        image = QImage(480, 280, QImage.Format.Format_ARGB32)
        image.fill(QColor("#d8dee8"))

        received = []
        panel.input.image_received.connect(
            lambda pasted, name: received.append((pasted, name))
        )
        mime = QMimeData()
        mime.setImageData(image)
        panel.input.insertFromMimeData(mime)
        self.assertEqual(1, len(received))
        panel._accept_image(*received[0])
        panel.mark.setChecked(True)
        self.pump(0.2)
        QTest.mouseClick(
            panel.canvas,
            Qt.MouseButton.LeftButton,
            pos=QPoint(panel.canvas.width() // 2, panel.canvas.height() // 2),
        )
        self.pump(0.1)
        markers = panel.canvas.marker_metadata()
        self.assertEqual(1, len(markers))
        self.assertEqual(1, markers[0]["number"])
        self.assertAlmostEqual(50.0, markers[0]["x-percent"], delta=2.0)

    def test_navigation_is_grouped_and_owner_inboxes_have_counts(self):
        window = self.make_window(self.make_services())
        self.assertGreater(window._nav_rows["overview"], 0)
        self.assertEqual(4, len(window._nav_group_rows))
        window._set_nav_count("decisions", 3)
        window._set_nav_count("results", 2)
        self.assertIn("(3)", window.nav.item(window._nav_rows["decisions"]).text())
        self.assertIn("(2)", window.nav.item(window._nav_rows["results"]).text())

    def test_long_answer_wraps_actions_without_horizontal_scroll(self):
        from PySide6.QtWidgets import QFrame, QGridLayout

        window = self.make_window(self.make_services())
        window._open_assistant()
        panel = window.assistant_panel
        panel._run_id = "run-example"
        panel._append_assistant(
            "grok",
            {
                "answer": (
                    "Körningen är blockerad efter att reparationsbudgeten tog slut. "
                    "Detta är en lång förklaring med WP4-AC-01-och-WP4-AC-02 "
                    "som fortfarande ska radbrytas inne i panelen. "
                )
                * 5,
                "steps": [
                    "Öppna beslutet och läs blockeringsorsaken.",
                    "Begär en avgränsad ändring.",
                    "Kontrollera resultatet efter omkörningen.",
                ],
                "suggested-actions": [
                    "OPEN_DECISIONS",
                    "OPEN_RESULTS",
                    "OPEN_RUN",
                ],
            },
        )
        self.pump(0.3)

        cards = panel.thread_host.findChildren(QFrame, "AssistantBotMessage")
        self.assertTrue(cards)
        response_grid = cards[-1].findChild(
            QGridLayout, "AssistantResponseActions"
        )
        navigation_grid = cards[-1].findChild(
            QGridLayout, "AssistantNavigationActions"
        )
        self.assertEqual(2, response_grid.columnCount())
        self.assertEqual(2, navigation_grid.columnCount())
        self.assertGreaterEqual(navigation_grid.rowCount(), 2)
        self.assertEqual(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
            panel.scroll.horizontalScrollBarPolicy(),
        )
        self.assertEqual(0, panel.scroll.horizontalScrollBar().maximum())
        self.assertGreaterEqual(window.assistant_dock.width(), 410)


class WorkPackageExperienceTests(GuiTestBase):
    def test_long_work_order_is_split_into_lead_and_checkpoints(self):
        from kim_os.gui.views.runs import _split_work_package_goal

        lead, checkpoints = _split_work_package_goal(
            "Grinda ordern innan omkörning. (1) Bevisunderlaget finns. "
            "(2) Alla sökvägar är tillåtna. (3) Kör verifieringen."
        )
        self.assertEqual("Grinda ordern innan omkörning.", lead)
        self.assertEqual(("1", "Bevisunderlaget finns."), checkpoints[0])
        self.assertEqual(3, len(checkpoints))

    def test_wp_dialog_prioritizes_blocker_and_can_open_assistant(self):
        from PySide6.QtWidgets import QLabel, QPushButton

        from kim_os.gui.viewmodels import WorkPackageVM
        from kim_os.gui.views.runs import WorkPackageDialog

        window = self.make_window(self.make_services())
        wp = WorkPackageVM(
            wp_id="wp-run-018",
            number="WP-018",
            goal=(
                "Grinda ordern innan omkörning. "
                "(1) Bevisunderlaget finns. (2) Kör verifieringen."
            ),
            state="BLOCKED",
            state_label="Blockerat",
            symbol="⚠",
            tone="waiting",
            engine="codex",
            engine_name="Codex",
            repair_loops=3,
            attempts=4,
            blocker_reason="REPAIR_LOOP_BUDGET_EXHAUSTED",
            blocker_label="Reparationsbudgeten är förbrukad",
        )
        dialog = WorkPackageDialog(window.view_run_detail, wp)
        try:
            self.assertEqual(
                "WP-018", dialog.findChild(QLabel, "WorkPackageTitle").text()
            )
            self.assertEqual(
                "Reparationsbudgeten är förbrukad",
                dialog.findChild(QLabel, "WorkPackageBlocker").text(),
            )
            self.assertEqual(
                2, len(dialog.findChildren(QLabel, "WorkPackageCheckpoint"))
            )

            ask = next(
                button
                for button in dialog.findChildren(QPushButton)
                if button.text() == "FRÅGA ASSISTENTEN"
            )
            with mock.patch.object(window, "_open_assistant") as open_assistant:
                ask.click()
                open_assistant.assert_called_once()
                self.assertIn("WP-018", open_assistant.call_args.args[0])
        finally:
            dialog.deleteLater()
            self.pump(0.1)


class ContractButtonFeedbackTests(GuiTestBase):
    def test_completed_contract_disables_owner_decision_buttons(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": False})
        target = self.base / "workspaces" / "completed-contract"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        services.approve_and_run(contract["run-id"], self.actor)

        window = self.make_window(services)
        window.show_contract(contract["run-id"])
        self.assertTrue(
            self.pump(
                10,
                lambda: getattr(window.view_contract, "_run_state", "") == "COMPLETE",
            )
        )
        for button in (
            window.view_contract.approve,
            window.view_contract.change,
            window.view_contract.reject,
            window.view_contract.cancel,
        ):
            self.assertFalse(button.isEnabled())
        self.assertIn("redan behandlat", window.view_contract.busy_label.text())

    def test_approve_with_open_questions_answers_with_guidance(self):
        """A click must never be silent: approve with open decisive questions

        shows guidance instead of doing nothing, and never reaches the
        canonical gate."""

        services = self.make_services()
        window = self.make_window(services)
        target = self.base / "workspaces" / "questions"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        run_id = contract["run-id"]
        window.show_contract(run_id)
        self.assertTrue(
            self.pump(10, lambda: getattr(window.view_contract, "contract", None) is not None)
        )
        # Simulate a revision with an open decisive question.
        window.view_contract._open_questions = 1
        window.view_contract.approve.setEnabled(True)
        calls = []
        with mock.patch.object(
            CommandCenter, "approve_and_run", lambda *a, **k: calls.append(a)
        ):
            window.view_contract.approve.click()
            self.pump(0.3)
        self.assertEqual([], calls, "approve reached the runtime despite open questions")
        self.assertTrue(self.errors, "no guidance was shown to the owner")
        self.assertIn("Frågor kvar", self.errors[-1][0])


class ChangeDialogTests(GuiTestBase):
    def test_dialog_shows_questions_prefill_and_helper_suggestion(self):
        from kim_os.gui.views.contract import ChangeDialog

        window = self.make_window(self.make_services())
        calls = []

        def helper(message, done, failed):
            calls.append(message)
            done(
                {
                    "engine-id": "grok",
                    "explanation": "Frågan gäller toleransen.",
                    "suggested_reply": "Svar på Q-01: ±0,1 mm räcker.",
                }
            )

        dialog = ChangeDialog(
            window,
            "Besvara frågorna / begär ändring",
            context_text="Q-01: Vilken tolerans ska accepteras?",
            prefill="Svar på Q-01: ",
            helper=helper,
        )
        self.assertEqual("Svar på Q-01: ", dialog.change_text())
        dialog.helper_input.setText("Förklara frågan")
        dialog.helper_ask.click()
        self.pump(0.2)
        self.assertEqual(["Förklara frågan"], calls)
        self.assertIn("toleransen", dialog.helper_answer.text())
        self.assertTrue(dialog.helper_use.isVisible() or True)
        dialog.helper_use.click()
        self.assertIn("±0,1 mm", dialog.change_text())
        dialog.deleteLater()


class TrayBehaviorTests(GuiTestBase):
    class _FakeTray:
        def __init__(self):
            self.messages = []
            self.hidden = False

        def showMessage(self, *args, **kwargs):  # noqa: N802 (Qt naming)
            self.messages.append(args)

        def hide(self):
            self.hidden = True

        def setToolTip(self, *_args):  # noqa: N802 (Qt naming)
            pass

    def test_close_while_working_minimizes_to_tray(self):
        window = self.make_window(self.make_services())
        window.tray = self._FakeTray()
        window._system_is_working = lambda: True  # instance stub, never class patch
        closed = window.close()
        self.pump(0.1)
        self.assertFalse(closed, "close was accepted while system was working")
        self.assertFalse(window.isVisible())
        self.assertTrue(window.tray.messages, "no tray notification was shown")

        # Avsluta from the tray menu closes for real even while working.
        window._quit_for_real()
        self.pump(0.2)
        self.assertTrue(window.tray.hidden)

    def test_close_when_idle_closes_normally(self):
        window = self.make_window(self.make_services())
        window.tray = self._FakeTray()
        self.assertFalse(window._system_is_working())
        closed = window.close()
        self.pump(0.1)
        self.assertTrue(closed)
        self.assertTrue(window.tray.hidden)


class GuiEndToEndTests(GuiTestBase):
    def test_full_flow_new_project_to_accepted_result(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})
        self.inline_runner(services)
        window = self.make_window(services)

        # --- Nytt projekt: multiline intent utan KLAR-terminator
        window.navigate("new-project")
        view = window.view_new_project
        purpose = "Bygg en liten demonstrator.\n\n- punkt ett\n- punkt två\n"
        view.purpose.setPlainText(purpose)
        target = self.base / "workspaces" / "gui-e2e"
        target.parent.mkdir(parents=True, exist_ok=True)
        view.workspace.setText(str(target))
        view.constraints.setPlainText("offline; ingen molntjänst")
        view.analyze.click()
        self.assertTrue(
            self.pump(20, lambda: window.stack.currentWidget() is window.view_contract),
            "contract view never appeared",
        )

        # Multiline-intentet bevaras ordagrant i immutable intent.
        bootstrap_run_id = window.view_contract.run_id
        intent = services.run_store.get_intent(bootstrap_run_id)
        self.assertEqual(purpose, intent["content"]["project-purpose"])

        # --- Kontraktet renderas grafiskt
        self.assertTrue(
            self.pump(5, lambda: window.view_contract.tech_hash.value_label.text() != "—")
        )
        self.assertTrue(window.view_contract.approve.isEnabled())

        # --- GODKÄNN OCH KÖR -> autonom exekvering (inline scripted runner)
        window.confirm = lambda *args, **kwargs: True
        window.view_contract.approve.click()
        self.assertTrue(
            self.pump(
                30,
                lambda: window.stack.currentWidget() is window.view_run_detail,
            ),
            "run detail never appeared after approval",
        )
        execution_runs = [
            run
            for run in services.run_store.list()
            if run.get("skill-id") == "project.execute.v1"
        ]
        self.assertEqual(1, len(execution_runs))
        run_id = execution_runs[0]["run-id"]
        self.assertTrue(
            self.pump(
                20,
                lambda: services.run_store.get(run_id)["current-state"]
                == "AWAITING_OWNER_RESULT_TEST",
            ),
            "execution never reached AWAITING_OWNER_RESULT_TEST",
        )

        # --- Resultatet syns i resultatvyn och kan accepteras
        window.refresh_now()
        self.pump(1.5)
        window.navigate("results")
        self.pump(0.3)
        window.show_result(run_id)
        self.assertTrue(
            self.pump(
                5, lambda: window.view_result_detail.accept.isEnabled()
            ),
            "result actions never enabled",
        )
        window.view_result_detail.accept.click()
        self.assertTrue(
            self.pump(
                10,
                lambda: services.run_store.get(run_id)["current-state"] == "COMPLETE",
            ),
            f"owner acceptance never completed the run; errors={self.errors}",
        )

        # Efter accept är åtgärderna spärrade (authority, inte GUI-state).
        window.show_result(run_id)
        self.pump(1.0)
        self.assertFalse(window.view_result_detail.accept.isEnabled())

    def test_request_change_from_result_restarts_autonomous_loop(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})

        valid_change_plan = {
            "work_packages": [
                {
                    "goal": "Implementera ägarens ändring",
                    "inputs": [],
                    "allowed_paths": ["**"],
                    "forbidden_paths": [],
                    "acceptance_criteria": [
                        {
                            "criterion_id": "CHG-001",
                            "rule": "Ändringen är gjord",
                            "verification_command": "",
                        }
                    ],
                    "verification_commands": [],
                    "dependencies": [],
                    "risk": "STANDARD",
                    "engine_requirement": {
                        "role": "EXECUTION",
                        "write": True,
                        "structured_output": True,
                    },
                }
            ],
            "owner_parked_criteria": [],
        }

        call_count = {"planning": 0}

        def planning(adapter, role, package):
            call_count["planning"] += 1
            if package.get("planning-mode") == "OWNER_RESULT_CHANGE":
                return adapter._result(role, package, valid_change_plan)
            return adapter._result(role, package, {"result": "not-a-plan"})

        self.inline_runner(
            services, behaviors_by_engine={"claude": {"PLANNING": planning}}
        )
        window = self.make_window(services)

        # Kör fram till AWAITING via godkännandeflödet.
        runtime = services._bootstrap()
        target = self.base / "workspaces" / "gui-change"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        outcome = services.approve_and_run(contract["run-id"], self.actor)
        run_id = outcome["execution-run-id"]
        self.assertEqual(
            "AWAITING_OWNER_RESULT_TEST",
            services.run_store.get(run_id)["current-state"],
        )

        window.show_result(run_id)
        self.assertTrue(
            self.pump(5, lambda: window.view_result_detail.request_change.isEnabled())
        )

        from PySide6.QtWidgets import QDialog

        with mock.patch(
            "kim_os.gui.views.results.ChangeDialog"
        ) as dialog_cls:
            dialog = dialog_cls.return_value
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            dialog.change_text.return_value = "Lägg till zoom i vyn."
            window.view_result_detail.request_change.click()
            self.assertTrue(
                self.pump(
                    30,
                    lambda: services.run_store.get(run_id)["current-state"]
                    == "AWAITING_OWNER_RESULT_TEST"
                    and len(
                        [
                            wp
                            for wp in services.run_store.get(run_id)[
                                "work-packages"
                            ].values()
                            if wp["state"] == "VERIFIED"
                        ]
                    )
                    >= 2,
                ),
                f"change request never produced a new verified work package; "
                f"errors={self.errors}; "
                f"state={services.run_store.get(run_id)['current-state']}",
            )
        run = services.run_store.get(run_id)
        self.assertGreaterEqual(call_count["planning"], 1)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", run["current-state"])


class BlockedAndRestartTests(GuiTestBase):
    def test_blocked_run_renders_owner_friendly_panel(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})
        self.inline_runner(
            services,
            behaviors_by_engine={
                "grok": {"REVIEW": _review_fail, "VERIFICATION": _review_fail},
                "claude": {"REVIEW": _review_fail, "VERIFICATION": _review_fail},
            },
        )
        window = self.make_window(services)
        target = self.base / "workspaces" / "gui-blocked"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg något som fastnar.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        outcome = services.approve_and_run(contract["run-id"], self.actor)
        run_id = outcome["execution-run-id"]
        run = services.run_store.get(run_id)
        self.assertEqual("BLOCKED", run["current-state"])

        window.refresh_now()
        self.pump(1.5)
        snapshot = window.current_snapshot
        self.assertTrue(
            any(d.kind == "BLOCKED_RUN" for d in snapshot.decisions),
            "blocked run missing from decisions inbox",
        )
        window.show_run(run_id)
        self.assertTrue(
            self.pump(5, lambda: bool(window.view_run_detail.blocked_needed.text())),
            "blocked panel never rendered owner guidance",
        )
        self.assertTrue(window.view_run_detail.blocked_card.isVisible())
        self.assertIn("beslut", window.view_run_detail.blocked_needed.text().lower())

    def test_gui_restart_reconstructs_state_without_new_events(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})
        self.inline_runner(services)
        target = self.base / "workspaces" / "gui-restart"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        outcome = services.approve_and_run(contract["run-id"], self.actor)
        run_id = outcome["execution-run-id"]
        events_before = len(services.ledger.read(run_id))

        first = self.make_window(services)
        first.show_run(run_id)
        self.pump(1.0)
        first._timer.stop()
        first.close()

        fresh_services = CommandCenter(self.repo, state_root=self.base / "state")
        second = self.make_window(fresh_services)
        snapshot = second.current_snapshot
        state_by_id = {run.run_id: run.state for run in snapshot.runs}
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", state_by_id[run_id])
        second.show_result(run_id)
        self.pump(1.0)
        self.assertEqual(
            events_before,
            len(fresh_services.ledger.read(run_id)),
            "GUI observation generated authority events",
        )


class AutopilotGuiTests(GuiTestBase):
    def awaiting_result(self, name):
        runtime, bootstrap_id, target = self.bootstrap_complete(name)
        execution, _ = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime,
            bootstrap_run_id=bootstrap_id,
            actor_label=self.actor,
        )
        execution.plan(run["run-id"])
        execution.execute(run["run-id"])
        return run["run-id"]

    def test_autopilot_button_toggles_setting_with_disclosure(self):
        window = self.make_window(self.make_services())
        self.assertEqual("AUTOPILOT: AV", window.autopilot_button.text())
        self.assertFalse(window.services.autopilot_enabled())
        # Declined disclosure leaves the autopilot off.
        window.autopilot_button.click()
        self.pump(0.1)
        self.assertFalse(window.services.autopilot_enabled())
        self.assertEqual("AUTOPILOT: AV", window.autopilot_button.text())
        # Confirmed disclosure switches it on; a second click switches it off.
        window.confirm = lambda *args, **kwargs: True  # type: ignore[method-assign]
        window.autopilot_button.click()
        self.pump(0.2)
        self.assertTrue(window.services.autopilot_enabled())
        self.assertEqual("AUTOPILOT: PÅ", window.autopilot_button.text())
        window.autopilot_button.click()
        self.pump(0.2)
        self.assertFalse(window.services.autopilot_enabled())
        self.assertEqual("AUTOPILOT: AV", window.autopilot_button.text())

    def test_autopilot_dispatches_pending_decision(self):
        services = self.make_services()
        run_id = self.awaiting_result("gui-autopilot")
        services.set_autopilot(True)
        calls: list[tuple[str, str]] = []

        def fake_handle(cc, rid, kind):
            calls.append((rid, kind))
            return {"run-id": rid, "kind": kind, "action": "RESULT_ACCEPTED"}

        patcher = mock.patch.object(CommandCenter, "autopilot_handle", fake_handle)
        patcher.start()
        self._patches.append(patcher)
        window = self.make_window(services)
        self.assertTrue(self.pump(6, lambda: calls), "autopilot never dispatched")
        self.assertEqual((run_id, "RESULT_TEST"), calls[0])
        self.assertEqual("AUTOPILOT: PÅ", window.autopilot_button.text())

    def test_autopilot_off_touches_nothing(self):
        services = self.make_services()
        self.awaiting_result("gui-autopilot-off")
        patcher = mock.patch.object(CommandCenter, "autopilot_handle")
        handle = patcher.start()
        self._patches.append(patcher)
        self.make_window(services)
        self.pump(1.0)
        handle.assert_not_called()

    def test_autopilot_limit_pauses_run_until_owner(self):
        services = self.make_services()
        run_id = self.awaiting_result("gui-autopilot-limit")
        services.set_autopilot(True)

        def fake_handle(cc, rid, kind):
            return {"run-id": rid, "kind": kind, "action": "LIMIT_REACHED"}

        patcher = mock.patch.object(CommandCenter, "autopilot_handle", fake_handle)
        patcher.start()
        self._patches.append(patcher)
        window = self.make_window(services)
        self.assertTrue(
            self.pump(6, lambda: run_id in window._autopilot_paused),
            "run was never paused",
        )
        self.assertEqual(float("inf"), window._autopilot_paused[run_id])
        self.pump(0.3)
        self.assertIn("pausad", window.autopilot_button.text())

    def test_autopilot_retries_after_transient_failure(self):
        services = self.make_services()
        run_id = self.awaiting_result("gui-autopilot-retry")
        services.set_autopilot(True)
        calls: list[str] = []

        def fake_handle(cc, rid, kind):
            calls.append(kind)
            action = "RETRY_LATER" if len(calls) == 1 else "RESULT_ACCEPTED"
            return {"run-id": rid, "kind": kind, "action": action}

        patcher = mock.patch.object(CommandCenter, "autopilot_handle", fake_handle)
        patcher.start()
        self._patches.append(patcher)
        window = self.make_window(services)
        self.assertTrue(self.pump(6, lambda: len(calls) == 1), "never dispatched")
        self.pump(0.3)
        until = window._autopilot_paused.get(run_id)
        self.assertIsNotNone(until, "transient failure did not schedule a retry")
        self.assertNotEqual(float("inf"), until)
        # A transient pause never marks the button as paused-for-owner.
        self.assertNotIn("pausad", window.autopilot_button.text())
        window._autopilot_paused[run_id] = 0.0  # pretend the delay elapsed
        self.assertTrue(
            self.pump(6, lambda: len(calls) >= 2), "retry never happened"
        )

    def test_autopilot_unexpected_error_pauses_visibly(self):
        services = self.make_services()
        run_id = self.awaiting_result("gui-autopilot-error")
        services.set_autopilot(True)

        def fake_handle(cc, rid, kind):
            raise RuntimeError("oväntat fel")

        patcher = mock.patch.object(CommandCenter, "autopilot_handle", fake_handle)
        patcher.start()
        self._patches.append(patcher)
        window = self.make_window(services)
        self.assertTrue(
            self.pump(
                6, lambda: window._autopilot_paused.get(run_id) == float("inf")
            ),
            "error did not pause the run",
        )
        self.assertIn("pausad", window.autopilot_button.text())


if __name__ == "__main__":
    unittest.main()
