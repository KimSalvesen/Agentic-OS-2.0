Title: Run Lifecycle
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Är kanonisk plats för run-state-maskinen, eventtaxonomin, contract revision, checkpoints, verification och receipts.
Depends on: SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; MEMORY-MODEL.md; SKILL-CONTRACT.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Run Lifecycle

## 1. Grundregler

En `run` är en spårbar instans av ett skill-kontrakt för ett intent, med egen state, provenance och eventsekvens. Detta dokument är enda kanoniska definition av run states och run event types.

Varje state transition MÅSTE registreras som minst ett immutable append-only event i `Event Ledger`. Aktuell state är en deterministisk projektion av giltiga events; en store-rad eller UI-visning FÅR INTE ensam ändra state.

Ingen transition får passera en required approval-, authority-, capability-, checkpoint- eller verification-guard. Om guard inte kan bevisas gäller `default-deny` och run går till eller stannar i `BLOCKED`.

## 2. Femton kanoniska run states

| State | Kanonisk betydelse |
|---|---|
| `DRAFT` | Run-id finns, men intent är ännu inte registrerat |
| `INTENT_REGISTERED` | Ursprungligt user intent är immutable registrerat |
| `UNDERSTANDING` | Systemet producerar eller reviderar ett understanding contract; ingen execution är godkänd |
| `AWAITING_OWNER_APPROVAL` | En exakt immutable contract revision väntar på explicit approval/change/reject |
| `APPROVED` | Exakt contract revision har giltigt approval och authority snapshot; execution har inte planerats färdigt |
| `PLANNED` | Execution plan, executor adapter och verifieringsval är bundna och guards är kontrollerade |
| `RUNNING` | Godkänd skill-execution pågår |
| `VERIFYING` | Execution artifacts är frysta och independent verification pågår |
| `VERIFICATION_FAILED` | Verification gav `FAIL`; correction eller avslut krävs |
| `AWAITING_MEMORY_APPROVAL` | Verifierat resultat finns och ett separat persistent memory proposal väntar; används inte i Vertical Slice 001 |
| `COMPLETE` | Skillresultat har verification `PASS`, receipt finns och run är avslutad |
| `FAILED` | Run kan inte slutföras inom godkänt kontrakt; ny retry kräver ny run |
| `BLOCKED` | Run kan inte fortsätta säkert förrän ett identifierat villkor löses; blocker-id, reason, `blocked-from-state` och om execution/checkpoint finns bevaras |
| `CANCELLED` | Giltig cancellation/stop har avslutat run utan completion |
| `SUPERSEDED` | En icke-terminal run har ersatts av en uttryckligen länkad ny run |

`COMPLETE`, `FAILED`, `CANCELLED` och `SUPERSEDED` är terminala. En completed run kan få sina artifacts eller memory records superseded genom nya records, men dess run state muteras inte.

## 3. Tillåtna transitions

Endast följande transitions är tillåtna:

| From | To |
|---|---|
| `DRAFT` | `INTENT_REGISTERED`, `CANCELLED` |
| `INTENT_REGISTERED` | `UNDERSTANDING`, `BLOCKED`, `CANCELLED`, `SUPERSEDED` |
| `UNDERSTANDING` | `AWAITING_OWNER_APPROVAL`, `BLOCKED`, `CANCELLED`, `SUPERSEDED` |
| `AWAITING_OWNER_APPROVAL` | `APPROVED`, `UNDERSTANDING`, `BLOCKED`, `CANCELLED`, `SUPERSEDED` |
| `APPROVED` | `PLANNED`, `UNDERSTANDING`, `BLOCKED`, `CANCELLED`, `SUPERSEDED` |
| `PLANNED` | `RUNNING`, `UNDERSTANDING`, `BLOCKED`, `CANCELLED`, `SUPERSEDED` |
| `RUNNING` | `VERIFYING`, `FAILED`, `BLOCKED`, `CANCELLED` |
| `VERIFYING` | `COMPLETE`, `VERIFICATION_FAILED`, `AWAITING_MEMORY_APPROVAL`, `FAILED`, `BLOCKED`, `CANCELLED` |
| `VERIFICATION_FAILED` | `PLANNED`, `UNDERSTANDING`, `FAILED`, `BLOCKED`, `CANCELLED`, `SUPERSEDED` |
| `AWAITING_MEMORY_APPROVAL` | `COMPLETE`, `BLOCKED`, `CANCELLED` |
| `BLOCKED` | `UNDERSTANDING`, `AWAITING_OWNER_APPROVAL`, `APPROVED`, `PLANNED`, `FAILED`, `CANCELLED`, `SUPERSEDED` |
| `COMPLETE` | inga |
| `FAILED` | inga |
| `CANCELLED` | inga |
| `SUPERSEDED` | inga |

En same-state activity, exempelvis `RUNNING` progress eller ny artifact inom `RUNNING`, är inte en state transition men MÅSTE fortfarande emit event när eventtaxonomin kräver det. `BLOCKED`-utgångarna begränsas ytterligare av avsnitt 12: pre-execution unblock får endast återgå enligt den explicita safe-state-matrisen, checkpoint resume går endast till `PLANNED`, och rejection-block får endast gå till `CANCELLED` eller `SUPERSEDED`.

## 4. Förbjudna transitions

Alla transitions som inte uttryckligen listas ovan är förbjudna. Särskilt förbjudet är:

- `DRAFT` eller `INTENT_REGISTERED` direkt till `APPROVED`, `PLANNED` eller `RUNNING`;
- `UNDERSTANDING` eller `AWAITING_OWNER_APPROVAL` direkt till `RUNNING`;
- `APPROVED` direkt till `RUNNING`;
- `RUNNING` direkt till `COMPLETE`;
- `VERIFICATION_FAILED` direkt till `COMPLETE`;
- `BLOCKED` direkt till `RUNNING` under alla omständigheter;
- pre-execution unblock som kräver ett checkpoint som ännu inte kan finnas, eller som hoppar över kvarvarande approval/planning guards;
- checkpoint resume till någon annan state än `PLANNED` eller utan ny efterföljande `EXECUTION_STARTED`;
- någon transition ut ur ett terminalt state;
- transition baserad enbart på fri conversation history;
- transition som muterar en approved contract revision.

## 5. Kanoniskt run record

```yaml
run-id: run-<unique>
intent-id: intent-<unique>
skill-id: <skill-id>
skill-version: <semantic version>
skill-contract-hash: <hash>
current-state: <canonical run state>
contract-revision-id: <current revision>
approved-contract-revision-id: <revision or null>
authority-snapshot-id: <snapshot or null>
understanding-producer:
  adapter-id: <adapter-id or null>
  adapter-version: <version or null>
  engine-identity: <identity/version or null>
  context-package-id: <context id or null>
executor:
  adapter-id: <adapter-id or null>
  adapter-version: <version or null>
  engine-identity: <identity/version or null>
verifier:
  adapter-id: <adapter-id or null>
  adapter-version: <version or null>
  engine-identity: <identity/version or null>
  verification-context-id: <context id or null>
  independence-level: <level or null>
event-cursor: <latest sequence>
latest-verified-checkpoint-id: <checkpoint or null>
verification-status: NOT_STARTED | RUNNING | PASS | FAIL | INCONCLUSIVE
created-at: <timestamp>
updated-at: <timestamp derived from events>
```

`updated-at` och `current-state` är projections; deras lagringsrepresentation är inte authority.

## 6. Fyrtiotvå kanoniska event types

| # | `event-type` | Betydelse |
|---:|---|---|
| 1 | `RUN_DRAFTED` | Run-id och initial `DRAFT` skapades |
| 2 | `INTENT_REGISTERED` | Immutable original intent registrerades |
| 3 | `UNDERSTANDING_STARTED` | Understanding eller revisionsarbete började |
| 4 | `CONTRACT_REVISION_CREATED` | Ny immutable contract revision skapades |
| 5 | `CONTRACT_REVISION_LINKED` | Parent/superseding-relation mellan revisioner registrerades |
| 6 | `APPROVAL_REQUESTED` | Exakt revision eller action skickades till gate |
| 7 | `APPROVAL_GRANTED` | Giltig explicit approval registrerades |
| 8 | `APPROVAL_REJECTED` | Proposal/revision avvisades eller returnerades för ändring |
| 9 | `APPROVAL_INVALIDATED` | Tidigare approval blev ogiltigt av version/scope/authority-ändring |
| 10 | `AUTHORITY_SNAPSHOT_CAPTURED` | Immutable authority snapshot skapades |
| 11 | `RUN_PLANNED` | Execution plan bands till approved revision |
| 12 | `ADAPTER_SELECTED` | Adapter/version/engine identity valdes med explicit `selection-role: UNDERSTANDING | EXECUTION` |
| 13 | `VERIFIER_SELECTED` | Verifier adapter/version/engine/context/level valdes med `selection-role: VERIFICATION` |
| 14 | `EXECUTION_STARTED` | Godkänd execution invocation började |
| 15 | `RUN_PROGRESS_RECORDED` | Material progress eller attempt-status registrerades |
| 16 | `CHECKPOINT_CREATED` | Checkpoint candidate skapades |
| 17 | `CHECKPOINT_VERIFIED` | Checkpoint integrity och guards verifierades |
| 18 | `EXECUTION_FINISHED` | Execution avslutade artifact-produktion |
| 19 | `VERIFICATION_STARTED` | Separat verification började |
| 20 | `VERIFICATION_COMPLETED` | Verification gav normaliserat result |
| 21 | `VERIFICATION_FAILED` | `FAIL` bands till run och correction path öppnades |
| 22 | `RECEIPT_ISSUED` | Immutable verification receipt utfärdades |
| 23 | `MEMORY_PROPOSED` | Separat persistent memory proposal skapades |
| 24 | `MEMORY_APPROVAL_REQUESTED` | Proposal skickades till `GATE_MEMORY_ELEVATION` |
| 25 | `MEMORY_APPROVED` | Giltigt memory approval registrerades |
| 26 | `MEMORY_REJECTED` | Memory proposal avvisades utan target promotion |
| 27 | `RUN_COMPLETED` | Alla completion guards passerade |
| 28 | `RUN_FAILED` | Unrecoverable failure avslutade run |
| 29 | `RUN_BLOCKED` | Identifierat blockerande villkor stoppade progression |
| 30 | `RUN_UNBLOCKED` | Blockerande villkor verifierades löst |
| 31 | `RUN_CANCEL_REQUESTED` | Cancellation begärdes av identifierad actor/source |
| 32 | `RUN_CANCELLED` | Safe cancellation slutfördes |
| 33 | `RUN_SUPERSEDED` | Run ersattes av explicit länkad ny run |
| 34 | `RETRY_REQUESTED` | Bounded corrective attempt begärdes |
| 35 | `RETRY_STARTED` | Godkänd corrective attempt startade |
| 36 | `RESUME_REQUESTED` | Resume från identifierat checkpoint begärdes |
| 37 | `RUN_RESUMED` | Run fortsatte från verifierat checkpoint till angivet state |
| 38 | `AUTHORITY_REVALIDATED` | Authority kontrollerades mot aktuell revocation/policy/version |
| 39 | `CHECKPOINT_REJECTED` | Checkpoint kunde inte verifieras och fick inte användas |
| 40 | `STOP_APPLIED` | Giltigt stop-beslut applicerades på run/scope |
| 41 | `CHANGE_REQUESTED` | Explicit `REQUEST_CHANGE` registrerades mot exakt proposal/revision utan approval eller reject |
| 42 | `HUMAN_INPUT_RECORDED` | Supplemental human input registrerades immutable med provenance och revision binding |

Andra dokument FÅR referera dessa event types men FÅR INTE ge dem alternativ betydelse. Nya event types kräver ny version av detta dokument.

## 7. Event envelope

Varje event MÅSTE minst innehålla:

```yaml
event-id: evt-<unique>
event-type: <canonical event-type>
event-version: 1.0.0
run-id: <run-id>
sequence: <strictly increasing integer>
occurred-at: <timestamp>
recorded-at: <timestamp>
actor-type: owner | delegate | human | core | ui | adapter | engine | verifier | tool
actor-id: <identity>
causation-id: <event/decision/invocation id or null>
correlation-id: <intent-id>
from-state: <state or null>
to-state: <state or null>
contract-revision-id: <revision or null>
authority-snapshot-id: <snapshot or null>
approval-id: <approval or null>
artifact-refs: [<id and hash>]
payload: <typed payload>
previous-event-hash: <hash or genesis>
event-hash: <hash>
```

Sequence MÅSTE vara monoton per run. Ett event FÅR inte raderas eller muteras; korrigering sker med nytt event och causation/reference.

## 8. Obligatoriska events per transition

| Transition | Minst obligatoriska events |
|---|---|
| create `DRAFT` | `RUN_DRAFTED` |
| `DRAFT → INTENT_REGISTERED` | `INTENT_REGISTERED` |
| `INTENT_REGISTERED → UNDERSTANDING` | `UNDERSTANDING_STARTED` |
| `UNDERSTANDING → AWAITING_OWNER_APPROVAL` | `CONTRACT_REVISION_CREATED`, vid revision även `CONTRACT_REVISION_LINKED`, därefter `APPROVAL_REQUESTED` |
| `AWAITING_OWNER_APPROVAL → APPROVED` | `APPROVAL_GRANTED`, `AUTHORITY_SNAPSHOT_CAPTURED` |
| `AWAITING_OWNER_APPROVAL → UNDERSTANDING` för `REQUEST_CHANGE` | `HUMAN_INPUT_RECORDED` för change reason, `CHANGE_REQUESTED`, `UNDERSTANDING_STARTED`; därefter krävs ny `CONTRACT_REVISION_CREATED` och `CONTRACT_REVISION_LINKED` |
| `AWAITING_OWNER_APPROVAL → BLOCKED` för `REJECT` | `APPROVAL_REJECTED`, `RUN_BLOCKED` med reason `OWNER_REJECTED_REVISION` |
| `APPROVED/PLANNED/VERIFICATION_FAILED → UNDERSTANDING` för `REQUEST_CHANGE` | `HUMAN_INPUT_RECORDED`, `CHANGE_REQUESTED`, `APPROVAL_INVALIDATED`, `UNDERSTANDING_STARTED` |
| `APPROVED/PLANNED/VERIFICATION_FAILED → UNDERSTANDING` för annan verifierad material contract invalidation | `APPROVAL_INVALIDATED`, `UNDERSTANDING_STARTED`; därefter ny linked revision och nytt approval |
| `APPROVED → PLANNED` | `ADAPTER_SELECTED(selection-role: EXECUTION)`, `VERIFIER_SELECTED(selection-role: VERIFICATION)`, `RUN_PLANNED` |
| `PLANNED → RUNNING` | `CHECKPOINT_CREATED`, `CHECKPOINT_VERIFIED`, `AUTHORITY_REVALIDATED`, `EXECUTION_STARTED` |
| `RUNNING → VERIFYING` | `EXECUTION_FINISHED`, `CHECKPOINT_CREATED`, `CHECKPOINT_VERIFIED`, `VERIFICATION_STARTED` |
| `VERIFYING → COMPLETE` | `VERIFICATION_COMPLETED(PASS)`, `RECEIPT_ISSUED`, `RUN_COMPLETED` |
| `VERIFYING → VERIFICATION_FAILED` | `VERIFICATION_COMPLETED(FAIL)`, `RECEIPT_ISSUED`, `VERIFICATION_FAILED` |
| `VERIFYING → BLOCKED` för inconclusive | `VERIFICATION_COMPLETED(INCONCLUSIVE)`, `RECEIPT_ISSUED`, `RUN_BLOCKED` |
| `VERIFYING → AWAITING_MEMORY_APPROVAL` | `VERIFICATION_COMPLETED(PASS)`, `RECEIPT_ISSUED`, `MEMORY_PROPOSED`, `MEMORY_APPROVAL_REQUESTED` |
| `AWAITING_MEMORY_APPROVAL → COMPLETE` | `MEMORY_APPROVED` eller `MEMORY_REJECTED`, därefter `RUN_COMPLETED` |
| `VERIFICATION_FAILED → PLANNED` | `RETRY_REQUESTED`, `RETRY_STARTED`, `RUN_PLANNED` |
| allowed source `→ BLOCKED` | `RUN_BLOCKED` med blocker-id, blocker reason, `blocked-from-state`, execution-started flag och checkpoint status |
| `BLOCKED →` safe pre-execution state via `PRE_EXECUTION_UNBLOCK` | verifierad resolution evidence, `AUTHORITY_REVALIDATED` när relevant, därefter `RUN_UNBLOCKED`; inga resume events eller checkpoint krävs |
| `BLOCKED → PLANNED` via `CHECKPOINT_RESUME` | `RESUME_REQUESTED`, ny `CHECKPOINT_VERIFIED`, integrity evidence, `AUTHORITY_REVALIDATED`, `RUN_UNBLOCKED`, `RUN_RESUMED`, `RUN_PLANNED` |
| allowed source `→ FAILED` | `RUN_FAILED` |
| allowed source `→ CANCELLED` | `RUN_CANCEL_REQUESTED`, vid stop `STOP_APPLIED`, därefter `RUN_CANCELLED` |
| allowed source `→ SUPERSEDED` | `RUN_SUPERSEDED` med replacement run-id |

State transition och events MÅSTE committas atomiskt i framtida runtime semantics, men detta packet implementerar ingen store.

### 8.1 Deterministisk pre-approval understanding path

Efter `INTENT_REGISTERED` går run via `UNDERSTANDING_STARTED` till `UNDERSTANDING`. Där FÅR core registrera `ADAPTER_SELECTED(selection-role: UNDERSTANDING)` och skapa ett rollkorrekt context package enligt [ADAPTER-CONTRACT.md](ADAPTER-CONTRACT.md). Invocationen kräver inte `GATE_UNDERSTANDING_APPROVAL`, är read/interpret/generate-only, saknar execution authority och får endast producera ett contract proposal med adapter/engine/context provenance. Selection, invocation och output får aldrig återanvändas som execution approval.

Supplemental human input registreras med `HUMAN_INPUT_RECORDED`. Så länge en blocking decisive question saknar explicit svar eller ett tillåtet synligt reversible default stannar run i `UNDERSTANDING` eller går via `RUN_BLOCKED` till `BLOCKED`; inget `APPROVAL_REQUESTED` får registreras. När fråge/default-guard och contract completeness passerar registreras `CONTRACT_REVISION_CREATED` och därefter `APPROVAL_REQUESTED`, vilket för run till `AWAITING_OWNER_APPROVAL`. Execution kan inte nås från denna path utan separat explicit `APPROVAL_GRANTED`, authority snapshot, planning, execution selection och pre-execution checkpoint.

## 9. Contract revision och approval invalidation

Varje understanding contract revision MÅSTE innehålla:

- `contract-revision-id` och monoton `revision-number` inom run;
- `parent-revision-id` eller null;
- `change-reason`;
- author/producer identity och timestamp;
- full immutable contract payload;
- `contract-hash`;
- `human-input-refs` till varje supplemental human input som används;
- varje decisive question med `blocking: true | false` och eventuell tillåten reversible-default reference;
- status `PROPOSED`, `APPROVED`, `REJECTED`, `INVALIDATED` eller `SUPERSEDED`;
- approval reference när approved.

När owner väljer `Ändra` MÅSTE decision value vara `REQUEST_CHANGE`, change reason registreras som `HUMAN_INPUT_RECORDED` omedelbart före `CHANGE_REQUESTED`, och run återgå till `UNDERSTANDING`. Systemet skapar ny revision, bevarar föregående, registrerar relation och reason samt kräver nytt explicit approval. Ett tidigare relevant approval invalidated. `REQUEST_CHANGE` FÅR inte registreras som `APPROVAL_REJECTED`.

`CHANGE_REQUESTED` MÅSTE minst bära denna entydiga payload:

```yaml
decision-id: <explicit APPROVAL_DECISION id>
decision-value: REQUEST_CHANGE
subject-contract-revision-id: <exact current revision id>
subject-contract-hash: <exact current revision hash>
requested-by: <verified owner/delegate identity>
change-reason-input-id: <HUMAN_INPUT_RECORDED input id>
requested-new-revision-id: <preallocated successor revision id>
approval-ids-to-invalidate: [<relevant prior approval ids, empty if none>]
requested-at: <timestamp>
target-state: UNDERSTANDING
```

Andra values eller saknad exact subject/hash ger schema failure och inget change request.

När owner väljer `Avvisa` MÅSTE decision value vara `REJECT` mot exakt revision, `APPROVAL_REJECTED` och `RUN_BLOCKED(reason: OWNER_REJECTED_REVISION)` registreras och run stanna i rejection-block. Blocker recordets resolution condition är explicit `CANCEL` eller `SUPERSEDE`, aldrig `RUN_UNBLOCKED`. Därifrån är endast explicit `CANCEL` till `CANCELLED` eller explicit superseding till `SUPERSEDED` tillåtet; fortsatt revisionsarbete kräver en ny explicit länkad run och får aldrig antas från reject. `Avbryt` är alltid separat `CANCEL` och följer cancellation-events i avsnitt 10.

### 9.1 Supplemental human input

Original intent förblir immutable. Varje senare mänskligt svar, decisive-question-svar eller change instruction som påverkar en contract revision MÅSTE registreras med `HUMAN_INPUT_RECORDED` och minst följande payload innan eller atomiskt med revisionen:

```yaml
input-id: input-<unique>
actor-identity: <verified or explicitly identified human identity>
run-id: <run-id>
intent-id: <intent-id>
received-at: <timestamp>
source-context-id: <ui/session/form context id>
question-id: <decisive question id or null>
content: <immutable content or protected content reference>
content-hash: <hash>
causation-or-reference-id: <request/event/decision id>
used-by-contract-revision-id: <exact revision id>
```

`CONTRACT_REVISION_CREATED` MÅSTE återreferera samma input-id och hash. Registrering av human input skapar inte approval eller authority; om inputen uttrycker ett beslut krävs fortfarande decision record och giltig authority enligt owner contract. Fri conversation history, en mutable sammanfattning eller engine-parafras FÅR aldrig vara enda provenance för revisionen.

Tidigare execution approval MÅSTE invalidated om något av följande ändras:

- intent interpretation, scope eller out-of-scope;
- required inputs eller materiella assumptions/defaults;
- skill-id/version eller acceptance criteria;
- risk class, authority map eller required gates;
- capabilities, external effects eller workspace target;
- verifieringsnivå på ett sätt som försvagar kravet.

Redaktionella visningsändringar som bevisligen inte ändrar hashad canonical payload KAN behålla approval. En approved revision FÅR aldrig muteras.

## 10. Cancellation, stop och failure

Cancellation MÅSTE ange requester, authority source, reason, target scope och safe-stop outcome. Events, approvals, artifacts, checkpoints och receipts bevaras.

Ett `STOP` blockerar nya steg omedelbart. Om safe interruption slutförs blir run `CANCELLED`; om operationen måste nå safe point först blir run `BLOCKED` med `STOP_APPLIED` tills cancellation kan slutföras.

`FAILED` används endast för unrecoverable failure inom aktuellt kontrakt. Failure record MÅSTE ange class, code, affected artifacts, safe state och evidence. Ett nytt försök efter `FAILED` skapar ny run med `retry-of-run-id`; terminal state ändras inte.

## 11. Retry

Corrective retry inom samma run är endast tillåten från `VERIFICATION_FAILED → PLANNED`. Den kräver bounded retry proposal, oförändrad approved contract revision eller ny revision/approval, bevarade failed artifacts och nytt attempt-id.

Om correction ändrar relevant kontraktsinnehåll MÅSTE transition i stället gå `VERIFICATION_FAILED → UNDERSTANDING`, tidigare approval invalidated och ny revision godkännas. Retry FÅR inte ändra frysta acceptance criteria för att göra ett failure till pass.

## 12. Blocked, pre-execution unblock och checkpoint resume

Varje `RUN_BLOCKED` MÅSTE bevara ett immutable blocker record med:

```yaml
blocker-id: blocker-<unique>
blocker-reason: <stable reason code>
blocked-from-state: <canonical state>
blocked-at-event-cursor: <cursor>
execution-started: <boolean>
verified-checkpoint-id: <checkpoint id or null>
missing-or-failed-guard: <guard id>
resolution-condition: <measurable condition>
```

Valet mellan följande två vägar är deterministiskt: `PRE_EXECUTION_UNBLOCK` används endast när `execution-started: false` och inget verified checkpoint finns. Om execution har börjat eller ett verified checkpoint finns MÅSTE `CHECKPOINT_RESUME` användas.

### 12.1 `PRE_EXECUTION_UNBLOCK`

Pre-execution unblock är inte resume. Det MÅSTE:

1. referera blocker-id och bevara `blocker-reason` samt `blocked-from-state`;
2. verifiera med immutable evidence att exakt resolution condition är uppfylld;
3. revalidera authority, approval och policy när blockeringen eller tiden kan ha påverkat dem;
4. emit `RUN_UNBLOCKED` med resolution evidence och vald target state;
5. återgå endast enligt denna safe-state-matris:

| `blocked-from-state` | Tillåten target | Fortsatt guard |
|---|---|---|
| `INTENT_REGISTERED` eller `UNDERSTANDING` | `UNDERSTANDING` | Fullfölj/revidera contract; blocking questions måste lösas |
| `AWAITING_OWNER_APPROVAL` | `AWAITING_OWNER_APPROVAL` | Exakt revision väntar fortfarande på explicit decision |
| `APPROVED` eller `PLANNED` | `APPROVED` | Planering, adapter-/verifierarval och execution guards körs om |

Inget checkpoint får krävas eller fabriceras när inget checkpoint ännu kan finnas. `RESUME_REQUESTED`, `CHECKPOINT_VERIFIED` och `RUN_RESUMED` används inte på denna path. Ingen target i matrisen ger direkt execution; `PLANNED` och därefter ny `EXECUTION_STARTED` måste nås via ordinarie transitions. Ett `OWNER_REJECTED_REVISION`-block är undantaget från unblock-matrisen och får endast avslutas med `CANCELLED` eller `SUPERSEDED` enligt avsnitt 9.

### 12.2 Checkpoint schema

Ett checkpoint MÅSTE binda minst:

```yaml
checkpoint-id: cp-<unique>
checkpoint-version: 1.0.0
run-id: <run-id>
intent-id: <intent-id>
skill-id: <skill-id>
skill-version: <version>
contract-revision-id: <revision-id>
contract-hash: <hash>
authority-snapshot-id: <snapshot-id>
authority-snapshot-hash: <hash>
adapter-id: <adapter-id>
adapter-version: <version>
engine-identity: <engine/model/version>
latest-verified-state: <canonical run state>
event-sequence: <sequence/cursor>
artifact-hashes: [<artifact id/hash>]
approval-status: <gate statuses and ids>
verification-status: <status>
created-at: <timestamp>
created-by: <identity>
checkpoint-hash: <hash>
```

### 12.3 `CHECKPOINT_RESUME`

När execution har börjat eller ett verified checkpoint finns MÅSTE checkpoint resume:

1. referera ett `CHECKPOINT_VERIFIED` checkpoint;
2. verifiera event chain och artifact hashes mot cursor;
3. kontrollera adapter/model availability och compatibility;
4. revalidera authority, approvals, revocations, policy och contract version;
5. avvisa fri conversation history som enda state source;
6. emit `RESUME_REQUESTED` och en ny `CHECKPOINT_VERIFIED` för den lyckade re-verifieringen, eller `CHECKPOINT_REJECTED` och förbli `BLOCKED`;
7. vid success emit `AUTHORITY_REVALIDATED`, `RUN_UNBLOCKED`, `RUN_RESUMED(to-state: PLANNED)` och `RUN_PLANNED`;
8. gå via `PLANNED`, skapa/verifiera ett nytt pre-execution checkpoint, göra en ny authority revalidation och emit en ny `EXECUTION_STARTED` innan `RUNNING`.

Artifact/event-chain mismatch, otillgänglig compatible adapter/model, revoked/expired authority eller contract mismatch ger `CHECKPOINT_REJECTED` eller deny-evidence och run förblir `BLOCKED` eller går till safe cancellation. Resume från `BLOCKED` går aldrig direkt till `RUNNING`, `VERIFYING` eller `AWAITING_MEMORY_APPROVAL`.

## 13. Independent verification

Verification MÅSTE använda separat verification run eller context och frysta acceptance criteria. Verifieraren FÅR inte godkänna enbart implementerarens self-report utan MÅSTE granska artifacts och evidence.

Verifier adapter/version, engine/model identity, context id och independence level MÅSTE registreras. Resultatet normaliseras till `PASS`, `FAIL` eller `INCONCLUSIVE`. Krav per riskklass definieras i [ACCEPTANCE-AND-EVALUATION.md](ACCEPTANCE-AND-EVALUATION.md).

Verifieraren FÅR aldrig ändra owner authority, approval, contract revision eller acceptance criteria.

## 14. Verification receipt

Varje avslutad verification MÅSTE utfärda ett immutable receipt:

```yaml
receipt-id: rcpt-<unique>
receipt-version: 1.0.0
run-id: <run-id>
intent-id: <intent-id>
skill-id: <skill-id>
skill-version: <version>
skill-contract-hash: <hash>
contract-revision-id: <revision-id>
contract-hash: <hash>
authority-snapshot-id: <snapshot-id>
executor:
  adapter-id: <adapter-id>
  adapter-version: <version>
  engine-identity: <engine/model/version>
verifier:
  verifier-id: <identity>
  adapter-id: <adapter-id>
  adapter-version: <version>
  engine-identity: <engine/model/version>
  verification-context-id: <context-id>
  independence-level: <level>
acceptance-criteria-version: <version/hash>
criterion-results: [<criterion-id, PASS|FAIL|INCONCLUSIVE, evidence refs>]
artifact-hashes: [<artifact id/hash>]
checkpoint-id: <verified checkpoint>
event-cursor: <cursor>
verification-result: PASS | FAIL | INCONCLUSIVE
findings: [<normalized finding>]
issued-at: <timestamp>
integrity-hash: <hash>
```

Ett receipt bevisar verifieringsutfallet för bundna versionsobjekt. Det är inte owner approval och skapar inte authority.

## 15. Completion och optional memory proposal

`COMPLETE` kräver `verification-result: PASS`, utfärdat receipt, full artifact traceability och `RUN_COMPLETED`. `FAIL` eller `INCONCLUSIVE` får aldrig ge completion.

Vertical Slice 001 avslutar run till `COMPLETE` före ett eventuellt separat memory proposal. Proposal-events kan länkas till terminal run utan att ändra run state. `AWAITING_MEMORY_APPROVAL` är definierat för ett framtida, uttryckligen owner-aktiverat inline-flöde och används inte av v0.1-slicen.

Ett avvisat memory proposal ändrar varken receipt eller `COMPLETE`. Ett godkänt proposal skapar ett nytt memory record enligt [MEMORY-MODEL.md](MEMORY-MODEL.md), aldrig en mutation av run-resultatet.
