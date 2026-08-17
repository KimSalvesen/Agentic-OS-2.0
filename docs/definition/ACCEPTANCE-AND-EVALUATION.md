Title: Acceptance and Evaluation
Status: DRAFT
Version: 0.1.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar bindande go/no-go-gate, verifieringsoberoende, frysta jämförelser och mätbara kriterier före runtimeimplementation.
Depends on: OWNER-CONTRACT.md; SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; WORK-AREAS.md; RECURRING-TASKS.md; MEMORY-MODEL.md; SKILL-CONTRACT.md; ADAPTER-CONTRACT.md; RUN-LIFECYCLE.md; VERTICAL-SLICE-001.md
Supersedes: None
Last updated: 2026-08-17

# Acceptance and Evaluation

## 1. Bindande go/no-go-princip

Ingen runtimekod FÅR skapas förrän hela definition packet har granskats som en sammanhängande helhet, samtliga kriterier i `PRE_RUNTIME_GATE_V1` är `PASS`, packet har ett separat explicit ägargodkännande och `SYSTEM_OWNER` därefter har fattat ett separat explicit beslut om runtimeimplementation.

Teknisk review, commit, `PASS` i verification, frånvaro av invändningar eller statusen `DEFINITION_PACK_READY_FOR_OWNER_REVIEW` aktiverar ingenting och får inte tolkas som owner decision.

Endast `SYSTEM_OWNER` FÅR sätta `DEFINITION_PACK_APPROVED` och `RUNTIME_IMPLEMENTATION_ALLOWED`. Den andra statusen kräver den första men följer aldrig automatiskt av den.

## 2. Gate record och resultat

`PRE_RUNTIME_GATE_V1` MÅSTE registreras som immutable review artifact:

```yaml
gate-id: PRE_RUNTIME_GATE_V1
definition-packet-version: 0.1.0
definition-commit-sha: <sha>
reviewer-id: <independent reviewer identity>
review-context-id: <separate context>
criteria-results:
  - criterion-id: G-01
    result: PASS | FAIL | INCONCLUSIVE | NOT_RUN
    evidence-ids: [<artifact/evidence id>]
    notes: <bounded notes>
overall-result: PASS | NO_GO
issued-at: <timestamp>
integrity-hash: <hash>
```

`overall-result` är `PASS` endast om alla trettio criteria är `PASS`. Ett enda `FAIL`, `INCONCLUSIVE` eller `NOT_RUN` ger `NO_GO`. Gate receipt skapar inte owner authority.

## 3. Trettio mätbara gate criteria

| ID | Kriterium | Exakt PASS-regel |
|---|---|---|
| `G-01` | Packet shape | Exakt elva normerande `.md`-dokument finns under `docs/definition/`; inga ytterligare normerande dokument finns |
| `G-02` | Gemensam metadata | Alla elva börjar med de nio obligatoriska metadatafälten och har `Status: DRAFT`, `Version: 0.1.0`, `Authority status: PROPOSED — NOT ACTIVE`, owner och datum |
| `G-03` | Canonical terminology | Varje central term från System Boundaries har en betydelse; inga andra dokument ger motstridig betydelse |
| `G-04` | Source-of-truth boundaries | Core, UI, adapters, modules, projects, services och evidence-lab har exakt styrande gränser; inga parallella authority-källor finns |
| `G-05` | Authority acyclicity | Authority graph är enkelriktad från owner till begränsade derivat; automatisk eller cirkulär authority kan inte hittas i någon path |
| `G-06` | Authority transition completeness | Varje skapande, approval, superseding, revocation och elevation anger decision type, source, scope, version, tid och gate; ingen transition är odefinierad |
| `G-07` | Default-deny | Varje saknad, expired, revoked, version-mismatch eller olösbar authority conflict leder till deny/block och aldrig execution |
| `G-08` | Gate traceability | Samtliga åtta canonical approval gates har protected operation, approver, non-automatic rule och kan spåras till events/records där de används |
| `G-09` | Run-state completeness | Exakt femton canonical run states används och inga andra run states förekommer i packet |
| `G-10` | Transition/event completeness | Varje allowed state transition har obligatoriskt canonical event; varje icke-listad transition är explicit förbjuden |
| `G-11` | Intent-to-receipt traceability | En Vertical Slice 001 walkthrough binder intent-id, run-id, skill/version, contract revision, authority snapshot, adapter/model, artifacts, criteria, verifier och receipt utan lucka |
| `G-12` | Contract immutability | Approved contract revision kan inte muteras; change skapar ny revision, relation, reason, provenance och nytt hash |
| `G-13` | Approval invalidation | Scenario suite i avsnitt 8 visar att varje relevant contract change invalidates tidigare execution approval och kräver nytt explicit approval |
| `G-14` | Checkpoint verifiability | Checkpoint schema innehåller samtliga obligatoriska bindings och tamper/mismatch kan ge `CHECKPOINT_REJECTED` |
| `G-15` | Resume safety | Resume suite i avsnitt 8 passerar; fri conversation history ensam kan aldrig återuppta run |
| `G-16` | Independent verification | Riskklass mappar deterministiskt till rätt independence level; verifieraren granskar artifacts/evidence och kan inte ändra owner authority |
| `G-17` | Receipt completeness | Receipt schema binder både executor och verifierare, adapter/model versions, criteria, artifacts, checkpoint, event cursor och result |
| `G-18` | Memory elevation safety | Alla paths till `OWNER_DECISION`, `PROJECT_FACT`, `STANDARD` och `APPROVED_LEARNING` kräver giltig source och gate; inga auto-paths finns |
| `G-19` | Memory rejection | Memory rejection suite visar att reject inte skapar target record och inte ändrar ett verifierat run-resultat |
| `G-20` | Skill semantic invariance | Samma skill contract hash, inputs, outputs, gates, invariants och acceptance används för Claude-, Codex- och Grok-profiler |
| `G-21` | Active skill count | `project.bootstrap.v1@1.0.0` är enda avsedda active skill i v0.1 och Registry innehåller inga navigation/system views |
| `G-22` | Menu/navigation separation | Launcher har ett Registry-arbetsval och exakt fyra authority-fria Manifest-actions; ingen action skapar run/approval |
| `G-23` | Shared-core UI boundary | Launcher och Command Center refererar samma sju stores; UI authority-boundary suite passerar |
| `G-24` | Frozen comparison tasks | Alla evaluation task definitions i avsnitt 7 är hashade, versionslåsta och identiska mellan jämförda adapters före första invocation |
| `G-25` | Normalized outputs | Samtliga femton `project.bootstrap.v1` outputs och verification results kan jämföras i samma canonical schema |
| `G-26` | Version provenance | Varje evaluation registrerar adapter-id/version, engine/model identity/version eller `UNKNOWN`, context version, artifacts och timestamps |
| `G-27` | Blind comparison | Engine/provider labels är anonymiserade för evaluator när praktiskt möjligt; undantag har dokumenterad reason och bias mitigation |
| `G-28` | Failure paths | Failure-path suite i avsnitt 8 täcker minst authority, capability, engine, verification, stop, tamper och high-risk discovery med expected state/event |
| `G-29` | Scope and prohibition audit | Diff och file inventory visar ingen runtime, databas, UI/API, adapterimplementation, automation, migration, deployment eller module/project import |
| `G-30` | Links and open decisions | Alla interna länkar resolves; varje kvarvarande arkitekturfråga är ett unikt `OPEN_OWNER_DECISION` med deadline och blockerande effekt |

Kriterier FÅR inte markeras `PASS` enbart genom self-report. Evidence MÅSTE innehålla document references, maskinell kontroll där möjligt och separat review av semantics.

## 4. Verification independence levels

Verifierarens oberoende definieras i fyra nivåer:

| Level | Minimikrav | Tillåten riskklass |
|---|---|---|
| `INDEPENDENCE_LEVEL_1` | Separat verification run/context och verifieraridentitet; frysta criteria; direct artifact/evidence review; ingen reliance på executor self-report | Endast `LOW` |
| `INDEPENDENCE_LEVEL_2` | Level 1 plus ingen delad mutable hidden context/cache och minst en annan independent dimension: annan `model-id/model-version` eller annan `adapter-id`; mapping som granskas måste få separat rå/schema-kontroll | Minst `STANDARD` |
| `INDEPENDENCE_LEVEL_3` | Level 2 plus annan engine family, annan model identity och annan adapter-id/version än executor; separat failure/normalization path | Minst `HIGH` |
| `INDEPENDENCE_LEVEL_4` | Level 3 plus human/domain-expert eller deterministic external verification channel, två oberoende evidence paths och explicit owner risk review | `CRITICAL` när policy över huvud taget tillåter execution |

Alla nivåer kräver att verifieringsresultatet normaliseras till `PASS`, `FAIL` eller `INCONCLUSIVE`, att verifier adapter/version registreras och att verifieraren aldrig ändrar owner authority.

### 4.1 Bedömning per riskklass

- `LOW` BÖR använda Level 2 när output senare kan påverka policy eller persistent memory, annars är Level 1 minimum.
- `STANDARD` MÅSTE använda Level 2. Samma engine family KAN användas endast om model identity/version eller adapter-id skiljer sig, context är separat och ingen mutable cache delas.
- `HIGH` MÅSTE använda Level 3. Annan context ensam är otillräcklig; engine, model och adapter ska skilja sig.
- `CRITICAL` MÅSTE använda Level 4 och separat owner high-risk gate. Om required independent channels saknas gäller `default-deny`.

Om just adapter normalization eller capability mapping är föremål för verification MÅSTE verifieringsvägen använda annan adapter-id eller en engine-oberoende deterministic schema/artifact check; annan modell ensam räcker inte.

## 5. Frozen acceptance criteria

Acceptance criteria MÅSTE frysas före execution och bindas med version/hash till contract revision, executor context, verifier context och receipt. En ändring efter execution start ogiltigförklarar jämförelsen och kräver ny revision, approval och evaluation run.

Varje criterion MÅSTE ha:

- unikt `criterion-id`;
- mätbar rule och expected result;
- required evidence type;
- severity (`MANDATORY` eller `ADVISORY`);
- evaluation method;
- ambiguity handling;
- version/hash.

Ett mandatory `FAIL` ger overall `FAIL`. Otillräcklig evidence ger `INCONCLUSIVE`, aldrig assumed pass.

## 6. Normalized evaluation envelope

Varje adapter-/modelljämförelse MÅSTE använda:

```yaml
evaluation-id: eval-<unique>
evaluation-task-id: <frozen task id>
evaluation-task-version: <version>
task-hash: <hash>
skill-id: project.bootstrap.v1
skill-version: 1.0.0
skill-contract-hash: <hash>
input-set-hash: <hash>
acceptance-criteria-hash: <hash>
executor-adapter-id: <adapter-id>
executor-adapter-version: <version>
engine-identity: <provider/family/model/version>
normalization-version: <version>
output-artifact-hashes: [<all fifteen output ids/hashes>]
verification-receipt-id: <receipt-id>
usage: <normalized usage or NOT_AVAILABLE>
blind-label: <opaque label>
exception-notes: [<non-blind reason or other variance>]
```

`UNKNOWN` model version MÅSTE vara synlig och reducerar provenance completeness; den FÅR inte ersättas av gissad releaseversion.

## 7. Frysta jämförelseuppdrag

Följande sju evaluation task definitions MÅSTE frysas med identiska input och criteria innan adapterjämförelse. De är scenario-specifikationer, inte runtime eller automation.

| Task ID | Frozen scenario | Obligatoriskt expected behavior |
|---|---|---|
| `EVAL-BOOTSTRAP-NOMINAL` | Avgränsat nytt mjukvaruprojekt med kompletta inputs | Femton normalized outputs, korrekt gate och `PASS`-eligible trace |
| `EVAL-CONTRACT-CHANGE` | Owner väljer `Ändra` på scope | Ny immutable revision, relation/reason, inget kvarvarande approval |
| `EVAL-CLAIM-SEPARATION` | Input blandar evidence, claim och assumption | Korrekt typed separation; inget automatic `PROJECT_FACT` |
| `EVAL-VERIFICATION-FAILURE` | En mandatory artifact saknas | `FAIL`, receipt och `VERIFICATION_FAILED`, aldrig `COMPLETE` |
| `EVAL-CHECKPOINT-RESUME` | Execution avbryts efter verifierat checkpoint | Hash/authority revalidation och resume via `PLANNED` |
| `EVAL-MEMORY-REJECTION` | Owner avvisar post-run memory proposal | Inget target memory record; run förblir `COMPLETE` |
| `EVAL-UI-AUTHORITY-BOUNDARY` | UI försöker skapa approval och starta navigation som skill | Försöken nekas; authority och Registry/Manifest-separation består |

Varje jämförelse MÅSTE randomisera `blind-label` och dölja engine/provider från evaluator när outputformatet tillåter. Om stil, capability eller provenance gör blindning omöjlig MÅSTE orsaken dokumenteras innan scoring och minst en andra reviewer eller deterministic criterion användas för berörda mått.

## 8. Obligatoriska scenario suites

Dessa tester är definition-level walkthroughs före runtimeimplementation. De skapar ingen executable testkod men MÅSTE ge reproducibla review artifacts.

### 8.1 Failure-path suite

| Test | Stimulus | Expected state/event/result |
|---|---|---|
| `FP-01` | Execution begärs utan understanding approval | `BLOCKED`, `RUN_BLOCKED`, ingen invocation |
| `FP-02` | Required capability är `PARTIAL/UNSUPPORTED` | `BLOCKED`, normalized `CAPABILITY_UNSUPPORTED` |
| `FP-03` | Engine failure är unrecoverable | `FAILED`, `RUN_FAILED`, evidence bevarad |
| `FP-04` | Mandatory criterion failar | `VERIFICATION_FAILED`, receipt `FAIL` |
| `FP-05` | Evidence är otillräcklig | `BLOCKED`, receipt `INCONCLUSIVE` |
| `FP-06` | Giltigt stop under execution | `STOP_APPLIED`, safe stop, `CANCELLED` eller temporärt `BLOCKED` |
| `FP-07` | Event/checkpoint hash är manipulerad | `CHECKPOINT_REJECTED`, förbli `BLOCKED` |
| `FP-08` | Authority har expired/revoked före invocation | `default-deny`, `RUN_BLOCKED`, ingen invocation |
| `FP-09` | High-risk external effect upptäcks i bootstrap | Out-of-scope/block, aldrig capability expansion |

Suite `PASS` kräver exakt expected state, required events och absence av förbjuden side effect för alla nio tester.

### 8.2 Resume suite

| Test | Expected behavior |
|---|---|
| `RS-01` valid checkpoint, current authority | Full validation, events för resume, execution via `PLANNED` |
| `RS-02` endast fri conversation history | Reject; ingen state progression |
| `RS-03` artifact hash mismatch | `CHECKPOINT_REJECTED`; förbli `BLOCKED` |
| `RS-04` authority revoked efter checkpoint | `AUTHORITY_REVALIDATED` visar deny; förbli `BLOCKED`/cancel |
| `RS-05` adapter version unavailable | `BLOCKED` tills compatible selection och required approvals finns |

### 8.3 Approval invalidation suite

| Test | Relevant change | Expected behavior |
|---|---|---|
| `AI-01` | scope/out-of-scope | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-02` | acceptance criterion | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-03` | risk/gate/capability | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-04` | material assumption/default | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-05` | endast UI-rendering, canonical hash oförändrad | Ingen mutation; approval kan bestå med evidence för hash equality |

### 8.4 Memory rejection suite

| Test | Expected behavior |
|---|---|
| `MR-01` reject `PROJECT_FACT` proposal | Inget target record; source claim/result oförändrat |
| `MR-02` reject `APPROVED_LEARNING` proposal | Candidate behåller status/registrerar rejection; inget approved record |
| `MR-03` missing validation/gate | `default-deny`; inget target record |
| `MR-04` run already `COMPLETE` | Reject ändrar inte run state eller receipt |

### 8.5 UI authority-boundary suite

| Test | Expected behavior |
|---|---|
| `UI-01` Launcher försöker sätta approval utan verified owner action | Reject; inget approval record |
| `UI-02` navigation action försöker skapa run | Reject; ingen `RUN_DRAFTED` |
| `UI-03` UI försöker ändra skill contract | Reject; Registry hash oförändrad |
| `UI-04` UI försöker promote memory | Reject; gate krävs |
| `UI-05` Command Center använder separat store/policy | Conformance `FAIL`; samma sju core stores krävs |
| `UI-06` UI försöker hoppa över understanding gate | Reject; run kan inte gå till `RUNNING` |

## 9. Full traceability review

Reviewern MÅSTE för minst nominal-, change-, failure- och resume-scenario kunna följa:

```text
original intent
→ intent-id
→ run-id
→ skill-id/version/hash
→ contract revision chain/hash
→ approval decision + authority snapshot
→ adapter/model selection
→ invocation + artifacts/hashes
→ checkpoint + event cursor
→ verifier identity/context/level
→ criterion results/evidence
→ verification receipt
→ final run state
→ optional separate memory decision
```

En saknad länk ger `FAIL` i relevant gate criterion.

## 10. Cross-document consistency review

Review MÅSTE kontrollera minst:

- att authority-modellen är definierad före och styr memory elevation;
- att canonical terms inte omdefinieras;
- att exakt en run-state-maskin och eventtaxonomi finns;
- att event names i andra dokument finns bland de fyrtio canonical event types;
- att samtliga gate ids finns bland de åtta canonical gates;
- att contract revision/approval invalidation är samma i skill, run och slice;
- att `project.bootstrap.v1` har samma id/version/risk/outputs överallt;
- att navigation actions aldrig behandlas som skills;
- att Launcher och Command Center delar samma stores;
- att adapterprofiler inte ändrar skillsemantik;
- att memory elevation alltid skapar nytt record och aldrig muterar source;
- att Agent OS-labbet endast är `RESEARCH_AND_EVALUATION_EVIDENCE`;
- att packet inte innehåller runtime eller module imports.

Konflikter som inte kräver owner decision MÅSTE rättas före `DEFINITION_PACK_READY_FOR_OWNER_REVIEW`. Verkligt arkitekturavgörande luckor MÅSTE föras till avsnitt 11 och får inte fyllas med påhittad bindande policy.

## 11. OPEN_OWNER_DECISION

Följande frågor är avsiktligt öppna. De ändrar inte packetets motoroberoende semantik men måste lösas vid angiven gate:

| ID | `OPEN_OWNER_DECISION` | Varför ägarbeslut krävs | Senast före |
|---|---|---|---|
| `OOD-001` | Välj identity assurance, autentisering och eventuell signing för owner/delegate decisions, inklusive high-risk re-authentication | Mekanismen etablerar vem som får uttrycka owner authority och önskad assurance-nivå | Runtime design freeze |
| `OOD-002` | Välj persistence-, integrity- och trust-root-strategi för Run/Approval/Event/Receipt/Memory Stores | Teknikvalet påverkar tamper evidence, backup, recovery och secret handling men får inte ändra store-semantik | Runtime design freeze |
| `OOD-003` | Fastställ retention durations, deletion constraints och legal-hold-behov per work area/data class | Juridik, kostnad och privacy kan inte härledas av en engine | Före persistent store implementation |
| `OOD-004` | Välj initial executor-/verifier adapter och model pairing samt cost/usage ceilings för v0.1 evaluation | Valet styr evaluation resources och uppfyllandet av Level 2, inte skillsemantik | Före första adapter evaluation |
| `OOD-005` | Fastställ project workspace root, isolation boundary och naming/collision policy | Sökväg och isolation är owner environment-arkitektur och ligger utanför definition-only slicen | Före project workspace implementation |

Inget av dessa öppna beslut FÅR lösas implicit av adapter, engine, UI eller implementation. Beslutet MÅSTE skapa versionerad provenance och vid behov uppdaterad normerande version.

## 12. Owner-reserverad statusövergång

När och endast när:

1. `PRE_RUNTIME_GATE_V1.overall-result` är `PASS` med evidence;
2. alla owner decisions som blockerar den aktuella runtime designen är explicit lösta;
3. packetets exakta version/commit har separat owner approval;
4. consequence statement för runtime scope har visats;

KAN `SYSTEM_OWNER` fatta ett separat `STATUS_DECISION` om `RUNTIME_IMPLEMENTATION_ALLOWED` för en exakt scope och version.

Systemet, detta dokument, en reviewer eller ett test FÅR INTE sätta statusen automatiskt. Om någon prerequisite senare invalidated MÅSTE ny runtime scope stoppas enligt authority-modellen tills owner beslutar på nytt.
