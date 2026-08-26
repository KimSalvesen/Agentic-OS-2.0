"""Owner-facing Swedish strings for the Command Center.

Technical identifiers stay English (they are data, not UI copy); everything
the owner reads in the normal flow lives here so wording stays consistent.
"""

from __future__ import annotations

APP_TITLE = "KIM / CADCAM AGENTIC OS"
APP_SUBTITLE = "Command Center — EXPERIMENTAL"

NAV_ITEMS = (
    ("overview", "Översikt"),
    ("new-project", "Nytt projekt"),
    ("projects", "Projekt"),
    ("runs", "Aktiva körningar"),
    ("decisions", "Väntande beslut"),
    ("results", "Resultat att testa"),
    ("engines", "Agenter"),
    ("history", "Historik / Kvitton"),
    ("settings", "Inställningar"),
)

NAV_GROUPS = (
    ("START", (("overview", "Översikt"), ("new-project", "Nytt projekt"))),
    ("ARBETE", (("projects", "Projekt"), ("runs", "Aktiva körningar"))),
    (
        "BEHÖVER DIG",
        (("decisions", "Väntande beslut"), ("results", "Resultat att testa")),
    ),
    (
        "SYSTEM",
        (
            ("engines", "Agenter"),
            ("history", "Historik / Kvitton"),
            ("settings", "Inställningar"),
        ),
    ),
)

SYSTEM_STATUS = {
    "READY": "REDO",
    "WORKING": "ARBETAR",
    "BLOCKED": "BLOCKERAD",
    "WAITING_FOR_OWNER": "VÄNTAR PÅ DIG",
}

# Bootstrap (project.bootstrap.v1) run states.
BOOTSTRAP_STATE_LABELS = {
    "DRAFT": "Utkast",
    "INTENT_REGISTERED": "Intent registrerad",
    "UNDERSTANDING": "Analyserar projektet",
    "AWAITING_OWNER_APPROVAL": "Väntar på ditt godkännande",
    "APPROVED": "Godkänd",
    "PLANNED": "Planerad",
    "RUNNING": "Arbetar",
    "VERIFYING": "Verifierar",
    "VERIFICATION_FAILED": "Verifiering misslyckades",
    "COMPLETE": "Klar",
    "FAILED": "Misslyckad",
    "CANCELLED": "Avbruten",
    "SUPERSEDED": "Ersatt",
    "BLOCKED": "Blockerad",
}

# Execution (project.execute.v1) run states.
EXECUTION_STATE_LABELS = {
    "APPROVED": "Godkänd — väntar på planering",
    "PLANNED": "Planerad",
    "RUNNING": "Autonom exekvering",
    "VERIFYING": "Verifierar resultatet",
    "AWAITING_OWNER_RESULT_TEST": "Resultat väntar på ditt test",
    "COMPLETE": "Accepterad och klar",
    "BLOCKED": "Blockerad",
    "FAILED": "Misslyckad",
    "CANCELLED": "Avbruten",
}

WP_STATE_LABELS = {
    "QUEUED": "I kö",
    "READY": "Redo",
    "RUNNING": "Implementeras",
    "TESTING": "Testas",
    "REPAIRING": "Repareras",
    "REVIEWING": "Granskas",
    "VERIFIED": "Verifierat",
    "BLOCKED": "Blockerat",
    "FAILED": "Misslyckat",
    "CANCELLED": "Avbrutet",
}

WP_STATE_SYMBOLS = {
    "QUEUED": "○",
    "READY": "○",
    "RUNNING": "●",
    "TESTING": "●",
    "REPAIRING": "●",
    "REVIEWING": "●",
    "VERIFIED": "✓",
    "BLOCKED": "⚠",
    "FAILED": "✗",
    "CANCELLED": "⊘",
}

ENGINE_NAMES = {"claude": "Claude", "codex": "Codex", "grok": "Grok", "mock": "Mock"}

ENGINE_STATUS_LABELS = {
    "AVAILABLE": "REDO",
    "WORKING": "ARBETAR",
    "UNAVAILABLE": "EJ TILLGÄNGLIG",
    "ERROR": "FEL",
    "PROBING": "SÖKER…",
    "UNKNOWN": "OKÄND",
}

ROLE_LABELS = {
    "UNDERSTANDING": "Förståelse",
    "PLANNING": "Planering",
    "EXECUTION": "Implementation",
    "REPAIR": "Reparation",
    "VERIFICATION": "Verifiering",
    "REVIEW": "Granskning",
    "FALSIFICATION": "Falsifiering",
    "TEST": "Test",
}

BLOCKER_REASON_LABELS = {
    "WORK_PACKAGES_BLOCKED_OR_FAILED": "Ett eller flera arbetspaket kunde inte slutföras",
    "REPAIR_LOOP_BUDGET_EXHAUSTED": "Reparationsbudgeten är förbrukad",
    "IDENTICAL_FAILURE_REPEATED": "Samma fel återkom flera gånger",
    "ELAPSED_BUDGET_EXHAUSTED": "Tidsbudgeten är förbrukad",
    "CHANGE_PLAN_REJECTED": "Ändringsbegäran kunde inte planeras",
    "PROCESS_INTERRUPTED": "Processen avbröts — kan återupptas",
    "SCOPE_VIOLATION": "Arbete utanför tillåtet område upptäcktes",
    "OWNER_DECISION_REQUIRED": "Ditt beslut krävs",
    "NO_ENGINE_AVAILABLE": "Ingen motor är tillgänglig",
}

# Human-readable timeline lines per ledger event type.
EVENT_LABELS = {
    "INTENT_REGISTERED": "Projektbeskrivning registrerad",
    "UNDERSTANDING_STARTED": "Analys startad",
    "UNDERSTANDING_READY": "Förståelsekontrakt klart",
    "CONTRACT_REVISION_CREATED": "Ny kontraktsrevision skapad",
    "CHANGE_REQUESTED": "Ändring begärd",
    "OWNER_APPROVAL_RECORDED": "Godkännande registrerat",
    "RUN_APPROVED": "Körning godkänd",
    "EXECUTION_STARTED": "Autonom exekvering startad",
    "RUN_PLANNED": "Arbetspaket planerade",
    "RUN_BLOCKED": "Körningen blockerades",
    "RUN_UNBLOCKED": "Körningen återupptogs",
    "RUN_CANCELLED": "Körningen avbröts",
    "RUN_COMPLETED": "Körningen slutförd",
    "VERIFICATION_STARTED": "Verifiering startad",
    "VERIFICATION_COMPLETED": "Verifiering klar",
    "RECEIPT_ISSUED": "Kvitto utfärdat",
    "CHECKPOINT_CREATED": "Checkpoint sparad",
    "STOP_APPLIED": "Stopp begärt av ägaren",
    "EXPERIMENTAL.EXECUTION_RUN_CREATED": "Exekveringskörning skapad",
    "EXPERIMENTAL.WP_CREATED": "Arbetspaket skapat",
    "EXPERIMENTAL.WP_STATE_CHANGED": "Arbetspaket bytte status",
    "EXPERIMENTAL.AUTONOMOUS_WORK_COMPLETE": "Autonomt arbete klart — väntar på ditt test",
    "EXPERIMENTAL.OWNER_RESULT_DECISION": "Ägarbeslut om resultatet",
    "EXPERIMENTAL.REVERIFICATION_REQUIRED": "Omverifiering krävs",
    "EXPERIMENTAL.ENVELOPE_REVOKED": "Godkännandet återkallades",
}

RUNNER_PHASE_LABELS = {
    "STARTING": "startar",
    "PLANNING": "planerar arbetspaket",
    "PLANNING_CHANGE": "planerar ändring",
    "REPLANNING": "planerar om efter blockering",
    "RETRYING_TRANSIENT": "försöker igen efter motorfel",
    "EXECUTING": "exekverar",
    "ENDED": "avslutad",
    "ERROR": "fel — se logg",
}

NEXT_ACTION_LABELS = {
    "ANSWER_DECISIVE_QUESTIONS": "Besvara avgörande frågor i kontraktet",
    "OWNER_RESULT_TEST": "Prova resultatet och fatta beslut",
    "OWNER_DECISION_REQUIRED": "Ditt beslut krävs",
    "EXECUTE": "Fortsätter automatiskt",
    "PLAN_EXECUTION": "Planering väntar",
    "PLAN_EXECUTION_CHANGE": "Ändringsplanering väntar",
    "REPLAN_BLOCKED": "Omplanering begärd — fortsätter automatiskt",
    "AWAIT_OWNER_APPROVAL": "Väntar på ditt godkännande",
    "NONE": "Ingen åtgärd",
}

APPROVAL_DISCLOSURE_AUTONOMOUS = (
    "GODKÄNN OCH KÖR omfattar: bootstrap-paketet och därefter autonom exekvering "
    "(plan, bygge, test, reparation, oberoende granskning) i exakt den visade "
    "projektroten. Push, deploy, externa konton och CAD/CAM-write förblir spärrade. "
    "Körningen slutar alltid med att du själv provar resultatet."
)
APPROVAL_DISCLOSURE_BOOTSTRAP_ONLY = (
    "GODKÄNN OCH KÖR skapar endast bootstrap-paketet i den visade projektroten. "
    "Autonom exekvering är avstängd i Inställningar."
)

AUTOPILOT_ON = "AUTOPILOT: PÅ"
AUTOPILOT_OFF = "AUTOPILOT: AV"
AUTOPILOT_DISCLOSURE = (
    "AUTOPILOT är ett prototyp-läge: en AI svarar i ditt ställe på alla "
    "väntande beslut — kontraktsgodkännanden, avgörande frågor, resultattest "
    "och blockeringar — så att körningarna inte stannar. Varje svar loggas "
    "som AUTOPILOT, aldrig som du, och efter "
    "5 ingripanden per körning väntar körningen på dig igen. Push, deploy och "
    "CAD/CAM-write förblir spärrade. Slå på?"
)
AUTOPILOT_ACTION_LABELS = {
    "APPROVED": "Autopiloten godkände kontraktet.",
    "ANSWERED_QUESTIONS": "Autopiloten besvarade kontraktets frågor.",
    "RESULT_ACCEPTED": "Autopiloten accepterade resultatet.",
    "RESULT_CHANGE_REQUESTED": "Autopiloten begärde ändring av resultatet.",
    "REPLANNED": "Autopiloten begärde omplanering av den blockerade körningen.",
    "LIMIT_REACHED": "Autopilotens gräns är nådd — körningen väntar på dig.",
    "RETRY_LATER": "Autopiloten fick ett tillfälligt fel — försöker igen om några minuter.",
    "SUPERSEDED": "Beslutet hann redan hanteras på annat håll.",
}
AUTOPILOT_PAUSED_TOOLTIP = (
    "Autopiloten har pausat en eller flera körningar efter fel som kräver dig. "
    "Öppna Väntande beslut för att hantera dem, eller slå av och på autopiloten "
    "för att ge nya försök."
)

NOT_AUTHORIZED = "EJ BEHÖRIGT"
NO_PENDING_DECISIONS = "Inga beslut väntar på dig."
NO_ACTIVE_RUNS = "Inga aktiva körningar."
NO_RESULTS = "Inga resultat väntar på test."
NO_BLOCKING_QUESTIONS = "Inga ytterligare beslut krävs."
