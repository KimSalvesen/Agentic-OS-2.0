# KIM / CADCAM Agentic OS

## KIM OS Launcher v0.1 EXPERIMENTAL

Repositoryt innehåller nu en första lokalt användbar `EXPERIMENTAL_RUNTIME`. Definition packet v0.2 under [`docs/definition/`](docs/definition/) är fortfarande `DRAFT / PROPOSED — NOT ACTIVE`. Runtime-koden hävdar varken `DEFINITION_PACK_APPROVED`, `RUNTIME_IMPLEMENTATION_ALLOWED`, formell `OWNER_DECISION`, aktiverad `STANDARD` eller persistent governing memory.

README är ett icke-normerande index. Definitionernas framtida normerande betydelse finns endast i en exakt version under `docs/definition/` efter en separat, giltig ägaraktivering.

### Start

Krav: Windows och Python 3.10 eller senare med PySide6. Codex CLI krävs för verkliga understanding- och verification-körningar; Claude/Grok CLI används för autonom exekvering.

Normal användning — dubbelklicka:

    START-KIM-OS.cmd

Det öppnar det grafiska Command Center ([dokumentation](docs/runtime/COMMAND-CENTER-V0.1.md)). En valfri skrivbordsgenväg skapas med `CREATE-DESKTOP-SHORTCUT.ps1`.

Terminal-CLI:t finns kvar som fallback/diagnostik och arbetar mot samma state:

```powershell
.\kim-os.ps1
```

Launchern hittar `py -3` eller `python`, ändrar inte global PowerShell-policy och installerar ingenting. `kim-os.cmd` är en tunn dubbelklicks-wrapper; PowerShell-scriptet är canonical CLI-launcher.

### Vad som fungerar

- exakt en experimentell domain skill: `project.bootstrap.v1@1.0.0`;
- meny för nytt projekt, aktiva runs, väntande beslut, receipts och säkra preferences;
- immutable intent, supplemental human input och contract revisions;
- `APPROVE`, `REQUEST_CHANGE`, `REJECT` och `CANCEL` som spårbara `EXPERIMENTAL_OWNER_ACTION`;
- riktig Codex CLI-adapter med lokal version-/flag-detektering, read-only separata contexts och normaliserade failures;
- avgränsat `KIM-BOOTSTRAP/`-paket i en ny eller tom project root;
- append-only JSONL Event Ledger med SHA-256-hashkedja och tamper detection;
- verifierade checkpoints, `--resume`, separat verification-context och immutable receipt;
- deterministic local verification av schema, scope, kriterier, förbjudna filer och hashes.

Systemvyer kommer från ett authority-fritt Navigation Manifest och är inte skills. Claude CLI kan capability-detekteras men har ingen adapter i v0.1. Grok-adapter saknas.

### Vad som är experimental

Alla lokala owner actions är märkta:

```text
EXPERIMENTAL_OWNER_ACTION
Experimental approval — not cryptographically owner-signed
```

De är explicita och hashbundna men uppfyller inte `OOD-001` och normaliseras aldrig till en formell `OWNER_DECISION`. Codex-verifiering använder ett separat context men samma adapterfamilj; runtime rapporterar därför sanningsenligt `INDEPENDENCE_LEVEL_1` och gör inget Level 2+-anspråk.

File stores ger tamper evidence, inte ett externt trust root, OS-härdad append-only-lagring eller transaktioner över flera filer. Det är en känd experimentell begränsning tills framtida beslut om OOD-002.

### Vad som är avstängt

- formal owner signing och identity assurance;
- `DEFINITION_PACK_APPROVED` och `RUNTIME_IMPLEMENTATION_ALLOWED`;
- governing memory elevation till `OWNER_DECISION`, `PROJECT_FACT`, `STANDARD` eller `APPROVED_LEARNING`;
- automatiska approvals, high-risk automation och externa sidoeffekter;
- existing-project workflow;
- scheduling och Command Center;
- webb-UI, databas, cloud services, remote, push och deployment;
- Builder Methods Agent OS, ClaudeToolkit och FusionToolpaths.

### Runtime-state location

Default på Windows:

```text
%LOCALAPPDATA%\KIM-CADCAM-Agentic-OS\experimental-v0.1\
```

Layouten beskrivs i [`docs/runtime/EXPERIMENTAL-RUNTIME-V0.1.md`](docs/runtime/EXPERIMENTAL-RUNTIME-V0.1.md). State ligger utanför source-repot och ignoreras även defensivt om en testoverride pekar in i repot.

### Återuppta en run

```powershell
.\kim-os.ps1 --resume <run-id>
```

Pre-execution approval kan återöppnas från immutable run/contract records. När execution har börjat krävs ett verifierat checkpoint; fri konversationshistorik används aldrig som resume-källa. Hash-, artifact- eller contract-mismatch ger `CHECKPOINT_REJECTED` och ingen progression.

### Tester

```powershell
$env:PYTHONPATH = "$PWD\src"
python -m unittest discover -s tests -v
```

Unit/integrationstester använder en deterministic mock och förbrukar ingen AI-användning. Det verkliga, lilla Codex smoke-testet är explicit opt-in:

```powershell
$env:KIM_RUN_CODEX_SMOKE = '1'
python -m unittest tests.test_codex_smoke -v
```

Smoke-testet använder en ny read-only, ephemeral Codex-context och kan förbruka Codex-användning.

### Återställ experimentell state

Stäng launchern och flytta state-katalogen till en backup. Nästa start skapar en ny tom layout:

```powershell
$state = Join-Path $env:LOCALAPPDATA 'KIM-CADCAM-Agentic-OS\experimental-v0.1'
$backup = "$state.backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
Move-Item -LiteralPath $state -Destination $backup
```

Project workspaces och deras `KIM-BOOTSTRAP/`-paket påverkas inte av detta. Backupen kan granskas eller tas bort separat.

## Definition packet v0.2

1. [Owner Contract](docs/definition/OWNER-CONTRACT.md)
2. [System Boundaries](docs/definition/SYSTEM-BOUNDARIES.md)
3. [Authority Model](docs/definition/AUTHORITY-MODEL.md)
4. [Work Areas](docs/definition/WORK-AREAS.md)
5. [Recurring Tasks](docs/definition/RECURRING-TASKS.md)
6. [Memory Model](docs/definition/MEMORY-MODEL.md)
7. [Skill Contract](docs/definition/SKILL-CONTRACT.md)
8. [Adapter Contract](docs/definition/ADAPTER-CONTRACT.md)
9. [Run Lifecycle](docs/definition/RUN-LIFECYCLE.md)
10. [Vertical Slice 001](docs/definition/VERTICAL-SLICE-001.md)
11. [Acceptance and Evaluation](docs/definition/ACCEPTANCE-AND-EVALUATION.md)

Aktuell packetstatus är fortsatt `DEFINITION_PACK_V0_2_READY_FOR_OWNER_REVIEW`.
