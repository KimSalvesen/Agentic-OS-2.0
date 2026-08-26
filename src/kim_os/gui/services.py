"""Command Center services: canonical reads and owner-action forwarding.

No Qt in this module. All state shown by the GUI is read from canonical
stores through here, and every owner action is forwarded to the existing
KimRuntime / ExecutionRuntime authority APIs. The GUI process never invokes
an engine for execution work — autonomous runs happen in the detached
kim_os.exec_runner process that this module spawns and observes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from ..core import KimRuntime
from ..exec_runner import is_runner_active, read_runner_status
from ..execution import ExecutionRuntime
from ..state import RuntimePaths
from ..stores import FileReceiptStore, FileRunStore
from ..errors import InvalidTransitionError, KimOSError, RecordIntegrityError
from ..events import EventLedger
from ..settings import SettingsStore
from ..util import read_json
from ..workpackages import WorkPackageStore
from . import viewmodels as vm

ENGINE_IDS = ("claude", "codex", "grok")


class RunnerAlreadyActive(KimOSError):
    pass


@dataclass(frozen=True)
class RunDetail:
    run: vm.RunVM
    contract: vm.ContractVM | None
    events: tuple[vm.EventVM, ...]
    receipt: vm.ReceiptVM | None
    result: vm.ResultVM | None
    raw_run: dict[str, Any]
    events_error: str = ""


class CommandCenter:
    """One instance per GUI process. Thread-safety: reads are stateless file

    reads; owner actions serialize on a single lock so no two authority
    actions interleave from different worker threads."""

    def __init__(self, repo_root: Path, state_root: Path | None = None) -> None:
        self.repo_root = Path(repo_root).resolve(strict=False)
        self.paths = RuntimePaths.create(state_root)
        self.run_store = FileRunStore(self.paths)
        self.receipt_store = FileReceiptStore(self.paths)
        self.wp_store = WorkPackageStore(self.paths)
        self.ledger = EventLedger(self.paths)
        self.settings = SettingsStore(self.paths)
        self._action_lock = threading.Lock()
        self._bootstrap_runtime: KimRuntime | None = None
        self._engine_lock = threading.Lock()
        self._engine_capabilities: dict[str, dict[str, Any] | None] = {
            engine_id: None for engine_id in ENGINE_IDS
        }
        self._engine_errors: dict[str, str] = {}
        self._probing = False
        # Autopilot intervention budget per run (this GUI process only).
        self._autopilot_counts: dict[str, int] = {}

    # ------------------------------------------------------------------ setup

    def ensure_gui_defaults(self) -> None:
        """First GUI start: make the autonomous flow the Command Center default.

        Only when no settings file exists at all; an owner's explicit settings
        are never overridden. The approval gate still discloses exactly what
        GODKÄNN OCH KÖR covers."""

        if not self.settings.path.exists():
            self.settings.update({"autonomous-execution": True})

    def _bootstrap(self) -> KimRuntime:
        if self._bootstrap_runtime is None:
            from ..engines.codex import CodexAdapter

            adapter = CodexAdapter(self.paths, self.repo_root, timeout_seconds=900)
            self._bootstrap_runtime = KimRuntime.create(
                self.repo_root, state_root=self.paths.root, adapter=adapter
            )
        return self._bootstrap_runtime

    def _execution(self) -> ExecutionRuntime:
        # Authority actions only; empty adapter set guarantees the GUI process
        # never starts an engine. Planning/execution runs in exec_runner.
        return ExecutionRuntime(paths=self.paths, adapters={})

    # ------------------------------------------------------------------ reads

    def snapshot(self) -> vm.SnapshotVM:
        runs: list[vm.RunVM] = []
        for raw in self.run_store.list():
            runner_status = None
            runner_active = False
            wp_records = None
            if raw.get("skill-id") == vm.EXECUTION_SKILL:
                runner_status = read_runner_status(self.paths, raw["run-id"])
                runner_active = is_runner_active(runner_status)
                if raw.get("current-state") in {"PLANNED", "RUNNING", "VERIFYING"}:
                    # Live runs carry their goals so the overview can say what
                    # is being worked on right now.
                    wp_records = {
                        record["wp-id"]: record
                        for record in self.wp_store.list(raw["run-id"])
                    }
            runs.append(
                vm.run_vm(
                    raw,
                    wp_records=wp_records,
                    runner_status=runner_status,
                    runner_active=runner_active,
                    archived=self.is_archived(raw["run-id"]),
                )
            )
        snapshot = vm.snapshot_vm(runs)
        if snapshot.current_execution is not None:
            raw_events, _error = self._safe_events(snapshot.current_execution.run_id)
            recent = tuple(vm.event_vm(event) for event in raw_events[-4:])
            snapshot = replace(snapshot, recent_events=recent)
        return snapshot

    def run_detail(self, run_id: str) -> RunDetail:
        raw = self.run_store.get(run_id)
        wp_records = {
            record["wp-id"]: record for record in self.wp_store.list(run_id)
        }
        runner_status = read_runner_status(self.paths, run_id)
        run = vm.run_vm(
            raw,
            wp_records=wp_records,
            runner_status=runner_status,
            runner_active=is_runner_active(runner_status),
            archived=self.is_archived(run_id),
        )
        contract = None
        try:
            contract_raw = self.run_store.get_contract(
                run_id, raw.get("approved-contract-revision-id") or None
            )
            contract = vm.contract_vm(contract_raw, raw)
        except (FileNotFoundError, OSError, ValueError, RecordIntegrityError):
            contract = None
        raw_events, events_error = self._safe_events(run_id)
        events = tuple(vm.event_vm(event) for event in raw_events)
        receipt = self._latest_receipt_vm(run_id)
        result = None
        if run.kind == "EXECUTION" and raw.get("report-path"):
            report = self._safe_json(Path(str(raw["report-path"])))
            result = vm.result_vm(run, report, receipt, self.validated_launcher(raw))
        elif run.kind == "EXECUTION":
            result = vm.result_vm(run, None, receipt, self.validated_launcher(raw))
        return RunDetail(
            run=run,
            contract=contract,
            events=events,
            receipt=receipt,
            result=result,
            raw_run=raw,
            events_error=events_error,
        )

    def latest_contract(self, run_id: str) -> vm.ContractVM:
        raw = self.run_store.get(run_id)
        contract_raw = self.run_store.get_contract(run_id)
        return vm.contract_vm(contract_raw, raw)

    def receipts(self) -> list[vm.ReceiptVM]:
        try:
            records = self.receipt_store.list()
            return [vm.receipt_vm(record) for record in records]
        except RecordIntegrityError:
            # Fail visible: verify per run so one tampered receipt cannot hide
            # the rest, and the tampered one is shown with integrity FAIL.
            items: list[vm.ReceiptVM] = []
            for path in sorted(self.paths.receipts.glob("*/*.json")):
                record = self._safe_json(path)
                if not record:
                    continue
                try:
                    self.receipt_store.list(record.get("run-id"))
                    items.append(vm.receipt_vm(record))
                except RecordIntegrityError:
                    items.append(vm.receipt_vm(record, integrity_ok=False))
            return items

    def _latest_receipt_vm(self, run_id: str) -> vm.ReceiptVM | None:
        try:
            record = self.receipt_store.latest(run_id)
        except RecordIntegrityError:
            fallback = sorted(self.paths.receipts.glob(f"{run_id}/*.json"))
            if not fallback:
                return None
            record = self._safe_json(fallback[-1])
            return vm.receipt_vm(record, integrity_ok=False) if record else None
        return vm.receipt_vm(record) if record else None

    def _safe_events(self, run_id: str) -> tuple[list[dict[str, Any]], str]:
        """Ledger read for display. A read failure is surfaced as text —

        an empty timeline must be distinguishable from an unreadable one."""

        try:
            return self.ledger.read(run_id), ""
        except Exception as exc:
            return [], str(exc)

    @staticmethod
    def _safe_json(path: Path) -> dict[str, Any] | None:
        try:
            return read_json(path)
        except (OSError, ValueError):
            return None

    # ------------------------------------------------------------- engines

    def engine_vms(self, *, working: dict[str, str] | None = None) -> list[vm.EngineVM]:
        working = working or {}
        with self._engine_lock:
            capabilities = dict(self._engine_capabilities)
            errors = dict(self._engine_errors)
            probing = self._probing
        return [
            vm.engine_vm(
                engine_id,
                capabilities.get(engine_id),
                working_on=working.get(engine_id, ""),
                probing=probing and capabilities.get(engine_id) is None,
                error=errors.get(engine_id, ""),
            )
            for engine_id in ENGINE_IDS
        ]

    def probe_engines(self) -> list[vm.EngineVM]:
        """Slow (runs each CLI's --help/--version); call from a worker thread."""

        from ..engines.claude import ClaudeAdapter
        from ..engines.codex import CodexAdapter
        from ..engines.grok import GrokAdapter

        with self._engine_lock:
            self._probing = True
        factories = {
            "claude": ClaudeAdapter,
            "codex": CodexAdapter,
            "grok": GrokAdapter,
        }
        try:
            for engine_id, factory in factories.items():
                try:
                    capability = factory(self.paths, self.repo_root).detect().as_dict()
                    error = None
                except Exception as exc:
                    capability = None
                    error = str(exc)
                with self._engine_lock:
                    self._engine_capabilities[engine_id] = capability
                    if error is None:
                        self._engine_errors.pop(engine_id, None)
                    else:
                        self._engine_errors[engine_id] = error
        finally:
            with self._engine_lock:
                self._probing = False
        return self.engine_vms()

    # ------------------------------------------------------ question helper

    QUESTION_HELPER_SCHEMA: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["explanation", "suggested_reply"],
        "properties": {
            "explanation": {"type": "string"},
            "suggested_reply": {"type": "string"},
        },
    }

    def _helper_adapter(self):
        """Advisory helper engine: Grok first, honest fallback to Claude."""

        from ..engines.claude import ClaudeAdapter
        from ..engines.grok import GrokAdapter

        for engine_id, factory in (("grok", GrokAdapter), ("claude", ClaudeAdapter)):
            try:
                adapter = factory(self.paths, self.repo_root, timeout_seconds=300)
                if adapter.detect().status == "AVAILABLE":
                    return engine_id, adapter
            except Exception:
                continue
        raise KimOSError("Ingen motor är tillgänglig för frågehjälpen just nu.")

    def _image_helper_adapter(self):
        """Vision-capable advisory engine for owner-supplied local images."""

        from ..engines.codex import CodexAdapter

        try:
            adapter = CodexAdapter(self.paths, self.repo_root, timeout_seconds=300)
            if adapter.detect().status == "AVAILABLE" and adapter.supports_flag("--image"):
                return "codex", adapter
        except Exception:
            pass
        raise KimOSError(
            "Bildfrågor kräver en tillgänglig Codex-motor med bildstöd. "
            "Du kan fortfarande beskriva det du ser med text."
        )

    def question_helper(
        self, run_id: str, questions_text: str, owner_message: str
    ) -> dict[str, Any]:
        """Advisory only: explain a decisive question and draft an owner reply.

        The helper holds no authority — its output lands in the owner's
        editable answer box; nothing is sent or approved by the engine."""

        message = (owner_message or "").strip()
        if not message:
            raise ValueError("Skriv vad du vill fråga hjälpen om.")
        raw_run = self.run_store.get(run_id)
        try:
            contract = self.run_store.get_contract(run_id)
            payload = contract.get("payload", {})
        except Exception:
            payload = {}
        engine_id, adapter = self._helper_adapter()
        from ..util import hash_json, hash_text, new_id, utc_now

        package = {
            "context-package-id": new_id("ctx"),
            "context-role": "UNDERSTANDING",
            "purpose": "OWNER_QUESTION_HELPER",
            "run-id": run_id,
            "intent-id": raw_run.get("intent-id"),
            "project-name": raw_run.get("project-name")
            or vm.project_name_of(raw_run),
            "contract-goal": payload.get("goal", ""),
            "contract-scope": list(payload.get("scope", []))[:12],
            "decisive-questions": questions_text,
            "owner-message": message,
        }
        package["package-hash"] = hash_json(package)
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=package,
            output_schema=self.QUESTION_HELPER_SCHEMA,
            instruction=(
                "Du är en rådgivande hjälp åt projektägaren i KIM OS. Ägaren "
                "har fått avgörande frågor i ett förståelsekontrakt (fältet "
                "decisive-questions) och undrar det som står i owner-message. "
                "Svara på svenska, enkelt och konkret, utan teknisk jargong. "
                "explanation: förklara vad frågan faktiskt betyder och vad "
                "alternativen innebär i praktiken för ägaren. suggested_reply: "
                "ett kort, konkret utkast till ägarens svar (via BEGÄR "
                "ÄNDRING), formulerat i jag-form åt ägaren. Du har ingen "
                "beslutsrätt; ägaren väljer själv."
            ),
        )
        if not result.ok or not result.normalized:
            failure = (result.failure or {}).get("failure-code", "ENGINE_FAILURE")
            raise KimOSError(f"Frågehjälpen kunde inte svara ({failure}).")
        record = {
            "invocation-id": result.invocation_id or new_id("inv"),
            "kind": "OWNER_QUESTION_HELPER",
            "engine-id": engine_id,
            "created-at": utc_now(),
            "owner-message-hash": hash_text(message),
        }
        try:
            self.run_store.save_invocation(run_id, record)
        except Exception:
            pass  # advisory bookkeeping must never block the answer
        return {"engine-id": engine_id, **result.normalized}

    def change_helper(
        self, run_id: str, subject_text: str, owner_message: str
    ) -> dict[str, Any]:
        """Advisory only: draft an owner change request (BEGÄR ÄNDRING).

        Same authority model as question_helper — the draft lands in the
        owner's editable text box; nothing is sent or approved by the engine."""

        message = (owner_message or "").strip()
        if not message:
            raise ValueError("Skriv vad du vill fråga hjälpen om.")
        raw_run = self.run_store.get(run_id)
        try:
            contract = self.run_store.get_contract(run_id)
            payload = contract.get("payload", {})
        except Exception:
            payload = {}
        engine_id, adapter = self._helper_adapter()
        from ..util import hash_json, hash_text, new_id, utc_now

        package = {
            "context-package-id": new_id("ctx"),
            "context-role": "UNDERSTANDING",
            "purpose": "OWNER_CHANGE_HELPER",
            "run-id": run_id,
            "intent-id": raw_run.get("intent-id"),
            "project-name": raw_run.get("project-name")
            or vm.project_name_of(raw_run),
            "contract-goal": payload.get("goal", ""),
            "contract-scope": list(payload.get("scope", []))[:12],
            "change-context": subject_text,
            "owner-message": message,
        }
        package["package-hash"] = hash_json(package)
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=package,
            output_schema=self.QUESTION_HELPER_SCHEMA,
            instruction=(
                "Du är en rådgivande hjälp åt projektägaren i KIM OS. Ägaren "
                "vill begära en ändring (change-context beskriver var) och "
                "undrar det som står i owner-message. Svara på svenska, "
                "enkelt och konkret, utan teknisk jargong. explanation: "
                "förklara kort vad ändringen innebär och vad ägaren bör "
                "tänka på. suggested_reply: ett färdigt utkast till ägarens "
                "ändringsbegäran (via BEGÄR ÄNDRING), formulerat i jag-form "
                "åt ägaren och komplett nog att skickas som det är. Du har "
                "ingen beslutsrätt; ägaren läser, ändrar och skickar själv."
            ),
        )
        if not result.ok or not result.normalized:
            failure = (result.failure or {}).get("failure-code", "ENGINE_FAILURE")
            raise KimOSError(f"Ändringshjälpen kunde inte svara ({failure}).")
        record = {
            "invocation-id": result.invocation_id or new_id("inv"),
            "kind": "OWNER_CHANGE_HELPER",
            "engine-id": engine_id,
            "created-at": utc_now(),
            "owner-message-hash": hash_text(message),
        }
        try:
            self.run_store.save_invocation(run_id, record)
        except Exception:
            pass  # advisory bookkeeping must never block the answer
        return {"engine-id": engine_id, **result.normalized}

    BOT_SCHEMA: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["answer"],
        "properties": {
            "answer": {
                "type": "string",
                "minLength": 1,
                "maxLength": 1400,
            },
            "steps": {
                "type": "array",
                "items": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 220,
                },
                "maxItems": 4,
            },
            "suggested-actions": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": [
                        "OPEN_RUN",
                        "OPEN_DECISIONS",
                        "OPEN_RESULTS",
                        "OPEN_ENGINES",
                        "OPEN_SETTINGS",
                    ],
                },
                "maxItems": 2,
            },
        },
    }

    def _validated_assistant_attachments(
        self, attachments: list[dict[str, Any]] | None
    ) -> list[dict[str, Any]]:
        """Validate local assistant images before exposing them to an engine."""

        import hashlib

        root = self.paths.assistant_attachments.resolve(strict=False)
        validated: list[dict[str, Any]] = []
        for item in attachments or []:
            if not isinstance(item, dict) or item.get("type") != "image":
                raise ValueError("Assistenten stöder bara bildbilagor.")
            raw_path = item.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise ValueError("Bildbilagan saknar en lokal sökväg.")
            path = Path(raw_path).resolve(strict=False)
            try:
                path.relative_to(root)
            except ValueError as exc:
                raise ValueError("Bildbilagan ligger utanför KIM OS lokala state.") from exc
            if not path.is_file():
                raise ValueError("Bildbilagan kunde inte hittas.")
            if path.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("Bildbilagan är större än 20 MB.")
            markers: list[dict[str, Any]] = []
            for marker in item.get("markers", []) or []:
                if not isinstance(marker, dict):
                    continue
                number = int(marker.get("number", len(markers) + 1))
                x = float(marker.get("x-percent", 0.0))
                y = float(marker.get("y-percent", 0.0))
                markers.append(
                    {
                        "number": number,
                        "x-percent": max(0.0, min(100.0, round(x, 2))),
                        "y-percent": max(0.0, min(100.0, round(y, 2))),
                    }
                )
            validated.append(
                {
                    "type": "image",
                    "path": str(path),
                    "source-name": str(item.get("source-name") or path.name),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "markers": markers,
                }
            )
        return validated

    def ask_bot(
        self,
        run_id: str | None,
        conversation: list[dict[str, str]],
        message: str,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """The Command Center assistant: context-aware, advisory only.

        Reads canonical state for the focused run (or the whole snapshot),
        answers in Swedish, and holds no authority whatsoever."""

        text = (message or "").strip()
        if not text:
            raise ValueError("Skriv en fråga till hjälpen.")
        from ..util import hash_json, hash_text, new_id, utc_now

        image_attachments = self._validated_assistant_attachments(attachments)

        context: dict[str, Any] = {}
        if run_id:
            raw = self.run_store.get(run_id)
            wps = raw.get("work-packages", {}) or {}
            context["focused-run"] = {
                "run-id": run_id,
                "project": raw.get("project-name") or vm.project_name_of(raw),
                "skill": raw.get("skill-id"),
                "state": raw.get("current-state"),
                "next-action": raw.get("next-action"),
                "verification": raw.get("verification-status"),
                "blocker": raw.get("blocker"),
                "work-packages": {
                    key[-3:]: {
                        "state": value.get("state"),
                        "engine": value.get("assigned-engine"),
                        "repairs": value.get("repair-loops"),
                        "blocker-reason": (value.get("blocker") or {}).get(
                            "blocker-reason"
                        ),
                    }
                    for key, value in sorted(wps.items())
                },
                "parked-criteria": raw.get("parked-criteria", []),
            }
            try:
                contract = self.run_store.get_contract(run_id)
                payload = contract.get("payload", {})
                context["contract"] = {
                    "goal": payload.get("goal", ""),
                    "open-questions": [
                        item.get("question")
                        for item in payload.get("decisive_questions", [])
                        if isinstance(item, dict)
                        and item.get("blocking")
                        and item.get("status", "OPEN") == "OPEN"
                    ],
                }
            except Exception:
                pass
            raw_events, _err = self._safe_events(run_id)
            context["recent-events"] = [
                {
                    "at": event.get("timestamp"),
                    "type": event.get("event-type"),
                }
                for event in raw_events[-8:]
            ]
        else:
            snapshot = self.snapshot()
            context["system"] = {
                "status": snapshot.system_status,
                "runs": [
                    {
                        "project": run.project_name,
                        "kind": run.kind,
                        "state": run.state,
                        "progress": run.progress_text,
                    }
                    for run in snapshot.runs
                    if not run.archived
                ],
                "pending-decisions": [
                    {"project": item.project_name, "title": item.title}
                    for item in snapshot.decisions
                ],
            }
        engine_id, adapter = (
            self._image_helper_adapter()
            if image_attachments
            else self._helper_adapter()
        )
        intent_id = "intent-owner-assistant"
        if run_id:
            try:
                intent_id = self.run_store.get(run_id).get(
                    "intent-id", intent_id
                )
            except Exception:
                pass
        package = {
            "context-package-id": new_id("ctx"),
            "context-role": "UNDERSTANDING",
            "purpose": "OWNER_ASSISTANT",
            # Adapters organize their invocation files under a run directory;
            # system-wide questions use a stable synthetic id.
            "run-id": run_id or "run-owner-assistant",
            "intent-id": intent_id,
            "kim-context": context,
            "conversation": conversation[-6:],
            "owner-message": text,
        }
        if image_attachments:
            package["attachments"] = image_attachments
        package["package-hash"] = hash_json(package)
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=package,
            output_schema=self.BOT_SCHEMA,
            instruction=(
                "Du är KIM OS-assistenten i Command Center och pratar med "
                "projektägaren (ingen programmerare). kim-context innehåller "
                "kanonisk KIM OS-state: körningar, arbetspaket, blockerare, "
                "kontrakt och händelser. conversation är er dialog hittills. "
                "Svara på svenska, kort och konkret, utan jargong. Förklara "
                "statusar, blockeringar, rapporter och kontrakt; föreslå vid "
                "behov vilken knapp i Command Center ägaren kan använda "
                "(GODKÄNN OCH KÖR, BEGÄR ÄNDRING, ACCEPTERA RESULTAT, "
                "ÅTERUPPTA, ARKIVERA …). Du har ingen som helst beslutsrätt "
                "och kan inte utföra åtgärder — påstå aldrig att du gjort "
                "något, och hitta aldrig på state som inte finns i kim-context. "
                "CANCELLED arbetspaket är normalt ersatta av senare omplanerade "
                "paket i samma körning; när verifieringen är PASS täcks deras "
                "kriterier av de VERIFIED paketen — beskriv dem aldrig som "
                "olevererade funktioner. Om attachments finns är de lokala "
                "bilder som ägaren uttryckligen har bifogat. Analysera bilden "
                "och använd de numrerade markeringarnas positioner när du "
                "förklarar, men anta inte att en markering i sig bevisar ett "
                "fel. Svara skannbart och kort: börja med den direkta slutsatsen, "
                "håll answer till högst tre korta stycken och lägg inga steg eller "
                "steg-rubriker där. Lägg i stället högst fyra konkreta nästa steg "
                "i steps. Välj högst två suggested-actions och bara sådana som "
                "faktiskt hjälper ägaren vidare."
            ),
        )
        if not result.ok or not result.normalized:
            failure = (result.failure or {}).get("failure-code", "ENGINE_FAILURE")
            raise KimOSError(f"Assistenten kunde inte svara ({failure}).")
        if run_id:
            try:
                self.run_store.save_invocation(
                    run_id,
                    {
                        "invocation-id": result.invocation_id or new_id("inv"),
                        "kind": "OWNER_ASSISTANT",
                        "engine-id": engine_id,
                        "created-at": utc_now(),
                        "owner-message-hash": (
                            hash_json(
                                {
                                    "message": text,
                                    "attachments": [
                                        item["sha256"] for item in image_attachments
                                    ],
                                }
                            )
                            if image_attachments
                            else hash_text(text)
                        ),
                        "attachment-count": len(image_attachments),
                    },
                )
            except Exception:
                pass
        return {"engine-id": engine_id, **result.normalized}

    # ------------------------------------------- bootstrap owner flow

    def classify_workspace(self, workspace: str) -> str:
        """MISSING | EMPTY | EXISTING | KIM_PROJECT — drives the new-project

        form's continue-on-existing flow."""

        target = Path(str(workspace)).resolve(strict=False)
        if not target.exists():
            return "MISSING"
        if not target.is_dir():
            return "EXISTING"
        if (target / "KIM-BOOTSTRAP").exists():
            return "KIM_PROJECT"
        if any(target.iterdir()):
            return "EXISTING"
        return "EMPTY"

    def start_understanding(
        self,
        *,
        purpose: str,
        workspace: str,
        constraints_text: str,
        actor: str,
        existing_project: bool = False,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if not purpose.strip():
            raise ValueError("Beskriv vad projektet ska åstadkomma")
        if not workspace.strip():
            raise ValueError("Välj var projektet ska ligga")
        constraints = [
            item.strip()
            for line in constraints_text.splitlines()
            for item in line.split(";")
            if item.strip()
        ]
        runtime = self._bootstrap()
        with self._action_lock:
            previous = runtime.set_progress_observer(progress)
            try:
                contract = runtime.create_project_run(
                    {
                        "project-purpose": purpose,
                        "requested-workspace": workspace,
                        "existing-project": existing_project,
                        "constraints-raw": constraints_text,
                        "constraints": constraints,
                        "constraints-derived": {
                            "items": constraints,
                            "source-field": "constraints-raw",
                            "derivation": "split-lines-then-semicolons-and-trim-items",
                        },
                        "actor-label": actor,
                        "project-name": Path(workspace).name,
                        "risk-level": "STANDARD",
                        "desired-engine": runtime.engine_id,
                        "technical-environment": "Inte angiven",
                        "additional-context": "",
                    }
                )
            finally:
                runtime.set_progress_observer(previous)
        return contract

    def request_contract_change(
        self,
        run_id: str,
        actor: str,
        change_text: str,
        *,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        if not change_text.strip():
            raise ValueError("Ändringstext krävs")
        runtime = self._bootstrap()
        with self._action_lock:
            previous = runtime.set_progress_observer(progress)
            try:
                return runtime.request_change(run_id, actor, change_text)
            finally:
                runtime.set_progress_observer(previous)

    def approve_and_run(
        self,
        run_id: str,
        actor: str,
        *,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """The single owner gate: bootstrap now; autonomous execution follows

        in the detached runner when the autonomous-execution setting is on."""

        runtime = self._bootstrap()
        with self._action_lock:
            # The contract view can outlive the bootstrap transition. Treat a
            # repeated click after a successful bootstrap as an idempotent
            # read of the already-created outcome instead of attempting a
            # second owner action against a terminal run.
            current = runtime.run_store.get(run_id)
            if current.get("current-state") == "COMPLETE":
                receipt = runtime.receipt_store.latest(run_id)
                if receipt and receipt.get("verification-result") == "PASS":
                    linked = [
                        item
                        for item in self.run_store.list()
                        if item.get("skill-id") == vm.EXECUTION_SKILL
                        and item.get("bootstrap-run-id") == run_id
                    ]
                    active_states = {
                        "INTENT_REGISTERED",
                        "APPROVED",
                        "PLANNED",
                        "RUNNING",
                        "VERIFYING",
                        "AWAITING_OWNER_RESULT_TEST",
                        "BLOCKED",
                        "VERIFICATION_FAILED",
                    }
                    active = [
                        item for item in linked if item.get("current-state") in active_states
                    ]
                    candidates = active or linked
                    existing_execution = max(
                        candidates,
                        key=lambda item: str(item.get("created-at", "")),
                        default=None,
                    )
                    return {
                        "receipt": receipt,
                        "bootstrap-run-id": run_id,
                        "execution-run-id": (
                            existing_execution.get("run-id")
                            if existing_execution is not None
                            else None
                        ),
                        "already-completed": True,
                    }
            contract = runtime.run_store.get_contract(run_id)
            from ..contracts import blocking_questions

            if blocking_questions(contract["payload"]):
                raise ValueError(
                    "Alla verkligt blockerande frågor måste lösas via BEGÄR ÄNDRING före godkännande."
                )
            previous = runtime.set_progress_observer(progress)
            try:
                runtime.approve_and_run(run_id, actor)
                result = runtime.execute_confirmed(run_id)
            finally:
                runtime.set_progress_observer(previous)
            receipt = result["receipt"]
            outcome: dict[str, Any] = {
                "receipt": receipt,
                "bootstrap-run-id": run_id,
                "execution-run-id": None,
            }
            if (
                receipt["verification-result"] == "PASS"
                and self.settings.load().get("autonomous-execution") is True
            ):
                execution_run = self._execution().create_execution_run(
                    bootstrap_runtime=runtime,
                    bootstrap_run_id=run_id,
                    actor_label=actor,
                )
                self._spawn_runner_locked(execution_run["run-id"])
                outcome["execution-run-id"] = execution_run["run-id"]
            return outcome

    def reject_contract(self, run_id: str, actor: str) -> dict[str, Any]:
        with self._action_lock:
            return self._bootstrap().reject_contract(run_id, actor)

    def cancel_bootstrap(self, run_id: str, actor: str) -> dict[str, Any]:
        with self._action_lock:
            return self._bootstrap().cancel_run(run_id, actor)

    # ------------------------------------------- execution owner flow

    def stop_execution(self, run_id: str, actor: str) -> dict[str, Any]:
        with self._action_lock:
            return self._execution().stop(run_id, actor)

    def owner_result_decision(
        self, run_id: str, actor: str, decision: str
    ) -> dict[str, Any]:
        with self._action_lock:
            return self._execution().owner_result_decision(run_id, actor, decision)

    def request_result_change(
        self, run_id: str, actor: str, change_text: str
    ) -> dict[str, Any]:
        with self._action_lock:
            outcome = self._execution().request_result_change(
                run_id, actor, change_text
            )
            self._spawn_runner_locked(run_id)
            return outcome

    def replan_blocked_run(
        self, run_id: str, actor: str, change_text: str = ""
    ) -> dict[str, Any]:
        """Owner decision on a blocked run: replan autonomously and continue.

        Optional guidance text is recorded as an immutable human input and
        handed to the planning engine; the replanning itself happens in the
        detached runner, never in the GUI process."""

        with self._action_lock:
            outcome = self._execution().request_blocked_replan(
                run_id, actor, change_text
            )
            self._spawn_runner_locked(run_id)
            return outcome

    def request_project_change(
        self, workspace: str, actor: str, change_text: str
    ) -> dict[str, Any]:
        """Owner change on a completed project: new execution run over the

        frozen contract in the workspace's KIM-BOOTSTRAP, planned from the
        change text in the detached runner."""

        with self._action_lock:
            run = self._execution().create_change_run_from_package(
                workspace=Path(str(workspace)), actor_label=actor, change_text=change_text
            )
            self._spawn_runner_locked(run["run-id"])
            return run

    def resume_execution(self, run_id: str) -> int:
        """Continue an interrupted or planned run in the detached runner."""

        with self._action_lock:
            return self._spawn_runner_locked(run_id)

    def _spawn_runner_locked(self, run_id: str) -> int:
        status = read_runner_status(self.paths, run_id)
        if is_runner_active(status):
            raise RunnerAlreadyActive(
                f"En körningsprocess är redan aktiv för {run_id} (pid {status.get('pid')})"
            )
        source_root = self.repo_root / "src"
        env = dict(os.environ)
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            f"{source_root}{os.pathsep}{existing}" if existing else str(source_root)
        )
        env.setdefault("PYTHONUTF8", "1")
        creationflags = 0
        if os.name == "nt":
            DETACHED_PROCESS = 0x00000008
            CREATE_NEW_PROCESS_GROUP = 0x00000200
            creationflags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "kim_os.exec_runner",
                "--run-id",
                run_id,
                "--state-root",
                str(self.paths.root),
                "--repo-root",
                str(self.repo_root),
            ],
            cwd=str(self.repo_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            close_fds=True,
        )
        return process.pid

    # --------------------------------------------------------------- autopilot
    #
    # Prototype blow-through mode: an advisory engine answers the owner's part
    # of every pending decision so runs never stop and wait. The engine's
    # answer is authoritative for the flow but is always logged with the
    # AUTOPILOT actor label — never as the owner — and every safety boundary
    # (no push, no deploy, no live CAD/CAM write) is untouched.

    AUTOPILOT_LIMIT = 5

    AUTOPILOT_ANSWER_SCHEMA: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["answers_text"],
        "properties": {"answers_text": {"type": "string"}},
    }

    AUTOPILOT_RESULT_SCHEMA: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["decision", "change_text"],
        "properties": {
            "decision": {
                "type": "string",
                "enum": ["ACCEPT_RESULT", "REQUEST_CHANGE"],
            },
            "change_text": {"type": "string"},
        },
    }

    AUTOPILOT_REPLAN_SCHEMA: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["guidance"],
        "properties": {"guidance": {"type": "string"}},
    }

    _AUTOPILOT_PREAMBLE = (
        "Du är AUTOPILOT i KIM OS prototyp-läge. Ägaren har uttryckligen valt "
        "att du svarar i ägarens ställe så att körningen inte stannar; ditt "
        "svar blir styrande för flödet och loggas som AUTOPILOT, aldrig som "
        "ägaren. Svara så gott du kan utifrån kontraktets mål och omfattning, "
        "utan följdfrågor. "
    )

    def autopilot_enabled(self) -> bool:
        return self.settings.load().get("autopilot") is True

    def set_autopilot(self, enabled: bool) -> dict[str, Any]:
        updated = self.settings.update({"autopilot": bool(enabled)})
        if enabled:
            # Switching on grants a fresh intervention budget per run.
            self._autopilot_counts.clear()
        return updated

    def autopilot_handle(self, run_id: str, kind: str) -> dict[str, Any]:
        """One autopilot intervention on a pending owner decision.

        kind is the DecisionVM kind (CONTRACT_APPROVAL | RESULT_TEST |
        BLOCKED_RUN). Returns what was done; LIMIT_REACHED means the run has
        used its autopilot budget and now waits for the real owner."""

        count = self._autopilot_counts.get(run_id, 0)
        if count >= self.AUTOPILOT_LIMIT:
            outcome = {"run-id": run_id, "kind": kind, "action": "LIMIT_REACHED"}
            self._autopilot_log(outcome)
            return outcome
        self._autopilot_counts[run_id] = count + 1
        if kind == "CONTRACT_APPROVAL":
            handler = self._autopilot_contract
        elif kind == "RESULT_TEST":
            handler = self._autopilot_result
        elif kind == "BLOCKED_RUN":
            handler = self._autopilot_blocked
        else:
            raise ValueError(f"Okänd beslutstyp för autopiloten: {kind}")
        try:
            outcome = handler(run_id)
        except InvalidTransitionError as exc:
            # Someone else acted first (the owner, another window, a watcher):
            # the decision is gone, so there is nothing to retry or pause.
            outcome = {"action": "SUPERSEDED", "detail": str(exc)}
        except RunnerAlreadyActive as exc:
            # A runner is already working the run (e.g. a replan in progress).
            # Back off instead of re-attempting every tick — tight loops here
            # burned the whole intervention budget in under a minute.
            outcome = {"action": "RETRY_LATER", "detail": str(exc)}
        except KimOSError as exc:
            # Engine trouble is transient — unavailable helper, failed
            # invocation, empty draft. The GUI retries after a delay instead
            # of muting the run; the intervention budget bounds the retries.
            outcome = {"action": "RETRY_LATER", "detail": str(exc)}
        outcome["run-id"] = run_id
        outcome["kind"] = kind
        self._autopilot_log(outcome)
        return outcome

    def _autopilot_log(self, outcome: dict[str, Any]) -> None:
        """Append every autopilot outcome to logs/autopilot.log.

        Observability only — the GUI's toasts vanish after seconds, so this
        file is the record of what the autopilot tried and why it backed off.
        Logging must never block or fail the decision itself."""

        try:
            from ..util import utc_now

            record = {"at": utc_now(), **outcome}
            record.pop("detail", None)
            if outcome.get("detail"):
                record["detail"] = str(outcome["detail"])[:400]
            path = self.paths.logs / "autopilot.log"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _autopilot_contract(self, run_id: str) -> dict[str, Any]:
        from ..contracts import blocking_questions

        contract = self.run_store.get_contract(run_id)
        payload = contract.get("payload", {})
        blocking = blocking_questions(payload)
        if not blocking:
            outcome = self.approve_and_run(run_id, "AUTOPILOT")
            return {
                "action": "APPROVED",
                "engine-id": None,
                "execution-run-id": outcome.get("execution-run-id"),
            }
        lines = []
        for question in blocking:
            qid = question.get("question_id", "?")
            lines.append(f"{qid}: {question.get('question', '')}")
        questions_text = "\n\n".join(lines)
        engine_id, normalized = self._autopilot_invoke(
            run_id,
            purpose="AUTOPILOT_CONTRACT_ANSWERS",
            extra={"decisive-questions": questions_text},
            schema=self.AUTOPILOT_ANSWER_SCHEMA,
            instruction=(
                self._AUTOPILOT_PREAMBLE
                + "Fältet decisive-questions innehåller kontraktets blockerande "
                "frågor. answers_text: skriv ägarens svar på varje fråga, en "
                "rad per fråga i formatet 'Svar på <id>: ...', med konkreta "
                "val som låter arbetet fortsätta."
            ),
        )
        text = str(normalized.get("answers_text", "")).strip()
        if not text:
            raise KimOSError("Autopiloten fick inget svarsutkast på frågorna.")
        self.request_contract_change(run_id, f"AUTOPILOT ({engine_id})", text)
        return {"action": "ANSWERED_QUESTIONS", "engine-id": engine_id, "detail": text}

    def _autopilot_result(self, run_id: str) -> dict[str, Any]:
        verification = ""
        try:
            receipt = self.receipt_store.latest(run_id)
            verification = str((receipt or {}).get("verification-result", ""))
        except Exception:
            pass
        engine_id, normalized = self._autopilot_invoke(
            run_id,
            purpose="AUTOPILOT_RESULT_DECISION",
            extra={"verification-result": verification},
            schema=self.AUTOPILOT_RESULT_SCHEMA,
            instruction=(
                self._AUTOPILOT_PREAMBLE
                + "Körningen väntar på ägarens resultattest (fältet "
                "verification-result visar den oberoende verifieringen). "
                "decision: ACCEPT_RESULT om verifieringen passerat och inget "
                "i underlaget talar emot; annars REQUEST_CHANGE med en kort, "
                "konkret change_text. change_text lämnas tom vid ACCEPT_RESULT."
            ),
        )
        actor = f"AUTOPILOT ({engine_id})"
        if normalized.get("decision") == "ACCEPT_RESULT":
            self.owner_result_decision(run_id, actor, "ACCEPT_RESULT")
            return {"action": "RESULT_ACCEPTED", "engine-id": engine_id}
        text = str(normalized.get("change_text", "")).strip()
        if not text:
            raise KimOSError("Autopiloten begärde ändring utan ändringstext.")
        self.request_result_change(run_id, actor, text)
        return {
            "action": "RESULT_CHANGE_REQUESTED",
            "engine-id": engine_id,
            "detail": text,
        }

    def _autopilot_blocked(self, run_id: str) -> dict[str, Any]:
        raw_run: dict[str, Any] = {}
        try:
            raw_run = self.run_store.get(run_id)
        except Exception:
            pass
        blocker = raw_run.get("blocker") or {}
        engine_id, normalized = self._autopilot_invoke(
            run_id,
            purpose="AUTOPILOT_REPLAN_GUIDANCE",
            extra={"blocker": blocker, "run-state": raw_run.get("current-state")},
            schema=self.AUTOPILOT_REPLAN_SCHEMA,
            instruction=(
                self._AUTOPILOT_PREAMBLE
                + "Körningen är blockerad (fältet blocker beskriver varför). "
                "guidance: kort, konkret vägledning till omplaneringen — vad "
                "som gick fel och vad som bör justeras för att komma vidare."
            ),
        )
        guidance = str(normalized.get("guidance", "")).strip()
        self.replan_blocked_run(run_id, f"AUTOPILOT ({engine_id})", guidance)
        return {"action": "REPLANNED", "engine-id": engine_id, "detail": guidance}

    def _autopilot_invoke(
        self,
        run_id: str,
        *,
        purpose: str,
        extra: dict[str, Any],
        schema: dict[str, Any],
        instruction: str,
    ) -> tuple[str, dict[str, Any]]:
        raw_run: dict[str, Any] = {}
        try:
            raw_run = self.run_store.get(run_id)
        except Exception:
            pass
        payload: dict[str, Any] = {}
        try:
            contract = self.run_store.get_contract(run_id)
            payload = contract.get("payload", {})
        except Exception:
            pass
        engine_id, adapter = self._helper_adapter()
        from ..util import hash_json, new_id, utc_now

        package = {
            "context-package-id": new_id("ctx"),
            "context-role": "UNDERSTANDING",
            "purpose": purpose,
            "run-id": run_id,
            "intent-id": raw_run.get("intent-id"),
            "project-name": raw_run.get("project-name") or vm.project_name_of(raw_run),
            "contract-goal": payload.get("goal", ""),
            "contract-scope": list(payload.get("scope", []))[:12],
            **extra,
        }
        package["package-hash"] = hash_json(package)
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=package,
            output_schema=schema,
            instruction=instruction,
        )
        if not result.ok or not result.normalized:
            failure = (result.failure or {}).get("failure-code", "ENGINE_FAILURE")
            raise KimOSError(f"Autopiloten kunde inte få ett svar ({failure}).")
        record = {
            "invocation-id": result.invocation_id or new_id("inv"),
            "kind": "AUTOPILOT_DECISION",
            "engine-id": engine_id,
            "purpose": purpose,
            "created-at": utc_now(),
        }
        try:
            self.run_store.save_invocation(run_id, record)
        except Exception:
            pass  # bookkeeping must never block the decision itself
        return engine_id, result.normalized

    # ------------------------------------------------- archive and removal

    TERMINAL_STATES = frozenset({"COMPLETE", "FAILED", "CANCELLED", "SUPERSEDED"})

    def _archive_path(self, run_id: str):
        return self.paths.run(run_id) / "owner-archive.json"

    def is_archived(self, run_id: str) -> bool:
        record = self._safe_json(self._archive_path(run_id))
        return bool(record and record.get("archived") is True)

    def archive_run(self, run_id: str, actor: str) -> None:
        """Hide a finished run from the working views.

        Archiving is owner-visibility metadata only: the run's ledger,
        receipts and work packages stay untouched and fully readable under
        Historik. Only terminal runs can be archived — anything the system
        or the owner still owes a decision stays visible."""

        run = self.run_store.get(run_id)
        if run.get("current-state") not in self.TERMINAL_STATES:
            raise KimOSError(
                "Endast avslutade körningar kan arkiveras. Avsluta körningen "
                "först (ACCEPTERA/AVVISA/AVBRYT)."
            )
        from ..util import utc_now, write_json_projection

        write_json_projection(
            self._archive_path(run_id),
            {"archived": True, "at": utc_now(), "actor-label": actor},
        )

    def unarchive_run(self, run_id: str, actor: str) -> None:
        from ..util import utc_now, write_json_projection

        write_json_projection(
            self._archive_path(run_id),
            {"archived": False, "at": utc_now(), "actor-label": actor},
        )

    def archive_project(self, workspace: str, actor: str) -> int:
        """Archive every run of a project; refuses while any run is active."""

        runs = self._workspace_runs(workspace)
        if not runs:
            raise KimOSError(f"Inga körningar hittades för {workspace}")
        active = [
            run["run-id"]
            for run in runs
            if run.get("current-state") not in self.TERMINAL_STATES
        ]
        if active:
            raise KimOSError(
                "Projektet har körningar som inte är avslutade. Avsluta dem "
                f"först: {', '.join(active)}"
            )
        for run in runs:
            self.archive_run(run["run-id"], actor)
        return len(runs)

    def delete_project_folder(self, workspace: str, actor: str) -> str:
        """Move a project's workspace folder to the Recycle Bin (reversible).

        Nothing is hard-deleted: the folder can be restored from Papperskorgen
        and the canonical run history stays intact. Guards: the path must be a
        known project workspace, every run of it must be terminal, and the
        state root/repo can never be targeted."""

        runs = self._workspace_runs(workspace)
        if not runs:
            raise KimOSError(
                f"Sökvägen är inte en känd KIM OS-projektrot: {workspace}"
            )
        active = [
            run["run-id"]
            for run in runs
            if run.get("current-state") not in self.TERMINAL_STATES
        ]
        if active:
            raise KimOSError(
                "Projektet har körningar som inte är avslutade. Avsluta dem "
                f"först: {', '.join(active)}"
            )
        target = Path(workspace).resolve(strict=False)
        for forbidden in (self.paths.root, self.repo_root):
            if target == forbidden.resolve(strict=False):
                raise KimOSError("Denna mapp kan aldrig tas bort härifrån.")
        if not target.is_dir():
            raise KimOSError(f"Mappen finns inte längre: {target}")
        self._recycle(target)
        for run in runs:
            self.archive_run(run["run-id"], actor)
        return str(target)

    def _workspace_runs(self, workspace: str) -> list[dict[str, Any]]:
        wanted = str(Path(workspace).resolve(strict=False))
        return [
            run
            for run in self.run_store.list()
            if str(Path(str(run.get("project-workspace", ""))).resolve(strict=False))
            == wanted
        ]

    @staticmethod
    def _recycle(target: Path) -> None:
        """Send a folder to the Windows Recycle Bin via the shell API."""

        if os.name != "nt":
            raise KimOSError("Papperskorgen är endast tillgänglig på Windows.")
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_uint16),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", wintypes.LPVOID),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        FO_DELETE = 3
        FOF_ALLOWUNDO = 0x0040
        FOF_NOCONFIRMATION = 0x0010
        FOF_SILENT = 0x0004
        operation = SHFILEOPSTRUCTW()
        operation.wFunc = FO_DELETE
        operation.pFrom = str(target) + "\x00"  # double-null-terminated list
        operation.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))  # type: ignore[attr-defined]
        if result != 0 or operation.fAnyOperationsAborted:
            raise KimOSError(
                f"Mappen kunde inte flyttas till Papperskorgen (kod {result})."
            )

    # ------------------------------------------------------------- helpers

    def validated_launcher(self, raw_run: dict[str, Any]) -> str | None:
        """Only a launcher that is a real file directly in the canonical

        project workspace qualifies; nothing from free text is executed."""

        workspace_text = raw_run.get("project-workspace")
        if not workspace_text:
            return None
        workspace = Path(str(workspace_text)).resolve(strict=False)
        if not workspace.is_dir():
            return None
        candidates = sorted(
            list(workspace.glob("START-*.cmd")) + list(workspace.glob("START-*.bat")),
            key=lambda item: (len(item.name), item.name),
        )
        for candidate in candidates:
            resolved = candidate.resolve(strict=False)
            if resolved.parent == workspace and resolved.is_file():
                return str(resolved)
        return None

    def open_launcher(self, raw_run: dict[str, Any]) -> str:
        launcher = self.validated_launcher(raw_run)
        if launcher is None:
            raise KimOSError("Ingen validerad startfil finns i projektroten.")
        os.startfile(launcher)  # type: ignore[attr-defined]
        return launcher

    _EXECUTABLE_SUFFIXES = {
        ".cmd", ".bat", ".exe", ".ps1", ".lnk", ".msi", ".vbs", ".js", ".com", ".scr",
    }

    def _confine(self, path: str) -> Path:
        """Only paths inside the state root or a canonical project workspace

        may be opened; run projections are data, never a license to execute
        or open arbitrary locations."""

        resolved = Path(path).resolve(strict=False)
        roots = [self.paths.root]
        for run in self.run_store.list():
            workspace = run.get("project-workspace")
            if workspace:
                roots.append(Path(str(workspace)).resolve(strict=False))
        for root in roots:
            try:
                resolved.relative_to(root)
                return resolved
            except ValueError:
                continue
        raise KimOSError(
            f"Sökvägen ligger utanför KIM OS-godkända områden: {resolved}"
        )

    def open_folder(self, path: str) -> None:
        target = self._confine(path)
        if not target.is_dir():
            raise KimOSError(f"Mappen finns inte: {target}")
        os.startfile(str(target))  # type: ignore[attr-defined]

    def open_file(self, path: str) -> None:
        target = self._confine(path)
        if target.suffix.lower() in self._EXECUTABLE_SUFFIXES:
            raise KimOSError(
                "Körbara filer öppnas inte härifrån; använd ÖPPNA PROGRAMMET "
                "som bara startar en validerad launcher."
            )
        if not target.is_file():
            raise KimOSError(f"Filen finns inte: {target}")
        os.startfile(str(target))  # type: ignore[attr-defined]

    def actor_label(self) -> str:
        return os.environ.get("USERNAME", "local-owner")

    def load_settings(self) -> dict[str, Any]:
        return self.settings.load()

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        return self.settings.update(changes)
