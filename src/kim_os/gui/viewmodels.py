"""Pure view models: canonical KIM OS state in, display data out.

No Qt imports, no I/O, no side effects. Everything shown in the Command
Center is derived here from canonical records so the mapping is unit-testable
and the GUI can never fabricate status from widget state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import texts

TONE_OK = "ok"          # green: PASS / VERIFIED / READY
TONE_WORKING = "working"  # blue
TONE_WAITING = "waiting"  # yellow: waiting / blocked on owner
TONE_ERROR = "error"     # red
TONE_IDLE = "idle"       # gray

BOOTSTRAP_SKILL = "project.bootstrap.v1"
EXECUTION_SKILL = "project.execute.v1"

_ACTIVE_WP_STATES = {"RUNNING", "TESTING", "REPAIRING", "REVIEWING"}

_BOOTSTRAP_TONES = {
    "UNDERSTANDING": TONE_WORKING,
    "RUNNING": TONE_WORKING,
    "VERIFYING": TONE_WORKING,
    "AWAITING_OWNER_APPROVAL": TONE_WAITING,
    "BLOCKED": TONE_WAITING,
    "COMPLETE": TONE_OK,
    "APPROVED": TONE_WORKING,
    "PLANNED": TONE_WORKING,
    "FAILED": TONE_ERROR,
    "VERIFICATION_FAILED": TONE_ERROR,
    "CANCELLED": TONE_IDLE,
    "SUPERSEDED": TONE_IDLE,
}

_EXECUTION_TONES = {
    "APPROVED": TONE_WORKING,
    "PLANNED": TONE_WORKING,
    "RUNNING": TONE_WORKING,
    "VERIFYING": TONE_WORKING,
    "AWAITING_OWNER_RESULT_TEST": TONE_WAITING,
    "BLOCKED": TONE_WAITING,
    "COMPLETE": TONE_OK,
    "FAILED": TONE_ERROR,
    "CANCELLED": TONE_IDLE,
}

_WP_TONES = {
    "VERIFIED": TONE_OK,
    "BLOCKED": TONE_WAITING,
    "FAILED": TONE_ERROR,
    "CANCELLED": TONE_IDLE,
    "QUEUED": TONE_IDLE,
    "READY": TONE_IDLE,
}


def parse_utc(timestamp: Any) -> datetime | None:
    if not isinstance(timestamp, str) or not timestamp:
        return None
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None


def format_elapsed(start: Any, end: Any = None, *, now: datetime | None = None) -> str:
    begin = parse_utc(start)
    if begin is None:
        return "—"
    finish = parse_utc(end) or now or datetime.now(timezone.utc)
    seconds = max(0, int((finish - begin).total_seconds()))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_clock(timestamp: Any) -> str:
    moment = parse_utc(timestamp)
    if moment is None:
        return "—"
    return moment.astimezone().strftime("%H:%M")


def format_datetime(timestamp: Any) -> str:
    moment = parse_utc(timestamp)
    if moment is None:
        return "—"
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def format_age(timestamp: Any, *, now: datetime | None = None) -> str:
    moment = parse_utc(timestamp)
    if moment is None:
        return "—"
    seconds = max(0, int(((now or datetime.now(timezone.utc)) - moment).total_seconds()))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 86400:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} d"


def project_name_of(run: dict[str, Any]) -> str:
    name = run.get("project-name")
    if name:
        return str(name)
    workspace = run.get("project-workspace")
    if workspace:
        return Path(str(workspace)).name
    return run.get("run-id", "okänt projekt")


@dataclass(frozen=True)
class WorkPackageVM:
    wp_id: str
    number: str          # "WP-013"
    goal: str
    state: str
    state_label: str
    symbol: str
    tone: str
    engine: str | None
    engine_name: str
    repair_loops: int
    attempts: int
    started_at: Any = None
    ended_at: Any = None
    blocker_reason: str | None = None
    blocker_label: str = ""
    allowed_paths: tuple[str, ...] = ()
    verification_commands: tuple[str, ...] = ()
    last_review: dict[str, Any] | None = None
    last_result: dict[str, Any] | None = None


def wp_vm(state_entry: dict[str, Any], record: dict[str, Any] | None) -> WorkPackageVM:
    wp_id = state_entry.get("wp-id", "")
    number = "WP-" + wp_id.rsplit("-", 1)[-1] if "-" in wp_id else wp_id
    state = str(state_entry.get("state", "QUEUED"))
    blocker = state_entry.get("blocker") or {}
    reason = blocker.get("blocker-reason")
    engine = state_entry.get("assigned-engine")
    goal = ""
    allowed: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    if record:
        goal = str(record.get("goal", ""))
        allowed = tuple(record.get("allowed-paths", ()))
        commands = tuple(record.get("verification-commands", ()))
    return WorkPackageVM(
        wp_id=wp_id,
        number=number,
        goal=goal,
        state=state,
        state_label=texts.WP_STATE_LABELS.get(state, state),
        symbol=texts.WP_STATE_SYMBOLS.get(state, "○"),
        tone=_WP_TONES.get(state, TONE_WORKING),
        engine=engine,
        engine_name=texts.ENGINE_NAMES.get(str(engine), str(engine or "—")),
        repair_loops=int(state_entry.get("repair-loops", 0) or 0),
        attempts=len(state_entry.get("attempts", []) or []),
        started_at=state_entry.get("started-at"),
        ended_at=state_entry.get("ended-at"),
        blocker_reason=reason,
        blocker_label=texts.BLOCKER_REASON_LABELS.get(str(reason), str(reason or "")),
        allowed_paths=allowed,
        verification_commands=commands,
        last_review=state_entry.get("last-review"),
        last_result=state_entry.get("last-result"),
    )


@dataclass(frozen=True)
class BlockerVM:
    reason: str
    reason_label: str
    resolution: str
    needs_owner: bool
    what_happened: str
    already_tried: tuple[str, ...]
    needed_from_owner: str
    detail: dict[str, Any] = field(default_factory=dict)


def blocker_vm(run: dict[str, Any], wps: list[WorkPackageVM]) -> BlockerVM | None:
    blocker = run.get("blocker")
    if not blocker:
        return None
    reason = str(blocker.get("blocker-reason", "OKÄND"))
    resolution = str(blocker.get("resolution-condition", ""))
    blocked_wps = [wp for wp in wps if wp.state == "BLOCKED"]
    happened_parts = [texts.BLOCKER_REASON_LABELS.get(reason, reason)]
    for wp in blocked_wps:
        if wp.blocker_label:
            happened_parts.append(f"{wp.number}: {wp.blocker_label}")
    tried: list[str] = []
    for wp in wps:
        if wp.repair_loops:
            tried.append(f"{wp.number}: {wp.repair_loops} reparationsförsök")
        if wp.attempts > 1:
            tried.append(f"{wp.number}: {wp.attempts} körförsök")
    if resolution == "AUTOMATIC_RECOVERY":
        needed = "Ingenting — körningen kan återupptas automatiskt."
    elif resolution == "OWNER_DECISION_REQUIRED":
        needed = (
            "Ditt beslut: PLANERA OM OCH FORTSÄTT (skriv gärna en instruktion), "
            "ÅTERUPPTA (kör samma plan igen), eller AVBRYT KÖRNINGEN."
        )
    else:
        needed = resolution or "Se detaljer."
    return BlockerVM(
        reason=reason,
        reason_label=texts.BLOCKER_REASON_LABELS.get(reason, reason),
        resolution=resolution,
        needs_owner=resolution == "OWNER_DECISION_REQUIRED",
        what_happened="\n".join(happened_parts),
        already_tried=tuple(tried),
        needed_from_owner=needed,
        detail=dict(blocker),
    )


@dataclass(frozen=True)
class RunVM:
    run_id: str
    kind: str            # "BOOTSTRAP" | "EXECUTION"
    project_name: str
    workspace: str
    state: str
    state_label: str
    tone: str
    next_action: str
    next_action_label: str
    started_at: Any
    ended_at: Any
    updated_at: Any
    elapsed: str
    last_event: str
    last_event_label: str
    verification: str | None
    report_path: str | None
    parked_criteria: tuple[dict[str, Any], ...]
    work_packages: tuple[WorkPackageVM, ...]
    wp_verified: int
    wp_total_active: int
    blocker: BlockerVM | None
    runner_active: bool
    runner_phase: str | None
    runner_heartbeat: Any
    is_active: bool
    bootstrap_run_id: str | None = None
    planner_engine: str | None = None
    archived: bool = False

    @property
    def progress_text(self) -> str:
        if self.wp_total_active:
            return f"{self.wp_verified} / {self.wp_total_active} verifierade"
        return ""


def run_vm(
    run: dict[str, Any],
    *,
    wp_records: dict[str, dict[str, Any]] | None = None,
    runner_status: dict[str, Any] | None = None,
    runner_active: bool = False,
    archived: bool = False,
    now: datetime | None = None,
) -> RunVM:
    skill = str(run.get("skill-id", ""))
    kind = "EXECUTION" if skill == EXECUTION_SKILL else "BOOTSTRAP"
    state = str(run.get("current-state", ""))
    labels = texts.EXECUTION_STATE_LABELS if kind == "EXECUTION" else texts.BOOTSTRAP_STATE_LABELS
    tones = _EXECUTION_TONES if kind == "EXECUTION" else _BOOTSTRAP_TONES
    wp_states = run.get("work-packages", {}) or {}
    wps = tuple(
        wp_vm(entry, (wp_records or {}).get(wp_id))
        for wp_id, entry in sorted(wp_states.items())
    )
    active_wps = [wp for wp in wps if wp.state != "CANCELLED"]
    verified = sum(1 for wp in active_wps if wp.state == "VERIFIED")
    next_action = str(run.get("next-action", ""))
    last_event = str(run.get("last-event", ""))
    active = state in {
        "INTENT_REGISTERED",
        "UNDERSTANDING",
        "AWAITING_OWNER_APPROVAL",
        "APPROVED",
        "PLANNED",
        "RUNNING",
        "VERIFYING",
        "AWAITING_OWNER_RESULT_TEST",
        "BLOCKED",
        "VERIFICATION_FAILED",
    }
    # A run that waits on the owner is not accruing work time: freeze the
    # elapsed clock at the last state change instead of counting wall time.
    elapsed_end = run.get("ended-at")
    if elapsed_end is None and (
        state
        in {
            "AWAITING_OWNER_RESULT_TEST",
            "AWAITING_OWNER_APPROVAL",
            "BLOCKED",
        }
        or run.get("next-action") == "ANSWER_DECISIVE_QUESTIONS"
    ):
        elapsed_end = run.get("updated-at")
    planner = run.get("planner") or {}
    planner_engine = (
        str(planner.get("engine-id"))
        if planner.get("source") == "ENGINE" and planner.get("engine-id")
        else None
    )
    return RunVM(
        run_id=str(run.get("run-id", "")),
        kind=kind,
        project_name=project_name_of(run),
        workspace=str(run.get("project-workspace", "")),
        state=state,
        state_label=labels.get(state, state),
        tone=tones.get(state, TONE_IDLE),
        next_action=next_action,
        next_action_label=texts.NEXT_ACTION_LABELS.get(next_action, next_action),
        started_at=run.get("started-at") or run.get("created-at"),
        ended_at=run.get("ended-at"),
        updated_at=run.get("updated-at"),
        elapsed=format_elapsed(
            run.get("started-at") or run.get("created-at"), elapsed_end, now=now
        ),
        last_event=last_event,
        last_event_label=texts.EVENT_LABELS.get(last_event, last_event),
        verification=run.get("verification-status"),
        report_path=run.get("report-path"),
        parked_criteria=tuple(run.get("parked-criteria", []) or []),
        work_packages=wps,
        wp_verified=verified,
        wp_total_active=len(active_wps),
        blocker=blocker_vm(run, list(wps)),
        runner_active=runner_active,
        runner_phase=(runner_status or {}).get("phase"),
        runner_heartbeat=(runner_status or {}).get("heartbeat-at"),
        is_active=active,
        bootstrap_run_id=run.get("bootstrap-run-id"),
        planner_engine=planner_engine,
        archived=archived,
    )


@dataclass(frozen=True)
class EngineVM:
    engine_id: str
    name: str
    status: str          # AVAILABLE / WORKING / UNAVAILABLE / ERROR / PROBING
    status_label: str
    tone: str
    version: str
    roles: tuple[str, ...]
    role_labels: tuple[str, ...]
    detail: str = ""
    current_wp: str = ""


def engine_vm(
    engine_id: str,
    capability: dict[str, Any] | None,
    *,
    working_on: str = "",
    probing: bool = False,
    error: str = "",
) -> EngineVM:
    name = texts.ENGINE_NAMES.get(engine_id, engine_id)
    if probing:
        status = "PROBING"
        tone = TONE_IDLE
    elif error:
        status = "ERROR"
        tone = TONE_ERROR
    elif capability is None:
        status = "UNKNOWN"
        tone = TONE_IDLE
    elif capability.get("status") == "AVAILABLE":
        status = "WORKING" if working_on else "AVAILABLE"
        tone = TONE_WORKING if working_on else TONE_OK
    else:
        status = "UNAVAILABLE"
        tone = TONE_IDLE
    roles = tuple((capability or {}).get("supported-roles", ()) or ())
    return EngineVM(
        engine_id=engine_id,
        name=name,
        status=status,
        status_label=texts.ENGINE_STATUS_LABELS.get(status, status),
        tone=tone,
        version=str((capability or {}).get("client-version", "") or ""),
        roles=roles,
        role_labels=tuple(texts.ROLE_LABELS.get(role, role) for role in roles),
        detail=error,
        current_wp=working_on,
    )


@dataclass(frozen=True)
class DecisionVM:
    run_id: str
    kind: str            # CONTRACT_APPROVAL | RESULT_TEST | BLOCKED_RUN
    project_name: str
    title: str
    why: str
    waiting_since: Any
    waiting_text: str
    tone: str = TONE_WAITING


def decisions_from_runs(runs: list[RunVM], *, now: datetime | None = None) -> list[DecisionVM]:
    items: list[DecisionVM] = []
    for run in runs:
        if run.kind == "BOOTSTRAP" and run.state == "AWAITING_OWNER_APPROVAL":
            items.append(
                DecisionVM(
                    run_id=run.run_id,
                    kind="CONTRACT_APPROVAL",
                    project_name=run.project_name,
                    title="Förståelsekontrakt väntar på ditt beslut",
                    why="KIM OS behöver ditt godkännande innan något byggs.",
                    waiting_since=run.updated_at,
                    waiting_text=format_age(run.updated_at, now=now),
                )
            )
        elif (
            run.kind == "BOOTSTRAP"
            and run.next_action == "ANSWER_DECISIVE_QUESTIONS"
        ):
            items.append(
                DecisionVM(
                    run_id=run.run_id,
                    kind="CONTRACT_APPROVAL",
                    project_name=run.project_name,
                    title="Kontraktet har frågor som kräver dina svar",
                    why=(
                        "Analysen är klar men avgörande frågor är öppna. "
                        "Besvara dem via BEGÄR ÄNDRING i kontraktet."
                    ),
                    waiting_since=run.updated_at,
                    waiting_text=format_age(run.updated_at, now=now),
                )
            )
        elif run.kind == "EXECUTION" and run.state == "AWAITING_OWNER_RESULT_TEST":
            items.append(
                DecisionVM(
                    run_id=run.run_id,
                    kind="RESULT_TEST",
                    project_name=run.project_name,
                    title="Resultat redo att testas",
                    why="Det autonoma arbetet är klart och verifierat. Bara du kan acceptera resultatet.",
                    waiting_since=run.updated_at,
                    waiting_text=format_age(run.updated_at, now=now),
                )
            )
        elif (
            run.state == "BLOCKED"
            and (run.blocker is None or run.blocker.needs_owner)
            and not run.runner_active
        ):
            # A blocked run with an active runner is already being replanned;
            # showing (or auto-answering) the decision again would double-act.
            items.append(
                DecisionVM(
                    run_id=run.run_id,
                    kind="BLOCKED_RUN",
                    project_name=run.project_name,
                    title="Körning blockerad — behöver ditt beslut",
                    why=(run.blocker.reason_label if run.blocker else "Se detaljer."),
                    waiting_since=run.updated_at,
                    waiting_text=format_age(run.updated_at, now=now),
                )
            )
    return items


@dataclass(frozen=True)
class EventVM:
    sequence: int
    timestamp: Any
    clock: str
    event_type: str
    label: str
    detail: str
    technical: dict[str, Any]


def event_vm(event: dict[str, Any]) -> EventVM:
    event_type = str(event.get("event-type", ""))
    payload = event.get("payload", {}) or {}
    label = texts.EVENT_LABELS.get(event_type, event_type)
    detail = ""
    if event_type == "EXPERIMENTAL.WP_STATE_CHANGED":
        wp = str(payload.get("wp-id", ""))
        number = "WP-" + wp.rsplit("-", 1)[-1] if wp else ""
        to_state = str(payload.get("to", ""))
        label = f"{number}: {texts.WP_STATE_LABELS.get(to_state, to_state)}"
        engine = payload.get("engine-id") or payload.get("assigned-engine")
        if engine:
            detail = texts.ENGINE_NAMES.get(str(engine), str(engine))
    elif event_type == "EXPERIMENTAL.WP_CREATED":
        wp = str(payload.get("wp-id", ""))
        number = "WP-" + wp.rsplit("-", 1)[-1] if wp else ""
        label = f"Arbetspaket {number} skapat"
        detail = str(payload.get("goal", ""))[:120]
    elif event_type == "RUN_PLANNED":
        count = payload.get("work-package-count")
        if count is not None:
            detail = f"{count} arbetspaket"
    elif event_type == "EXPERIMENTAL.OWNER_RESULT_DECISION":
        detail = str(payload.get("decision", ""))
    elif event_type == "RUN_BLOCKED":
        reason = str((payload.get("blocker") or {}).get("blocker-reason", ""))
        detail = texts.BLOCKER_REASON_LABELS.get(reason, reason)
    return EventVM(
        sequence=int(event.get("sequence", 0)),
        timestamp=event.get("timestamp"),
        clock=format_clock(event.get("timestamp")),
        event_type=event_type,
        label=label,
        detail=detail,
        technical={
            "event-id": event.get("event-id"),
            "event-type": event_type,
            "from-state": event.get("from-state"),
            "to-state": event.get("to-state"),
        },
    )


@dataclass(frozen=True)
class ContractVM:
    run_id: str
    project_name: str
    revision: str        # "r2"
    revision_id: str
    contract_hash: str
    goal: str
    scope: tuple[Any, ...]
    out_of_scope: tuple[Any, ...]
    defaults: tuple[Any, ...]
    acceptance_criteria: tuple[Any, ...]
    risks: tuple[Any, ...]
    blocking_questions: tuple[Any, ...]
    future_gates: tuple[Any, ...]
    workspace_root: str
    run_state: str = ""
    next_action: str = ""


def contract_vm(contract: dict[str, Any], run: dict[str, Any]) -> ContractVM:
    payload = contract.get("payload", {}) or {}
    defaults = tuple(
        item
        for item in payload.get("reversible_defaults", [])
        if item.get("selection_status") == "AUTO_SELECTED"
    )
    questions = tuple(
        item
        for item in payload.get("decisive_questions", [])
        if item.get("blocking") is True and item.get("status", "OPEN") == "OPEN"
    )
    return ContractVM(
        run_id=str(run.get("run-id", "")),
        project_name=project_name_of(run),
        revision=f"r{contract.get('revision-number', '?')}",
        revision_id=str(contract.get("contract-revision-id", "")),
        contract_hash=str(contract.get("contract-hash", "")),
        goal=str(payload.get("goal", "")),
        scope=tuple(payload.get("scope", ())),
        out_of_scope=tuple(payload.get("out_of_scope", ())),
        defaults=defaults,
        acceptance_criteria=tuple(payload.get("acceptance_criteria", ())),
        risks=tuple(payload.get("risks", ())),
        blocking_questions=questions,
        future_gates=tuple(payload.get("future_system_gates", ())),
        workspace_root=str(payload.get("workspace_root", "")),
        run_state=str(run.get("current-state", "")),
        next_action=str(run.get("next-action", "")),
    )


def contract_clipboard_text(contract: ContractVM) -> str:
    """Whole contract as plain Swedish-labelled text for the clipboard."""

    def block(title: str, values: tuple) -> list[str]:
        lines = [title]
        if not values:
            lines.append("  (inga)")
        for value in values:
            if isinstance(value, dict):
                lines.append(
                    "  - "
                    + "; ".join(
                        f"{key}: {item}"
                        for key, item in value.items()
                        if item not in (None, "")
                    )
                )
            else:
                lines.append(f"  - {value}")
        lines.append("")
        return lines

    parts: list[str] = [
        f"FÖRSTÅELSEKONTRAKT — {contract.project_name}",
        f"Revision: {contract.revision}  ({contract.revision_id})",
        f"Contract hash: {contract.contract_hash}",
        "",
        "JAG FÖRSTÅR ATT DU VILL",
        f"  {contract.goal}",
        "",
    ]
    parts += block("DETTA SKA BYGGAS", contract.scope)
    parts += block("DETTA SKA INTE GÖRAS", contract.out_of_scope)
    parts += block("TEKNISKA STANDARDVAL", contract.defaults)
    parts += block("RESULTATET ÄR GODKÄNT NÄR", contract.acceptance_criteria)
    parts += block("RISKER / BEGRÄNSNINGAR", contract.risks)
    parts += block("FRÅGOR SOM KRÄVER DITT BESLUT", contract.blocking_questions)
    parts += block("FRAMTIDA SYSTEMGATES", contract.future_gates)
    parts += ["PROJEKTROT", f"  {contract.workspace_root}"]
    return "\n".join(parts)


@dataclass(frozen=True)
class ReceiptVM:
    receipt_id: str
    run_id: str
    result: str
    tone: str
    issued_at: Any
    owner_acceptance: str
    verification_target: str
    independence: str
    integrity: str       # "PASS" | "FAIL"
    criteria: tuple[dict[str, Any], ...]
    technical: dict[str, Any]


def receipt_vm(receipt: dict[str, Any], *, integrity_ok: bool = True) -> ReceiptVM:
    result = str(receipt.get("verification-result", ""))
    tone = TONE_OK if result == "PASS" else (TONE_ERROR if result == "FAIL" else TONE_WAITING)
    verifier = receipt.get("verifier", {}) or {}
    return ReceiptVM(
        receipt_id=str(receipt.get("receipt-id", "")),
        run_id=str(receipt.get("run-id", "")),
        result=result,
        tone=tone,
        issued_at=receipt.get("issued-at"),
        owner_acceptance=str(receipt.get("owner-result-acceptance", "")),
        verification_target=str(receipt.get("verification-target", "")),
        independence=str(verifier.get("independence-level", "")),
        integrity="PASS" if integrity_ok else "FAIL",
        criteria=tuple(receipt.get("criterion-results", ())),
        technical=dict(receipt),
    )


@dataclass(frozen=True)
class ResultVM:
    run: RunVM
    verification: str
    tone: str
    wp_verified: int
    wp_total: int
    tests_passed: int
    tests_total: int
    repair_loops: int
    engines_used: tuple[str, ...]
    reviews_by: tuple[str, ...]
    known_limitations: tuple[str, ...]
    parked: tuple[dict[str, Any], ...]
    receipt: ReceiptVM | None
    launcher_path: str | None
    report_path: str | None


def result_vm(
    run: RunVM,
    report: dict[str, Any] | None,
    receipt: ReceiptVM | None,
    launcher_path: str | None,
) -> ResultVM:
    report = report or {}
    tests = report.get("tests", []) or []
    flat: list[dict[str, Any]] = []
    for group in tests:
        if isinstance(group, list):
            flat.extend(item for item in group if isinstance(item, dict))
        elif isinstance(group, dict):
            flat.append(group)
    passed = sum(1 for item in flat if item.get("exit-code") == 0)
    engines = sorted(
        {wp.engine for wp in run.work_packages if wp.engine and wp.state != "CANCELLED"}
    )
    reviews = sorted(
        {
            str(item.get("engine"))
            for item in report.get("reviews", []) or []
            if item.get("engine")
        }
    )
    verification = str(
        report.get("verification-result") or run.verification or "OKÄND"
    )
    tone = TONE_OK if verification == "PASS" else (
        TONE_ERROR if verification == "FAIL" else TONE_WAITING
    )
    return ResultVM(
        run=run,
        verification=verification,
        tone=tone,
        wp_verified=run.wp_verified,
        wp_total=run.wp_total_active,
        tests_passed=passed,
        tests_total=len(flat),
        repair_loops=int(report.get("repair-loops", 0) or 0),
        engines_used=tuple(texts.ENGINE_NAMES.get(str(e), str(e)) for e in engines),
        reviews_by=tuple(texts.ENGINE_NAMES.get(e, e) for e in reviews),
        known_limitations=tuple(report.get("known-limitations", ()) or ()),
        parked=run.parked_criteria,
        receipt=receipt,
        launcher_path=launcher_path,
        report_path=run.report_path,
    )


@dataclass(frozen=True)
class ProjectVM:
    name: str
    workspace: str
    latest_run: RunVM | None
    runs: tuple[RunVM, ...]
    open_decisions: int
    tone: str


def projects_from_runs(runs: list[RunVM]) -> list[ProjectVM]:
    grouped: dict[str, list[RunVM]] = {}
    for run in runs:
        key = run.workspace or run.run_id
        grouped.setdefault(key, []).append(run)
    projects: list[ProjectVM] = []
    for workspace, items in grouped.items():
        ordered = sorted(items, key=lambda r: str(r.started_at or ""), reverse=True)
        latest = ordered[0] if ordered else None
        decisions = decisions_from_runs(items)
        name = next((r.project_name for r in ordered if r.project_name), Path(workspace).name)
        projects.append(
            ProjectVM(
                name=name,
                workspace=workspace,
                latest_run=latest,
                runs=tuple(ordered),
                open_decisions=len(decisions),
                tone=latest.tone if latest else TONE_IDLE,
            )
        )
    return sorted(projects, key=lambda p: p.name.lower())


@dataclass(frozen=True)
class SnapshotVM:
    system_status: str
    system_status_label: str
    system_tone: str
    runs: tuple[RunVM, ...]
    active_runs: tuple[RunVM, ...]
    decisions: tuple[DecisionVM, ...]
    results_waiting: tuple[RunVM, ...]
    projects: tuple[ProjectVM, ...]
    current_execution: RunVM | None
    active_project_count: int
    generated_at: Any = None
    recent_events: tuple[EventVM, ...] = ()


def snapshot_vm(runs: list[RunVM], *, now: datetime | None = None) -> SnapshotVM:
    decisions = decisions_from_runs(runs, now=now)
    working = [
        run
        for run in runs
        if (
            (run.kind == "EXECUTION" and run.state in {"APPROVED", "PLANNED", "RUNNING", "VERIFYING"})
            or (run.kind == "BOOTSTRAP" and run.state in {"UNDERSTANDING", "RUNNING", "VERIFYING"})
            or run.runner_active
        )
        # Understanding that finished with open decisive questions is waiting
        # for the owner, not working.
        and run.next_action != "ANSWER_DECISIVE_QUESTIONS"
    ]
    if working:
        status = "WORKING"
        tone = TONE_WORKING
    elif decisions:
        status = "WAITING_FOR_OWNER"
        tone = TONE_WAITING
    else:
        status = "READY"
        tone = TONE_OK
    active = [run for run in runs if run.is_active]
    results = [
        run
        for run in runs
        if run.kind == "EXECUTION" and run.state == "AWAITING_OWNER_RESULT_TEST"
    ]
    executions = [run for run in working if run.kind == "EXECUTION"]
    current = (
        max(executions, key=lambda run: str(run.updated_at or ""))
        if executions
        else None
    )
    # Archived runs stay readable in Historik but leave the working views.
    projects = projects_from_runs([run for run in runs if not run.archived])
    active_projects = {run.workspace for run in active}
    return SnapshotVM(
        system_status=status,
        system_status_label=texts.SYSTEM_STATUS.get(status, status),
        system_tone=tone,
        runs=tuple(runs),
        active_runs=tuple(active),
        decisions=tuple(decisions),
        results_waiting=tuple(results),
        projects=tuple(projects),
        current_execution=current,
        active_project_count=len(active_projects),
    )
