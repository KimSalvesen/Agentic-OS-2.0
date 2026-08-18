Title: Vertical Slice 001
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar den första kompletta Launcher-till-receipt-kedjan för project.bootstrap.v1 och dess exakta v0.1-gränser.
Depends on: SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; MEMORY-MODEL.md; SKILL-CONTRACT.md; ADAPTER-CONTRACT.md; RUN-LIFECYCLE.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Vertical Slice 001

## 1. Definition och mål

`VERTICAL-SLICE-001` definierar, men implementerar inte, den första sammanhängande kedjan:

```text
Launcher
→ registrerat user intent
→ understanding contract
→ owner gate
→ adapter selection
→ execution
→ independent verification
→ verification receipt
→ final run status
→ optional separate authority gate för persistent memory
```

Målet är full traceability från intent till receipt utan att UI, engine, adapter eller verifierare får systemauthority.

## 2. KIM OS Launcher v0.1

Launcher v0.1 har exakt följande användarsynliga val:

```text
KIM OS Launcher v0.1
├── Starta nytt projekt
├── Visa aktiva körningar
├── Visa väntande beslut
├── Visa körningskvitto
└── Avsluta
```

`Starta nytt projekt` är det enda körbara arbetsvalet och hämtas från `Skill Registry`:

```yaml
menu-label: Starta nytt projekt
source: Skill Registry
skill-id: project.bootstrap.v1
skill-version: 1.0.0
```

De fyra övriga valen kommer från `Navigation Manifest` och är inte skills.

## 3. Authority-fritt Navigation Manifest

Följande är ett illustrativt, icke-exekverbart manifest:

```yaml
navigation-manifest-version: 0.1.0
authority: NONE
actions:
  - navigation-action-id: nav.runs.active
    label: Visa aktiva körningar
    view: active-runs
  - navigation-action-id: nav.approvals.pending
    label: Visa väntande beslut
    view: pending-approvals
  - navigation-action-id: nav.receipts.view
    label: Visa körningskvitto
    view: receipt-detail
  - navigation-action-id: nav.exit
    label: Avsluta
    view: null
```

En navigation action FÅR läsa tillåten projection eller avsluta UI-sessionen. Den FÅR INTE skapa en run, genomföra approval, ändra state eller mutera store-data.

## 4. Gemensamma stores

Launcher och ett framtida Command Center MÅSTE använda samma logiska stores:

| Store | Användning i slicen | Förbjuden UI-tolkning |
|---|---|---|
| `Skill Registry` | Hämtar `project.bootstrap.v1@1.0.0` och contract hash | UI får inte ändra entryn |
| `Navigation Manifest` | Hämtar fyra authority-fria actions | Action får inte behandlas som skill |
| `Run Store` | Visar run record och projected current state | UI får inte skriva state direkt |
| `Approval Store` | Visar request/status och registrerar vidarebefordrat explicit decision | UI får inte skapa approval på egen hand |
| `Event Ledger` | Append-only lifecycle trace | UI får inte omskriva sequence/history |
| `Receipt Store` | Lagrar och visar immutable verification receipt | Receipt får inte tolkas som owner approval |
| `Memory Store` | Läser tillåtna typed records och lagrar gated target record | Run-resultat får inte auto-promoted |

Ingen separat Launcher-backend eller Command Center-policy tillåts.

## 5. Aktörer och roller

| Actor | Roll | Authority |
|---|---|---|
| `SYSTEM_OWNER` | Ger explicit approval/change/reject/cancel och eventuell memory decision | Enligt owner- och authority-kontrakten |
| `Launcher` | Registrerar input och visar records | Ingen egen authority |
| `core` | Validerar kontrakt, guards, events och store-semantik | Tillämpande, inte självskapad authority |
| `understanding/executor adapter` | Renderar/invokerar vald engine i explicit roll och normaliserar output | Ingen authority; understanding skapar endast proposal |
| `executor engine` | Producerar förslag och artifacts | Ingen authority |
| `independent verifier` | Prövar artifacts/evidence mot frysta kriterier | Ingen owner authority |

## 6. Användarsteg och systemflöde

### Steg 1 — välj arbetsval

Owner väljer `Starta nytt projekt`. Launcher läser registry entry och visar skill-id/version, beskrivning och initial risk class. Valet registrerar intent att påbörja understanding men är inte execution approval.

Core skapar `run-id` i `DRAFT` med `RUN_DRAFTED`.

### Steg 2 — registrera user intent

Launcher samlar required inputs och explicit markerade optional inputs enligt [SKILL-CONTRACT.md](SKILL-CONTRACT.md). Original text bevaras immutable.

Core skapar `intent-id`, emitterar `INTENT_REGISTERED` och går till `INTENT_REGISTERED`. Engine preference registreras endast som run setting.

### Steg 3 — skapa understanding contract

Core går till `UNDERSTANDING` via `UNDERSTANDING_STARTED`. Core FÅR välja en compatible adapter med `ADAPTER_SELECTED(selection-role: UNDERSTANDING)`. Context package binder immutable intent, role, adapter/version, engine/model identity, allowed policy/scope reads, context provenance och förbjudna actions; contract revision/hash, approval ids, authority snapshot och frozen acceptance får vara `null`/tomma när de ännu inte existerar.

Denna invocation kräver inte `GATE_UNDERSTANDING_APPROVAL`, saknar execution authority och är strikt read/interpret/generate-only. Den får varken skriva source, mutera workspace eller stores, skapa external side effect, deploya eller styra maskin. Output är endast ett förslag till understanding contract. En pre-approval selection eller invocation FÅR aldrig återanvändas som execution approval.

Contract revision `r1` MÅSTE binda original intent, interpreted intent, inputs, facts/claims/assumptions, decisive questions med `blocking: true | false`, tillåtna reversible defaults, supplemental human input refs, scope/out-of-scope, work-area binding, risk, authority map, gates, acceptance criteria, verification approach och contract hash.

Varje blocking decisive question MÅSTE först vara explicit besvarad genom `HUMAN_INPUT_RECORDED` eller ersatt av ett tillåtet reversible default som visas i exakt revision. Ett default får inte skapa/delegera authority, räknas som approval, acceptera high/critical risk eller irreversible/external action, skapa governing memory, aktivera standard/policy, sänka risk/independence eller utvidga scope/capabilities. Om detta inte är uppfyllt stannar run i `UNDERSTANDING` eller går till `BLOCKED`; `APPROVAL_REQUESTED` får inte emit.

Först när ovanstående guard passerar emitterar core `CONTRACT_REVISION_CREATED` och `APPROVAL_REQUESTED`, går till `AWAITING_OWNER_APPROVAL` och Launcher visar hela revisionen samt valen `Godkänn`, `Ändra`, `Avvisa` och `Avbryt`.

### Steg 4 — owner understanding gate

- `Godkänn`: verifierat explicit decision registreras mot exakt revision i `GATE_UNDERSTANDING_APPROVAL`; `APPROVAL_GRANTED` och `AUTHORITY_SNAPSHOT_CAPTURED` ger state `APPROVED`.
- `Ändra`: `REQUEST_CHANGE` registreras med `CHANGE_REQUESTED`, ingen authority skapas, tidigare relevant approval invalidated och run återgår till `UNDERSTANDING`; human change instruction får immutable provenance och ny revision skapas enligt avsnitt 7.
- `Avvisa`: `REJECT` registreras mot exakt revision med `APPROVAL_REJECTED` och `RUN_BLOCKED(reason: OWNER_REJECTED_REVISION)`; ingen execution authority skapas och endast explicit cancellation eller superseding får avsluta denna run-path. Det betyder aldrig request change.
- `Avbryt`: `CANCEL`, `RUN_CANCEL_REQUESTED` och `RUN_CANCELLED` avslutar säkert till `CANCELLED`.

UI FÅR inte förvälja approval, omtolka tystnad eller godkänna sitt eget förslag.

### Steg 5 — välj executor och independent verifier

Efter approval väljer core separat en executor adapter/version/engine identity vars capabilities är `SUPPORTED` för skillens contract hash. Selection registreras som `ADAPTER_SELECTED(selection-role: EXECUTION)` även om samma adapter tidigare användes för understanding. Selection följer owner settings och policy men ändrar inte skillsemantik och är inte i sig authority.

Core väljer samtidigt verifier adapter/version/engine/model, separat `verification-context-id` och minst `INDEPENDENCE_LEVEL_2`. Om kravet inte kan uppfyllas blir run `BLOCKED`; verification får inte degraderas tyst.

Om missing decisive input, approval eller supported capability blockerar innan execution/checkpoint registrerar `RUN_BLOCKED` blocker reason, `blocked-from-state`, resolution condition och att execution/checkpoint saknas. När villkoret senare verifierats löst används `PRE_EXECUTION_UNBLOCK`: relevant authority/policy revalideras, `RUN_UNBLOCKED` registreras och run återgår endast till `UNDERSTANDING`, `AWAITING_OWNER_APPROVAL` eller `APPROVED` enligt safe-state-matrisen. Inget checkpoint eller resume-event krävs, och `RUNNING` kan inte nås utan ordinarie planning och ny `EXECUTION_STARTED`.

`ADAPTER_SELECTED(selection-role: EXECUTION)`, `VERIFIER_SELECTED` och `RUN_PLANNED` registreras. State blir `PLANNED`.

Före första execution skapar core ett pre-execution `CHECKPOINT_CREATED` som binder approved revision, authority snapshot, selections, event cursor och inga fabricerade artifacts, och verifierar det med `CHECKPOINT_VERIFIED`. Blockering som sker före denna punkt använder checkpoint-fri `PRE_EXECUTION_UNBLOCK`; blockering efter verified checkpoint använder `CHECKPOINT_RESUME`.

### Steg 6 — execution

Core revaliderar authority och stop cursor, emitterar `AUTHORITY_REVALIDATED` och `EXECUTION_STARTED`, och går till `RUNNING`.

Executor producerar de planerings- och handoff-artifacts som definieras för `project.bootstrap.v1`. Inga source/project-workspace-filer, modules eller externa system muteras av denna slice.

Material progress registreras med `RUN_PROGRESS_RECORDED`. Artifacts versioneras och hashbinds. Efter artifact-produktion emitteras `EXECUTION_FINISHED`.

### Steg 7 — checkpoint och independent verification

Core skapar `CHECKPOINT_CREATED` med alla obligatoriska bindings och verifierar det som `CHECKPOINT_VERIFIED`. Verifieraren får ett separat verification context, frozen acceptance criteria, artifacts och evidence—not implementerarens self-report som enda underlag.

`VERIFICATION_STARTED` för state till `VERIFYING`. Verifieraren granskar artifact completeness, semantic separation, authority traceability, scope, risk, provenance och absence of forbidden side effects.

### Steg 8 — normalisera result och utfärda receipt

Verifieringsresultatet MÅSTE vara:

- `PASS`: alla obligatoriska kriterier är pass;
- `FAIL`: minst ett obligatoriskt kriterium har verifierat failure;
- `INCONCLUSIVE`: evidence räcker inte för pass eller fail.

Core emitterar `VERIFICATION_COMPLETED` och `RECEIPT_ISSUED`. Receipt följer exakt schema i [RUN-LIFECYCLE.md](RUN-LIFECYCLE.md) och visar executor- och verifieraridentiteter/versioner separat.

### Steg 9 — final run status

- `PASS` → `RUN_COMPLETED` → `COMPLETE`.
- `FAIL` → `VERIFICATION_FAILED` → `VERIFICATION_FAILED`; correction kräver defined retry path eller ny contract revision.
- `INCONCLUSIVE` → `RUN_BLOCKED` → `BLOCKED` tills evidence eller owner direction möjliggör en giltig path.

Launcher visar state från Run Store projection och receipt från Receipt Store. Det FÅR inte skriva om resultatet.

### Steg 10 — optional separate memory proposal

Efter `COMPLETE` KAN ett separat `MEMORY_PROPOSED` skapas. Proposal MÅSTE specificera source artifacts, target record type, scope, retention, validation och rationale.

`MEMORY_APPROVAL_REQUESTED` öppnar `GATE_MEMORY_ELEVATION`. `MEMORY_APPROVED` får skapa ett nytt gated target record; `MEMORY_REJECTED` skapar inget target record. Run förblir `COMPLETE` i båda fallen.

Ingen proposal, receipt eller run-output blir automatiskt `PROJECT_FACT`, `STANDARD`, `OWNER_DECISION` eller `APPROVED_LEARNING`.

## 7. Contract revision-regler

När owner väljer `Ändra` (`REQUEST_CHANGE`) MÅSTE systemet:

1. registrera change instruction som `HUMAN_INPUT_RECORDED` med input-id, actor identity, run/intent, timestamp, source context, content/hash, causation och target revision-id;
2. emit `CHANGE_REQUESTED` mot exakt revision med reference till change input;
3. skapa nytt `contract-revision-id` och monotont revision number;
4. bevara föregående revision immutable;
5. emit `CONTRACT_REVISION_LINKED` med parent/superseding relation;
6. registrera owner-supplied eller owner-confirmed `change-reason` och human-input refs;
7. emit `APPROVAL_INVALIDATED` om ett tidigare relevant approval finns;
8. visa den nya fullständiga revisionen;
9. kräva nytt explicit `GATE_UNDERSTANDING_APPROVAL`.

En approved revision FÅR aldrig redigeras in-place. Adapter- eller engine-byte utan semantisk outputändring skapar run-setting provenance; om bytet påverkar relevant förståelse, capabilities, risk eller verification MÅSTE ny contract revision skapas.

`REJECT` skapar ingen ny revision. En senare önskan om revisionsarbete kräver en ny explicit länkad run som supersedes den avvisade runnen; systemet får inte härleda change intent från rejection.

## 8. Adapter- och verifierarval

Selection record MÅSTE binda:

- `selection-role: UNDERSTANDING | EXECUTION | VERIFICATION`;
- adapter-id och immutable adapter-version;
- provider, engine family, model-id och model-version/`UNKNOWN`;
- skill contract hash och capability evidence;
- input/context/normalization schema versions;
- tool permission profile;
- selection reason och policy version;
- timestamp.

Verifieraren MÅSTE dessutom ha separat context och uppfylla `INDEPENDENCE_LEVEL_2`. Vid `STANDARD` krävs en verifierbar annan model-id/version eller en annan adapter-id än executor, utöver separat verifieraridentitet/context. `UNKNOWN` model/version bevisar aldrig modellskillnad; om identiteten inte kan bevisas måste adapter-id eller annan kontraktstillåten verifierbar independence-dimension bära Level 2. Två aliases med `UNKNOWN` får inte räknas som model independence. Vid framtida `HIGH` krävs `INDEPENDENCE_LEVEL_3`, annan engine family och adapter-id. Ingen sådan high-risk execution ingår i slicen.

## 9. Canonical outputs för slicen

Vertical Slice 001 producerar exakt skillens femton canonical outputs:

| Output | Minsta innehåll i slicen |
|---|---|
| `understanding-contract` | Approved immutable revision och revision chain |
| `verified-facts` | Fact, evidence, validation, scope |
| `assumptions` | Assumption, impact, confidence, validation plan |
| `decisive-questions` | Question-id, source, affected decisions och `blocking: true | false` |
| `reversible-defaults` | Default-id, question ref, rationale, reversibility proof, rollback och decision point |
| `scope` | Inclusions, deliverables och boundary refs |
| `out-of-scope` | Explicit exclusions och reason |
| `authority-map` | Decisions, scopes, actors och gate ids |
| `project-structure-proposal` | Icke-skapad föreslagen struktur och responsibilities |
| `acceptance-criteria` | Criterion ids, measurable rule och evidence source |
| `work-plan` | Ordered phases, dependencies, gates och handoff points |
| `verification-plan` | Level, verifier profile, artifacts, methods och failure handling |
| `risk-register` | Risk ids, indicators, mitigation och residual risk |
| `handoff` | Self-contained artifact index och `OPEN_OWNER_DECISION` refs |
| `verification-receipt` | Immutable normalized result och full provenance |

## 10. Required event trace

En lyckad first-run trace MÅSTE minst innehålla följande event types i kausal ordning:

```text
RUN_DRAFTED
INTENT_REGISTERED
UNDERSTANDING_STARTED
CONTRACT_REVISION_CREATED
APPROVAL_REQUESTED
APPROVAL_GRANTED
AUTHORITY_SNAPSHOT_CAPTURED
ADAPTER_SELECTED(selection-role: EXECUTION)
VERIFIER_SELECTED(selection-role: VERIFICATION)
RUN_PLANNED
CHECKPOINT_CREATED
CHECKPOINT_VERIFIED
AUTHORITY_REVALIDATED
EXECUTION_STARTED
EXECUTION_FINISHED
CHECKPOINT_CREATED
CHECKPOINT_VERIFIED
VERIFICATION_STARTED
VERIFICATION_COMPLETED(PASS)
RECEIPT_ISSUED
RUN_COMPLETED
```

Om en understanding adapter används MÅSTE `ADAPTER_SELECTED(selection-role: UNDERSTANDING)` ligga efter `INTENT_REGISTERED` och före den revision den producerar. Om progress, revision, retry, block, cancellation eller optional memory förekommer MÅSTE motsvarande canonical events läggas till utan att denna bastrace omtolkas.

Supplemental human input före eller under revision MÅSTE lägga till `HUMAN_INPUT_RECORDED`. `REQUEST_CHANGE` MÅSTE lägga till `CHANGE_REQUESTED`; `REJECT` använder i stället `APPROVAL_REJECTED` och får inte sammanblandas med change.

## 11. Approvals i slicen

| Approval/gate | När | Obligatorisk |
|---|---|---|
| `GATE_UNDERSTANDING_APPROVAL` | Före execution av exakt revision | Ja |
| `GATE_MEMORY_ELEVATION` | Efter completion om persistent memory proposal finns | Villkorlig och separat |
| `GATE_HIGH_RISK_EXECUTION` | Om high-risk upptäcks | Execution blockeras/out-of-scope i denna slice |
| `GATE_EXTERNAL_SIDE_EFFECT` | Om external effect föreslås | Execution blockeras/out-of-scope i denna slice |

`GATE_DEFINITION_PACK_APPROVAL` och `GATE_RUNTIME_IMPLEMENTATION` är prerequisites för att en framtida runtime över huvud taget får byggas/aktiveras; de är inte run approvals som Launcher kan sätta.

## 12. Explicit out of scope

Vertical Slice 001 omfattar inte:

- någon runtime-, Launcher-, meny-, Command Center-, API- eller dashboardimplementation;
- skapande av project workspace, katalogstruktur, source code eller project files;
- databas, storeimplementation, migration eller deployment;
- adapterimplementation eller faktiska Claude/Codex/Grok-anrop;
- import eller integration av ClaudeToolkit, Builder Methods Agent OS eller FusionToolpaths;
- external service mutation, publicering, utskick, betalning eller machine control;
- automation, schedule eller recurring-task execution;
- fler active skills än `project.bootstrap.v1`;
- automatic approval, memory promotion eller policy activation;
- användning av `/home/cadcam/agent-os-lab` som mall, struktur, runtime eller authority.
