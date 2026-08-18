# Experimental Runtime v0.1

- Status: `EXPERIMENTAL_RUNTIME`
- Definition packet: `DRAFT / PROPOSED — NOT ACTIVE`
- Formal owner signing: `NOT IMPLEMENTED`
- Persistent governing memory: `DISABLED`

Detta dokument beskriver implementationen och är inte en aktivering eller en parallell authority-källa.

## Intern arkitektur

```text
kim-os.ps1
  → ConsoleUI (authority-free)
  → KimRuntime (guards + lifecycle orchestration)
      ├── SkillRegistry: project.bootstrap.v1 only
      ├── NavigationManifest: system views only
      ├── EngineRegistry
      │   ├── CodexAdapter: implemented, experimental
      │   ├── Claude: detection only
      │   └── Grok: unavailable
      ├── FileRunStore
      ├── FileApprovalStore
      ├── EventLedger
      ├── FileReceiptStore
      ├── FileCheckpointStore
      ├── DisabledMemoryStore
      ├── ProjectBootstrapSkill
      └── BootstrapVerifier
```

UI väljer aldrig åt användaren. Alla mutationer går via core-metoder som validerar state, exact contract revision/hash och workspace boundary. Definitionernas formella authority snapshot skapas inte; experimentella action-bindings redovisas explicit i stället.

## State-layout

```text
%LOCALAPPDATA%\KIM-CADCAM-Agentic-OS\experimental-v0.1\
├── runs\
│   └── <run-id>\
│       ├── run.json                    # mutable projection from events
│       ├── intent.json                 # immutable
│       ├── contracts\revision-NNNN.json
│       ├── inputs\<input-id>.json
│       └── invocations\                # context schemas, raw stdout/stderr summaries
├── events\<run-id>.jsonl               # append-only hash chain
├── approvals\<run-id>\<action-id>.json # immutable experimental actions
├── receipts\<run-id>\<receipt-id>.json # immutable
├── checkpoints\<run-id>\<cp-id>.json   # immutable, self-hashed
├── config\settings.json                # safe execution preferences only
└── logs\                                # reserved for local diagnostics
```

`KIM_OS_STATE_ROOT` eller `--state-root` kan override:a root för isolerade tester. Normal drift använder alltid `%LOCALAPPDATA%`.

## Event integrity

Varje JSONL-event innehåller event-id/type, strikt per-run sequence, run/intent, timestamp, actor, causation/correlation, payload, previous hash och event hash. Hashen beräknas över canonical JSON utan `event-hash`. Append vägras om befintlig kedja inte verifieras.

Neutrala lifecycle-händelser använder canonical eventnamn där semantiken matchar. Händelser som skulle kunna misstolkas som formell OOD-001-authority använder `EXPERIMENTAL.*`-namespace.

## Workspace write boundary

Runtime normaliserar target, kräver att parent redan finns, nekar source-repot och state-rooten, nekar alla befintliga non-empty targets och visar exact write proposal. En separat `CONFIRM_WORKSPACE_WRITE` action krävs. Writer skapar endast:

```text
<project-root>\KIM-BOOTSTRAP\
```

med de fjorton planeringsartefakterna och ett hashat manifest. Valfri `git init` ingår i samma visade proposal. Ingen remote eller push körs. Project structure i kontraktet är endast ett proposal och skapas inte.

## Codex-adapter

Adaptern kör `codex --version`, `codex --help` och `codex exec --help` före capability claim. Varje flagga läggs endast till om den observerats lokalt. Invocationen använder stdin, separat runtime-katalog, read-only sandbox och ephemeral context när flaggorna finns. `--output-schema` och `--output-last-message` används endast när de stöds.

stdout, stderr, exit code, context hash, client version, model identity/version eller `UNKNOWN`, latency och normalized result/failure registreras. UNDERSTANDING och VERIFICATION får separata context-package-id:n. Adapterprompter förbjuder tools, writes, network, authority, approval och governing memory.

## Checkpoint och resume

Checkpoint binder run/intent, skill/version, contract revision/hash, state, event cursor/hash, adapter identity/version, artifact hashes, experimental approval status och verification status. Checkpointets egen hash, eventkedjans prefix, approval binding, contract och artifacts revalideras före resume.

Pre-execution block utan checkpoint använder `PRE_EXECUTION_UNBLOCK`. Efter execution/checkpoint går resume alltid via `BLOCKED → PLANNED` och en ny pre-execution checkpoint innan en ny `EXECUTION_STARTED`.

## Kända begränsningar

- File stores saknar extern trust root, locking mellan flera processer och full multi-file transactionality.
- Owner identity är en lokal actor label, inte verifierad identitet.
- Codex model-id/version kan vara `UNKNOWN` när CLI:n inte exponerar dem.
- Samma Codex-adapterfamilj används för understanding och verification; faktisk independence rapporteras som Level 1.
- Existing-project workflow, corrective retry UI och persistent memory proposals är inte implementerade.
- En processkrasch mitt under första staging-write kan lämna en dold stagingkatalog; runtime skriver då inte vidare blint.
