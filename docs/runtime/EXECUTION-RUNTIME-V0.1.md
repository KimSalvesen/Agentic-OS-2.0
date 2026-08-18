# Execution Runtime v0.1 — project.execute.v1

- Status: `EXPERIMENTAL_RUNTIME`
- Formal owner signing: `NOT IMPLEMENTED`
- Persistent governing memory: `DISABLED`

Detta dokument beskriver implementationen av autonom execution ovanpå den
experimentella bootstrap-runtimen. Det är inte en aktivering av
definitionspaketet och ingen parallell authority-källa.

## Flöde

```text
bootstrap COMPLETE (PASS receipt)          befintligt KIM-BOOTSTRAP-paket
        │                                             │
        └────────► ExecutionRuntime.create_execution_run[_from_package]
                             │  (härledd fryst kontraktsrevision,
                             │   APPROVE_AND_RUN_EXECUTION-action,
                             │   PREAUTHORIZED_EXECUTION_ENVELOPE write-set ["**"])
                        APPROVED
                             │ plan(): PLANNING-engine (Claude först) → validerad plan
                             │         annars deterministisk fallback; immutabla
                             │         work packages (hash-bundna till kontrakt+envelope)
                        PLANNED
                             │ execute(): ExecutionSupervisor
                        RUNNING ── WP-loop: READY→RUNNING→TESTING→REVIEWING→VERIFIED
                             │        ├─ KIM OS kör verification commands själv
                             │        ├─ repair-loop med budgetar + failure memory
                             │        ├─ scope-vakt: snapshot-diff mot allowed globs
                             │        └─ oberoende review (Level 2 när två motorer finns)
                        VERIFYING (helhets-AC-täckning, ledger-verifiering)
                             │ receipt + execution-report.json
                AWAITING_OWNER_RESULT_TEST
                             │ owner: ACCEPT_RESULT | REQUEST_CHANGE | REJECT | STOP
                        COMPLETE / PLANNED / CANCELLED
```

## Sanningskällor

Inga nya stores: run.json-projektion, immutable work packages under
`runs/<run-id>/work-packages/`, event ledger (`EXPERIMENTAL.WP_CREATED`,
`EXPERIMENTAL.WP_STATE_CHANGED`, `EXPERIMENTAL.AUTONOMOUS_WORK_COMPLETE`,
`EXPERIMENTAL.OWNER_RESULT_DECISION` med flera), receipts, checkpoints.
Engine-output är aldrig authority; planer valideras och lagras innan de får
exekveras, och testevidens produceras av KIM OS egna subprocess-körningar.

## Engine-routing

Deterministisk tabell i `engines/router.py`: Claude → planning/review,
Codex → implementation/repair (workspace-write sandbox), Grok →
falsifiering/test/verifiering. Fallback i fast ordning när en motor saknas;
verifieringsval föredrar annan motor än executorn (Level 2) och degraderar
ärligt till Level 1 (separat context).

## Gränser

- Externa/högrisk-actions är DENY i envelope: push, deploy, secrets, moln,
  publication, systemändringar, CAD/CAM-write, machine control.
- Work packages får inte skriva i `KIM-BOOTSTRAP/**` eller `.git/**`.
- STOP/CANCEL fungerar tvärprocess via projektionen; supervisorn kontrollerar
  före varje nytt steg.
- Restart-recovery: RUNNING/REPAIRING → READY (omkörning är säker inom
  allowed paths + deterministiska tester), TESTING/REVIEWING → TESTING.
- Budgetar per WP: max 3 repair-loops, max 2 identiska failures, max
  30 min elapsed; uttömd budget → BLOCKED med OWNER_DECISION_REQUIRED.

## Kvalificering

`scripts/qualify_real_engines.py` kör ett disposable projekt med riktiga
Codex- och Grok-processer startade av KIM OS. `scripts/run_toolholdervision_pilot.py`
kör den verkliga piloten från ToolHolderVisions KIM-BOOTSTRAP.
