"""Integration tests for the Command Center services layer (no Qt).

Covers canonical reads, owner-action forwarding, launcher validation,
receipt-integrity surfacing and the runner single-instance guard.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import KimRuntime  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.errors import InvalidTransitionError  # noqa: E402
from kim_os.gui.services import CommandCenter, RunnerAlreadyActive  # noqa: E402
from kim_os.util import utc_now, write_json_projection  # noqa: E402
from kim_os import exec_runner  # noqa: E402

from .test_project_execute import ExecutionRuntimeTestBase, ScriptedEngine  # noqa: E402


VALID_CHANGE_PLAN = {
    "work_packages": [
        {
            "goal": "Implementera ägarens ändring",
            "inputs": [],
            "allowed_paths": ["**"],
            "forbidden_paths": [],
            "acceptance_criteria": [
                {
                    "criterion_id": "CHG-001",
                    "rule": "Ändringen är implementerad",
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


def change_planning_behavior(adapter, role, package):
    return adapter._result(role, package, VALID_CHANGE_PLAN)


class ServicesTestBase(ExecutionRuntimeTestBase):
    def make_services(self) -> CommandCenter:
        services = CommandCenter(self.repo, state_root=self.base / "state")
        services._bootstrap_runtime = KimRuntime.create(
            self.repo, state_root=self.base / "state", adapter=MockAdapter()
        )
        return services

    def awaiting_result_run(self, name, services=None):
        """Bootstrap + scripted autonomous execution to AWAITING_OWNER_RESULT_TEST."""

        runtime, bootstrap_id, target = self.bootstrap_complete(name)
        execution, adapters = self.execution_runtime(runtime, target)
        run = execution.create_execution_run(
            bootstrap_runtime=runtime, bootstrap_run_id=bootstrap_id, actor_label=self.actor
        )
        execution.plan(run["run-id"])
        execution.execute(run["run-id"])
        return runtime, run["run-id"], target


class SnapshotTests(ServicesTestBase):
    def test_empty_state_snapshot(self):
        services = self.make_services()
        snapshot = services.snapshot()
        self.assertEqual("READY", snapshot.system_status)
        self.assertEqual(0, len(snapshot.runs))
        self.assertEqual(0, len(snapshot.decisions))

    def test_snapshot_shows_awaiting_result(self):
        services = self.make_services()
        self.awaiting_result_run("snap-await")
        snapshot = services.snapshot()
        self.assertEqual("WAITING_FOR_OWNER", snapshot.system_status)
        self.assertEqual(1, len(snapshot.results_waiting))
        self.assertEqual(1, len(snapshot.decisions))
        self.assertEqual("RESULT_TEST", snapshot.decisions[0].kind)

    def test_run_detail_includes_wps_events_and_receipt(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("snap-detail")
        detail = services.run_detail(run_id)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", detail.run.state)
        self.assertGreater(len(detail.run.work_packages), 0)
        self.assertGreater(len(detail.events), 5)
        self.assertIsNotNone(detail.receipt)
        self.assertEqual("PASS", detail.receipt.result)
        self.assertIsNotNone(detail.result)

    def test_corrupt_run_projection_does_not_break_snapshot(self):
        services = self.make_services()
        self.awaiting_result_run("snap-corrupt")
        bad_dir = services.paths.runs / "run-corrupt"
        bad_dir.mkdir(parents=True)
        (bad_dir / "run.json").write_text("{not json", encoding="utf-8")
        snapshot = services.snapshot()
        self.assertGreaterEqual(len(snapshot.runs), 1)


class LauncherValidationTests(ServicesTestBase):
    def test_launcher_found_only_at_workspace_root(self):
        services = self.make_services()
        workspace = self.base / "launcher-proj"
        (workspace / "sub").mkdir(parents=True)
        (workspace / "START-DEMO.cmd").write_text("@echo off\n", encoding="utf-8")
        (workspace / "sub" / "START-EVIL.cmd").write_text("@echo off\n", encoding="utf-8")
        raw = {"project-workspace": str(workspace)}
        found = services.validated_launcher(raw)
        self.assertIsNotNone(found)
        self.assertTrue(found.endswith("START-DEMO.cmd"))

    def test_launcher_prefers_primary_over_cli_variant(self):
        services = self.make_services()
        workspace = self.base / "launcher-pref"
        workspace.mkdir()
        (workspace / "START-DEMO-CLI.cmd").write_text("@echo off\n", encoding="utf-8")
        (workspace / "START-DEMO.cmd").write_text("@echo off\n", encoding="utf-8")
        found = services.validated_launcher({"project-workspace": str(workspace)})
        self.assertTrue(found.endswith("START-DEMO.cmd"))

    def test_no_launcher_without_start_file(self):
        services = self.make_services()
        workspace = self.base / "no-launcher"
        workspace.mkdir()
        (workspace / "app.cmd").write_text("@echo off\n", encoding="utf-8")
        self.assertIsNone(services.validated_launcher({"project-workspace": str(workspace)}))

    def test_no_launcher_for_missing_workspace(self):
        services = self.make_services()
        self.assertIsNone(
            services.validated_launcher({"project-workspace": str(self.base / "ghost")})
        )
        self.assertIsNone(services.validated_launcher({}))

    def test_open_launcher_refuses_without_validated_file(self):
        services = self.make_services()
        workspace = self.base / "refuse"
        workspace.mkdir()
        with self.assertRaises(Exception):
            services.open_launcher({"project-workspace": str(workspace)})


class ReceiptIntegrityTests(ServicesTestBase):
    def test_tampered_receipt_surfaces_integrity_fail(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("receipt-tamper")
        receipt_files = sorted(services.paths.receipts.glob(f"{run_id}/*.json"))
        self.assertTrue(receipt_files)
        record = json.loads(receipt_files[0].read_text(encoding="utf-8"))
        record["verification-result"] = "PASS_FORGED"
        receipt_files[0].write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )
        receipts = services.receipts()
        forged = [item for item in receipts if item.run_id == run_id]
        self.assertTrue(forged)
        self.assertEqual("FAIL", forged[0].integrity)


class OwnerActionTests(ServicesTestBase):
    def test_owner_result_decision_requires_awaiting_state(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("decide-accept")
        result = services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        self.assertEqual("COMPLETE", result["current-state"])
        with self.assertRaises(InvalidTransitionError):
            services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")

    def test_unknown_decision_is_refused(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("decide-bogus")
        with self.assertRaises(InvalidTransitionError):
            services.owner_result_decision(run_id, self.actor, "FORCE_PASS")

    def test_request_result_change_records_input_and_spawns_runner(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("change-flow")
        spawned = []
        with mock.patch.object(
            CommandCenter, "_spawn_runner_locked", lambda self, rid: spawned.append(rid) or 4711
        ):
            outcome = services.request_result_change(
                run_id, self.actor, "Lägg till zoom i kalibreringsvyn."
            )
        self.assertEqual([run_id], spawned)
        run = services.run_store.get(run_id)
        self.assertEqual("PLANNED", run["current-state"])
        self.assertEqual("PLAN_EXECUTION_CHANGE", run["next-action"])
        input_id = run.get("pending-change-input-id")
        self.assertTrue(input_id)
        stored = services.run_store.get_human_input(run_id, input_id)
        self.assertIn("zoom", stored["content"])

    def test_empty_change_text_is_refused(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("change-empty")
        with self.assertRaises(ValueError):
            services.request_result_change(run_id, self.actor, "   ")
        run = services.run_store.get(run_id)
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", run["current-state"])

    def test_plan_change_appends_work_packages_from_owner_text(self):
        runtime, run_id, target = self.awaiting_result_run("change-plan")
        execution, adapters = self.execution_runtime(
            runtime,
            target,
            behaviors_by_engine={"claude": {"PLANNING": change_planning_behavior}},
        )
        execution.request_result_change(run_id, self.actor, "Bygg ändringen.")
        before = len(execution.wp_store.list(run_id))
        outcome = execution.plan_change(run_id)
        self.assertEqual(1, len(outcome["new-work-packages"]))
        self.assertEqual(before + 1, len(execution.wp_store.list(run_id)))
        run = execution.run_store.get(run_id)
        self.assertEqual("PLANNED", run["current-state"])
        self.assertEqual("EXECUTE", run["next-action"])
        final = execution.execute(run_id)
        self.assertEqual(
            "AWAITING_OWNER_RESULT_TEST", final["run"]["current-state"]
        )

    def test_plan_change_fails_closed_to_blocked(self):
        runtime, run_id, target = self.awaiting_result_run("change-blocked")
        # Default scripted PLANNING output is invalid as a plan.
        execution, adapters = self.execution_runtime(runtime, target)
        execution.request_result_change(run_id, self.actor, "Otydlig ändring.")
        outcome = execution.plan_change(run_id)
        run = outcome["run"]
        self.assertEqual("BLOCKED", run["current-state"])
        self.assertEqual("CHANGE_PLAN_REJECTED", run["blocker"]["blocker-reason"])
        self.assertEqual("OWNER_DECISION_REQUIRED", run["next-action"])


class RunnerGuardTests(ServicesTestBase):
    def test_resume_refused_while_runner_active(self):
        import subprocess

        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("guard")
        services.owner_result_decision(run_id, self.actor, "REQUEST_CHANGE")
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            write_json_projection(
                exec_runner.runner_status_path(services.paths, run_id),
                {
                    "run-id": run_id,
                    "pid": sleeper.pid,
                    "phase": "EXECUTING",
                    "heartbeat-at": utc_now(),
                },
            )
            with self.assertRaises(RunnerAlreadyActive):
                services.resume_execution(run_id)
        finally:
            sleeper.kill()

    def test_stale_runner_status_does_not_block_resume(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("guard-stale")
        services.owner_result_decision(run_id, self.actor, "REQUEST_CHANGE")
        write_json_projection(
            exec_runner.runner_status_path(services.paths, run_id),
            {
                "run-id": run_id,
                "pid": 999999999,
                "phase": "EXECUTING",
                "heartbeat-at": utc_now(),
            },
        )
        # The real guard must run; only the process launch is faked, so a
        # regression that treats any status file as active is caught here.
        with mock.patch("kim_os.gui.services.subprocess.Popen") as popen:
            popen.return_value.pid = 4712
            self.assertEqual(4712, services.resume_execution(run_id))
            self.assertEqual(1, popen.call_count)
            arguments = popen.call_args.args[0]
            self.assertIn("kim_os.exec_runner", arguments)
            self.assertIn(run_id, arguments)


class ArchiveAndRemovalTests(ServicesTestBase):
    def test_archive_requires_terminal_state(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("arch-active")
        with self.assertRaises(Exception):
            services.archive_run(run_id, self.actor)
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        services.archive_run(run_id, self.actor)
        self.assertTrue(services.is_archived(run_id))

    def test_archived_run_leaves_projects_but_stays_in_history(self):
        services = self.make_services()
        _, run_id, target = self.awaiting_result_run("arch-visibility")
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        before = services.snapshot()
        self.assertTrue(
            any(p.workspace == str(target) for p in before.projects)
        )
        services.archive_run(run_id, self.actor)
        # Bootstrap run of the same workspace is still visible; archive it too.
        for run in services._workspace_runs(str(target)):
            if not services.is_archived(run["run-id"]):
                services.archive_run(run["run-id"], self.actor)
        after = services.snapshot()
        self.assertFalse(any(p.workspace == str(target) for p in after.projects))
        archived = [run for run in after.runs if run.run_id == run_id]
        self.assertEqual(1, len(archived))
        self.assertTrue(archived[0].archived)
        # Canonical records untouched: ledger and receipt still readable.
        self.assertGreater(len(services.ledger.read(run_id)), 0)
        self.assertIsNotNone(services._latest_receipt_vm(run_id))

    def test_unarchive_restores_visibility(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("arch-restore")
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        services.archive_run(run_id, self.actor)
        services.unarchive_run(run_id, self.actor)
        self.assertFalse(services.is_archived(run_id))

    def test_archive_project_refuses_active_runs(self):
        services = self.make_services()
        _, run_id, target = self.awaiting_result_run("arch-proj-active")
        with self.assertRaises(Exception):
            services.archive_project(str(target), self.actor)

    def test_delete_project_folder_guards_and_recycles(self):
        services = self.make_services()
        _, run_id, target = self.awaiting_result_run("delete-proj")
        # Active run: refused.
        with self.assertRaises(Exception):
            services.delete_project_folder(str(target), self.actor)
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        recycled = []
        with mock.patch.object(
            CommandCenter, "_recycle", staticmethod(lambda path: recycled.append(path))
        ):
            services.delete_project_folder(str(target), self.actor)
        self.assertEqual([Path(str(target)).resolve(strict=False)], recycled)
        for run in services._workspace_runs(str(target)):
            self.assertTrue(services.is_archived(run["run-id"]))

    def test_delete_refuses_unknown_and_protected_paths(self):
        services = self.make_services()
        with self.assertRaises(Exception):
            services.delete_project_folder(str(self.base / "not-a-project"), self.actor)
        with self.assertRaises(Exception):
            services.delete_project_folder(str(services.paths.root), self.actor)


class QuestionHelperTests(ServicesTestBase):
    def test_helper_returns_advice_and_records_invocation(self):
        services = self.make_services()
        target = self.base / "workspaces" / "helper"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        run_id = contract["run-id"]
        holder = {"path": str(target)}

        def advice(adapter, role, package):
            assert package["purpose"] == "OWNER_QUESTION_HELPER"
            assert "tolerans" in package["owner-message"]
            return adapter._result(
                role,
                package,
                {
                    "explanation": "Frågan handlar om vilken avvikelse du accepterar.",
                    "suggested_reply": "Svar på Q-01: acceptera ±0,1 mm.",
                },
            )

        fake = ScriptedEngine("grok", holder, behaviors={"UNDERSTANDING": advice})
        with mock.patch.object(
            CommandCenter, "_helper_adapter", lambda self: ("grok", fake)
        ):
            result = services.question_helper(
                run_id, "Q-01: Vilken tolerans gäller?", "Vad betyder frågan om tolerans?"
            )
        self.assertEqual("grok", result["engine-id"])
        self.assertIn("avvikelse", result["explanation"])
        self.assertIn("±0,1", result["suggested_reply"])
        invocations = list((services.paths.run(run_id) / "invocations").glob("*.json"))
        self.assertTrue(invocations, "helper invocation was not recorded")

    def test_helper_requires_message_and_engine(self):
        services = self.make_services()
        target = self.base / "workspaces" / "helper-guards"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        with self.assertRaises(ValueError):
            services.question_helper(contract["run-id"], "Q-01: X?", "   ")
        with mock.patch.object(
            CommandCenter,
            "_helper_adapter",
            lambda self: (_ for _ in ()).throw(Exception("ingen motor")),
        ):
            with self.assertRaises(Exception):
                services.question_helper(contract["run-id"], "Q-01: X?", "Förklara")

    def test_change_helper_drafts_change_request(self):
        services = self.make_services()
        target = self.base / "workspaces" / "change-helper"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        run_id = contract["run-id"]
        holder = {"path": str(target)}

        def advice(adapter, role, package):
            assert package["purpose"] == "OWNER_CHANGE_HELPER"
            assert "projektet" in package["change-context"]
            assert "exportera" in package["owner-message"]
            return adapter._result(
                role,
                package,
                {
                    "explanation": "Du ber om en exportfunktion.",
                    "suggested_reply": "Jag vill att programmet får en exportknapp.",
                },
            )

        fake = ScriptedEngine("grok", holder, behaviors={"UNDERSTANDING": advice})
        with mock.patch.object(
            CommandCenter, "_helper_adapter", lambda self: ("grok", fake)
        ):
            result = services.change_helper(
                run_id,
                "Ägaren vill begära en ändring i projektet Demo "
                "(senaste körning: COMPLETE).",
                "Hjälp mig formulera: jag vill kunna exportera.",
            )
        self.assertEqual("grok", result["engine-id"])
        self.assertIn("export", result["explanation"].lower())
        self.assertIn("Jag vill", result["suggested_reply"])
        invocations = list((services.paths.run(run_id) / "invocations").glob("*.json"))
        self.assertTrue(invocations, "helper invocation was not recorded")
        with self.assertRaises(ValueError):
            services.change_helper(run_id, "kontext", "   ")


class AssistantBotTests(ServicesTestBase):
    def test_bot_schema_keeps_answers_and_actions_compact(self):
        properties = CommandCenter.BOT_SCHEMA["properties"]
        self.assertEqual(1400, properties["answer"]["maxLength"])
        self.assertEqual(4, properties["steps"]["maxItems"])
        self.assertEqual(220, properties["steps"]["items"]["maxLength"])
        self.assertEqual(2, properties["suggested-actions"]["maxItems"])

    def test_bot_gets_run_context_and_conversation(self):
        services = self.make_services()
        _, run_id, target = self.awaiting_result_run("bot-run")
        holder = {"path": str(target)}
        seen = {}

        def answer(adapter, role, package):
            seen.update(package)
            return adapter._result(role, package, {"answer": "Körningen väntar på ditt test."})

        fake = ScriptedEngine("grok", holder, behaviors={"UNDERSTANDING": answer})
        with mock.patch.object(
            CommandCenter, "_helper_adapter", lambda self: ("grok", fake)
        ):
            result = services.ask_bot(
                run_id,
                [{"owner": "Hej", "assistant": "Hej!"}],
                "Vad väntar körningen på?",
            )
        self.assertIn("väntar", result["answer"])
        focused = seen["kim-context"]["focused-run"]
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", focused["state"])
        self.assertTrue(seen["conversation"])
        self.assertEqual("OWNER_ASSISTANT", seen["purpose"])
        invocations = list((services.paths.run(run_id) / "invocations").glob("*.json"))
        self.assertTrue(invocations)

    def test_bot_without_run_gets_system_context(self):
        services = self.make_services()
        self.awaiting_result_run("bot-system")
        holder = {"path": str(self.base)}
        seen = {}

        def answer(adapter, role, package):
            seen.update(package)
            return adapter._result(role, package, {"answer": "Ett resultat väntar på test."})

        fake = ScriptedEngine("grok", holder, behaviors={"UNDERSTANDING": answer})
        with mock.patch.object(
            CommandCenter, "_helper_adapter", lambda self: ("grok", fake)
        ):
            services.ask_bot(None, [], "Vad händer i systemet?")
        system = seen["kim-context"]["system"]
        self.assertTrue(system["runs"])
        self.assertTrue(system["pending-decisions"])

    def test_bot_image_uses_vision_adapter_and_preserves_markers(self):
        services = self.make_services()
        image_path = services.paths.assistant_attachments / "owner-marked.png"
        image_path.write_bytes(b"local-owner-image")
        seen = {}

        def answer(adapter, role, package):
            seen.update(package)
            return adapter._result(
                role,
                package,
                {
                    "answer": "Markering 1 ligger vid felraden.",
                    "steps": ["Öppna felraden."],
                    "suggested-actions": ["OPEN_RUN"],
                },
            )

        fake = ScriptedEngine("codex", {"path": str(self.base)}, behaviors={"UNDERSTANDING": answer})
        with mock.patch.object(
            CommandCenter,
            "_image_helper_adapter",
            lambda self: ("codex", fake),
        ):
            result = services.ask_bot(
                None,
                [],
                "Vad visar markering 1?",
                attachments=[
                    {
                        "type": "image",
                        "path": str(image_path),
                        "source-name": "skärmbild.png",
                        "markers": [
                            {"number": 1, "x-percent": 72.5, "y-percent": 44.0}
                        ],
                    }
                ],
            )
        self.assertEqual("codex", result["engine-id"])
        self.assertIn("Markering 1", result["answer"])
        attachment = seen["attachments"][0]
        self.assertEqual("skärmbild.png", attachment["source-name"])
        self.assertEqual(72.5, attachment["markers"][0]["x-percent"])
        self.assertEqual(64, len(attachment["sha256"]))

    def test_bot_refuses_image_outside_local_attachment_root(self):
        services = self.make_services()
        outside = self.base / "outside.png"
        outside.write_bytes(b"outside")
        with self.assertRaisesRegex(ValueError, "utanför"):
            services.ask_bot(
                None,
                [],
                "Vad är detta?",
                attachments=[{"type": "image", "path": str(outside)}],
            )


class DefaultsTests(ServicesTestBase):
    def test_first_start_enables_autonomous_default_once(self):
        services = self.make_services()
        self.assertFalse(services.settings.path.exists())
        services.ensure_gui_defaults()
        self.assertTrue(services.load_settings()["autonomous-execution"])
        services.update_settings({"autonomous-execution": False})
        services.ensure_gui_defaults()
        self.assertFalse(services.load_settings()["autonomous-execution"])

    def test_settings_reject_unknown_keys(self):
        services = self.make_services()
        with self.assertRaises(ValueError):
            services.update_settings({"allow-push": True})


class ExistingProjectTests(ServicesTestBase):
    def _existing_workspace(self, name: str) -> Path:
        workspace = self.base / "existing" / name
        (workspace / "src").mkdir(parents=True)
        (workspace / "src" / "main.py").write_text(
            "print('befintlig kod')\n", encoding="utf-8"
        )
        (workspace / "README.md").write_text(
            "# Befintligt projekt\nDetta fanns redan.\n", encoding="utf-8"
        )
        return workspace

    def test_classify_workspace(self):
        services = self.make_services()
        self.assertEqual(
            "MISSING", services.classify_workspace(str(self.base / "ghost"))
        )
        empty = self.base / "empty"
        empty.mkdir()
        self.assertEqual("EMPTY", services.classify_workspace(str(empty)))
        existing = self._existing_workspace("classify")
        self.assertEqual("EXISTING", services.classify_workspace(str(existing)))
        (existing / "KIM-BOOTSTRAP").mkdir()
        self.assertEqual("KIM_PROJECT", services.classify_workspace(str(existing)))

    def test_nonempty_folder_still_refused_without_existing_flag(self):
        services = self.make_services()
        workspace = self._existing_workspace("refuse-implicit")
        with self.assertRaises(Exception):
            services.start_understanding(
                purpose="Fortsätt bygga.",
                workspace=str(workspace),
                constraints_text="",
                actor=self.actor,
            )

    def test_existing_flag_requires_nonempty_folder(self):
        services = self.make_services()
        empty = self.base / "existing-empty"
        empty.mkdir()
        with self.assertRaises(Exception):
            services.start_understanding(
                purpose="Fortsätt bygga.",
                workspace=str(empty),
                constraints_text="",
                actor=self.actor,
                existing_project=True,
            )

    def test_existing_kim_project_refused_for_onboarding(self):
        services = self.make_services()
        workspace = self._existing_workspace("already-kim")
        (workspace / "KIM-BOOTSTRAP").mkdir()
        with self.assertRaises(Exception):
            services.start_understanding(
                purpose="Fortsätt bygga.",
                workspace=str(workspace),
                constraints_text="",
                actor=self.actor,
                existing_project=True,
            )

    def test_existing_project_bootstrap_preserves_files_and_adds_package(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})
        workspace = self._existing_workspace("continue")
        original = (workspace / "src" / "main.py").read_text(encoding="utf-8")
        contract = services.start_understanding(
            purpose="Fortsätt bygga på det existerande projektet.",
            workspace=str(workspace),
            constraints_text="offline",
            actor=self.actor,
            existing_project=True,
        )
        run_id = contract["run-id"]
        intent = services.run_store.get_intent(run_id)
        self.assertTrue(intent["content"]["existing-project"])
        inventory = intent["content"]["workspace-inventory"]
        self.assertGreaterEqual(inventory["file-count"], 2)
        self.assertIn("Befintligt projekt", inventory["readme-excerpt"])
        top_names = {item["name"] for item in inventory["top-level"]}
        self.assertIn("src", top_names)

        spawned = []
        with mock.patch.object(
            CommandCenter,
            "_spawn_runner_locked",
            lambda self, rid: spawned.append(rid) or 4714,
        ):
            outcome = services.approve_and_run(run_id, self.actor)
        self.assertEqual("PASS", outcome["receipt"]["verification-result"])
        # Existing files untouched; only KIM-BOOTSTRAP added.
        self.assertEqual(
            original, (workspace / "src" / "main.py").read_text(encoding="utf-8")
        )
        self.assertTrue((workspace / "KIM-BOOTSTRAP" / "bootstrap-manifest.json").is_file())
        # The autonomous chain continues into an execution run for the folder.
        self.assertIsNotNone(outcome["execution-run-id"])
        self.assertEqual([outcome["execution-run-id"]], spawned)
        execution_run = services.run_store.get(outcome["execution-run-id"])
        self.assertEqual(str(workspace.resolve()), execution_run["project-workspace"])


class ProjectChangeTests(ServicesTestBase):
    def test_change_run_on_completed_project_inherits_verified_criteria(self):
        """Owner accepts a result, then requests a change on the completed

        project: a fresh run plans only the change, and the prior receipt's
        verified criteria inherit with binding evidence."""

        from kim_os import exec_runner as runner_module
        import io

        services = self.make_services()
        runtime, run_id, target = self.awaiting_result_run("proj-change")
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        self.assertEqual(
            "COMPLETE", services.run_store.get(run_id)["current-state"]
        )

        change = services._execution().create_change_run_from_package(
            workspace=target,
            actor_label=self.actor,
            change_text="Mätområdet ska hittas automatiskt.",
        )
        self.assertEqual("PLANNED", change["current-state"])
        self.assertEqual("PLAN_EXECUTION_CHANGE", change["next-action"])
        stored = services.run_store.get_human_input(
            change["run-id"], change["pending-change-input-id"]
        )
        self.assertIn("automatiskt", stored["content"])

        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(
                engine,
                holder,
                behaviors=(
                    {"PLANNING": change_planning_behavior} if engine == "claude" else None
                ),
            )
            for engine in ("claude", "codex", "grok")
        }
        with mock.patch.object(runner_module, "build_adapters", return_value=adapters):
            exit_code = runner_module.run_detached(
                change["run-id"], services.paths, self.repo, io.StringIO()
            )
        self.assertEqual(runner_module.EXIT_OK, exit_code)
        final = services.run_store.get(change["run-id"])
        self.assertEqual("AWAITING_OWNER_RESULT_TEST", final["current-state"])
        self.assertEqual("PASS", final["verification-status"])
        receipt = services.receipt_store.latest(change["run-id"])
        inherited = [
            item
            for item in receipt["criterion-results"]
            if item["result"] == "PASS_PRIOR_RUN"
        ]
        self.assertTrue(inherited, "no inherited criteria recorded")
        self.assertIn(run_id, inherited[0]["evidence_refs"])

    def test_replan_of_blocked_change_run_targets_the_change(self):
        """Autonomous replanning of a blocked change run plans the owner's

        change (not the whole frozen contract) and passes the change text to
        the planner."""

        services = self.make_services()
        runtime, run_id, target = self.awaiting_result_run("proj-change-replan")
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        execution_seed = services._execution()
        change = execution_seed.create_change_run_from_package(
            workspace=target,
            actor_label=self.actor,
            change_text="Mätområdet ska hittas automatiskt.",
        )
        change_id = change["run-id"]

        seen_packages = []

        def replan_planner(adapter, role, package):
            seen_packages.append(package)
            return adapter._result(role, package, VALID_CHANGE_PLAN)

        holder = {"path": str(target)}
        adapters = {
            engine: ScriptedEngine(
                engine,
                holder,
                behaviors=(
                    {"PLANNING": replan_planner} if engine == "claude" else None
                ),
            )
            for engine in ("claude", "codex", "grok")
        }
        from kim_os.execution import ExecutionRuntime

        execution = ExecutionRuntime(paths=services.paths, adapters=adapters)
        execution.plan_change(change_id)

        # Simulate a scope-violation block on the planned work package.
        run = execution.run_store.get(change_id)
        wp_id = next(iter(run["work-packages"]))
        run["work-packages"][wp_id]["state"] = "BLOCKED"
        run["work-packages"][wp_id]["blocker"] = {
            "blocker-reason": "SCOPE_VIOLATION",
            "detail": {"paths": ["outputs/analys.json"]},
            "resolution-condition": "OWNER_DECISION_REQUIRED",
        }
        run["current-state"] = "BLOCKED"
        run["blocker"] = {
            "blocker-reason": "WORK_PACKAGES_BLOCKED_OR_FAILED",
            "resolution-condition": "OWNER_DECISION_REQUIRED",
        }
        execution.run_store.save_projection(run)

        seen_packages.clear()
        new_records = execution.replan_blocked(change_id)
        self.assertTrue(new_records)
        replan_package = seen_packages[-1]
        self.assertEqual("OWNER_RESULT_CHANGE", replan_package.get("planning-mode"))
        self.assertIn("automatiskt", replan_package.get("owner-change-request", ""))
        self.assertEqual(
            [], replan_package["replan-context"]["remaining-mandatory-criteria"]
        )
        outcome = execution.execute(change_id)
        self.assertEqual(
            "AWAITING_OWNER_RESULT_TEST", outcome["run"]["current-state"]
        )

    def test_change_run_requires_package_and_text(self):
        services = self.make_services()
        empty = self.base / "no-package"
        empty.mkdir()
        with self.assertRaises(Exception):
            services._execution().create_change_run_from_package(
                workspace=empty, actor_label=self.actor, change_text="Ändra."
            )
        _, run_id, target = self.awaiting_result_run("proj-change-guard")
        services.owner_result_decision(run_id, self.actor, "ACCEPT_RESULT")
        with self.assertRaises(ValueError):
            services._execution().create_change_run_from_package(
                workspace=target, actor_label=self.actor, change_text="   "
            )


class ApproveFlowTests(ServicesTestBase):
    def test_approve_without_autonomous_setting_stops_after_bootstrap(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": False})
        runtime = services._bootstrap()
        target = self.base / "workspaces" / "approve-only"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="offline",
            actor=self.actor,
        )
        outcome = services.approve_and_run(contract["run-id"], self.actor)
        self.assertEqual("PASS", outcome["receipt"]["verification-result"])
        self.assertIsNone(outcome["execution-run-id"])

    def test_approve_with_autonomous_creates_execution_run_and_spawns_runner(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})
        target = self.base / "workspaces" / "approve-auto"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        spawned = []
        with mock.patch.object(
            CommandCenter, "_spawn_runner_locked", lambda self, rid: spawned.append(rid) or 4713
        ):
            outcome = services.approve_and_run(contract["run-id"], self.actor)
        self.assertIsNotNone(outcome["execution-run-id"])
        self.assertEqual([outcome["execution-run-id"]], spawned)
        run = services.run_store.get(outcome["execution-run-id"])
        self.assertEqual("APPROVED", run["current-state"])
        self.assertEqual("project.execute.v1", run["skill-id"])

    def test_repeated_approve_returns_existing_outcome_without_duplicate_run(self):
        services = self.make_services()
        services.update_settings({"autonomous-execution": True})
        target = self.base / "workspaces" / "approve-idempotent"
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        spawned = []
        with mock.patch.object(
            CommandCenter,
            "_spawn_runner_locked",
            lambda self, rid: spawned.append(rid) or 4713,
        ):
            first = services.approve_and_run(contract["run-id"], self.actor)
            repeated = services.approve_and_run(contract["run-id"], self.actor)

        self.assertTrue(repeated["already-completed"])
        self.assertEqual(first["execution-run-id"], repeated["execution-run-id"])
        self.assertEqual(first["receipt"]["receipt-id"], repeated["receipt"]["receipt-id"])
        self.assertEqual([first["execution-run-id"]], spawned)


class _AutopilotHelper:
    """Scripted advisory engine standing in for Grok/Claude in autopilot tests."""

    def __init__(self, normalized):
        self.normalized = normalized
        self.calls: list[dict] = []

    def invoke(self, **kwargs):
        from types import SimpleNamespace

        self.calls.append(kwargs)
        return SimpleNamespace(
            ok=True,
            normalized=dict(self.normalized),
            invocation_id="inv-autopilot",
            failure=None,
        )


class AutopilotServiceTests(ServicesTestBase):
    def with_helper(self, normalized):
        helper = _AutopilotHelper(normalized)
        patcher = mock.patch.object(
            CommandCenter, "_helper_adapter", lambda cc: ("fake", helper)
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return helper

    def awaiting_approval_run(self, services, name):
        target = self.base / "workspaces" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        contract = services.start_understanding(
            purpose="Bygg en liten demonstrator.",
            workspace=str(target),
            constraints_text="",
            actor=self.actor,
        )
        return contract["run-id"]

    def test_autopilot_setting_defaults_off_and_roundtrips(self):
        services = self.make_services()
        self.assertFalse(services.autopilot_enabled())
        services.set_autopilot(True)
        self.assertTrue(services.autopilot_enabled())
        services.set_autopilot(False)
        self.assertFalse(services.autopilot_enabled())
        with self.assertRaises(ValueError):
            services.update_settings({"autopilot": "yes"})

    def test_autopilot_accepts_verified_result(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("autopilot-accept")
        helper = self.with_helper({"decision": "ACCEPT_RESULT", "change_text": ""})
        outcome = services.autopilot_handle(run_id, "RESULT_TEST")
        self.assertEqual("RESULT_ACCEPTED", outcome["action"])
        self.assertEqual("fake", outcome["engine-id"])
        self.assertEqual(
            "COMPLETE", services.run_store.get(run_id)["current-state"]
        )
        self.assertEqual(1, len(helper.calls))
        # The decision is logged as AUTOPILOT, never as the owner.
        events = services.ledger.read(run_id)
        decision_events = [
            e for e in events if e["event-type"] == "EXPERIMENTAL.OWNER_RESULT_DECISION"
        ]
        self.assertEqual(
            "AUTOPILOT (fake)", decision_events[-1]["payload"]["actor-label"]
        )

    def test_autopilot_requests_result_change_with_engine_text(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("autopilot-change")
        self.with_helper({"decision": "REQUEST_CHANGE", "change_text": "Justera X."})
        with mock.patch.object(
            CommandCenter, "_spawn_runner_locked", lambda cc, rid: 4700
        ):
            outcome = services.autopilot_handle(run_id, "RESULT_TEST")
        self.assertEqual("RESULT_CHANGE_REQUESTED", outcome["action"])
        self.assertEqual(
            "PLANNED", services.run_store.get(run_id)["current-state"]
        )

    def test_autopilot_result_change_without_text_retries_later(self):
        services = self.make_services()
        _, run_id, _ = self.awaiting_result_run("autopilot-empty")
        self.with_helper({"decision": "REQUEST_CHANGE", "change_text": "  "})
        outcome = services.autopilot_handle(run_id, "RESULT_TEST")
        self.assertEqual("RETRY_LATER", outcome["action"])
        self.assertEqual(
            "AWAITING_OWNER_RESULT_TEST",
            services.run_store.get(run_id)["current-state"],
        )

    def test_autopilot_approves_contract_without_blocking_questions(self):
        services = self.make_services()
        run_id = self.awaiting_approval_run(services, "autopilot-approve")
        self.with_helper({"answers_text": "aldrig anropad"})
        outcome = services.autopilot_handle(run_id, "CONTRACT_APPROVAL")
        self.assertEqual("APPROVED", outcome["action"])
        self.assertNotEqual(
            "AWAITING_OWNER_APPROVAL",
            services.run_store.get(run_id)["current-state"],
        )

    def test_autopilot_answers_blocking_questions_via_change_request(self):
        services = self.make_services()
        run_id = self.awaiting_approval_run(services, "autopilot-questions")
        helper = self.with_helper({"answers_text": "Svar på Q-1: alternativ A."})
        payload = {
            "goal": "Mål",
            "scope": [],
            "decisive_questions": [
                {
                    "question_id": "Q-1",
                    "question": "Vilket alternativ?",
                    "blocking": True,
                }
            ],
        }
        with mock.patch.object(
            services.run_store, "get_contract", return_value={"payload": payload}
        ), mock.patch.object(
            CommandCenter, "request_contract_change"
        ) as request_change:
            outcome = services.autopilot_handle(run_id, "CONTRACT_APPROVAL")
        self.assertEqual("ANSWERED_QUESTIONS", outcome["action"])
        request_change.assert_called_once()
        args = request_change.call_args.args
        self.assertEqual(run_id, args[0])
        self.assertEqual("AUTOPILOT (fake)", args[1])
        self.assertIn("Svar på Q-1", args[2])
        self.assertIn(
            "Q-1", helper.calls[0]["context_package"]["decisive-questions"]
        )

    def test_autopilot_replans_blocked_run_with_guidance(self):
        services = self.make_services()
        self.with_helper({"guidance": "Sänk ambitionen i WP-2."})
        raw = {"run-id": "run-x", "current-state": "BLOCKED", "blocker": {"reason": "X"}}
        with mock.patch.object(
            services.run_store, "get", return_value=raw
        ), mock.patch.object(
            services.run_store, "get_contract", side_effect=KeyError("none")
        ), mock.patch.object(
            CommandCenter, "replan_blocked_run"
        ) as replan:
            outcome = services.autopilot_handle("run-x", "BLOCKED_RUN")
        self.assertEqual("REPLANNED", outcome["action"])
        replan.assert_called_once_with(
            "run-x", "AUTOPILOT (fake)", "Sänk ambitionen i WP-2."
        )

    def test_autopilot_budget_limits_interventions_per_run(self):
        services = self.make_services()
        helper = self.with_helper({"guidance": "ok"})
        raw = {"run-id": "run-b", "current-state": "BLOCKED", "blocker": {}}
        patches = (
            mock.patch.object(services.run_store, "get", return_value=raw),
            mock.patch.object(
                services.run_store, "get_contract", side_effect=KeyError("none")
            ),
            mock.patch.object(CommandCenter, "replan_blocked_run"),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        for _ in range(CommandCenter.AUTOPILOT_LIMIT):
            self.assertEqual(
                "REPLANNED", services.autopilot_handle("run-b", "BLOCKED_RUN")["action"]
            )
        outcome = services.autopilot_handle("run-b", "BLOCKED_RUN")
        self.assertEqual("LIMIT_REACHED", outcome["action"])
        self.assertEqual(CommandCenter.AUTOPILOT_LIMIT, len(helper.calls))
        # Switching autopilot on again grants a fresh budget.
        services.set_autopilot(True)
        self.assertEqual(
            "REPLANNED", services.autopilot_handle("run-b", "BLOCKED_RUN")["action"]
        )

    def test_autopilot_unknown_kind_is_rejected(self):
        services = self.make_services()
        with self.assertRaises(ValueError):
            services.autopilot_handle("run-x", "SOMETHING_ELSE")

    def test_autopilot_engine_trouble_reports_retry_later(self):
        from kim_os.errors import KimOSError

        services = self.make_services()
        patcher = mock.patch.object(
            CommandCenter,
            "_helper_adapter",
            side_effect=KimOSError("Ingen motor är tillgänglig just nu."),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        raw = {"run-id": "run-t", "current-state": "BLOCKED", "blocker": {}}
        with mock.patch.object(services.run_store, "get", return_value=raw), \
                mock.patch.object(
                    services.run_store, "get_contract", side_effect=KeyError("none")
                ):
            outcome = services.autopilot_handle("run-t", "BLOCKED_RUN")
        self.assertEqual("RETRY_LATER", outcome["action"])
        self.assertIn("Ingen motor", outcome["detail"])

    def test_autopilot_outcomes_are_logged_to_file(self):
        services = self.make_services()
        self.with_helper({"guidance": "ok"})
        raw = {"run-id": "run-log", "current-state": "BLOCKED", "blocker": {}}
        with mock.patch.object(services.run_store, "get", return_value=raw), \
                mock.patch.object(
                    services.run_store, "get_contract", side_effect=KeyError("none")
                ), mock.patch.object(CommandCenter, "replan_blocked_run"):
            services.autopilot_handle("run-log", "BLOCKED_RUN")
        log_path = services.paths.logs / "autopilot.log"
        self.assertTrue(log_path.exists())
        lines = log_path.read_text(encoding="utf-8").strip().splitlines()
        record = json.loads(lines[-1])
        self.assertEqual("run-log", record["run-id"])
        self.assertEqual("REPLANNED", record["action"])
        self.assertIn("at", record)

    def test_autopilot_active_runner_reports_retry_later(self):
        services = self.make_services()
        self.with_helper({"guidance": "ok"})
        raw = {"run-id": "run-a", "current-state": "BLOCKED", "blocker": {}}
        with mock.patch.object(services.run_store, "get", return_value=raw), \
                mock.patch.object(
                    services.run_store, "get_contract", side_effect=KeyError("none")
                ), mock.patch.object(
                    CommandCenter,
                    "replan_blocked_run",
                    side_effect=RunnerAlreadyActive("pid 4711 arbetar redan"),
                ):
            outcome = services.autopilot_handle("run-a", "BLOCKED_RUN")
        self.assertEqual("RETRY_LATER", outcome["action"])

    def test_autopilot_race_loss_reports_superseded(self):
        services = self.make_services()
        self.with_helper({"decision": "ACCEPT_RESULT", "change_text": ""})
        with mock.patch.object(
            CommandCenter,
            "owner_result_decision",
            side_effect=InvalidTransitionError(
                "Owner result decision requires AWAITING_OWNER_RESULT_TEST"
            ),
        ), mock.patch.object(
            services.run_store, "get", return_value={"run-id": "run-s"}
        ), mock.patch.object(
            services.run_store, "get_contract", side_effect=KeyError("none")
        ), mock.patch.object(
            services.receipt_store, "latest", side_effect=KeyError("none")
        ):
            outcome = services.autopilot_handle("run-s", "RESULT_TEST")
        self.assertEqual("SUPERSEDED", outcome["action"])


if __name__ == "__main__":
    unittest.main()
