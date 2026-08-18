Title: Acceptance and Evaluation
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar bindande go/no-go-gate, verifieringsoberoende, frysta jämförelser och mätbara kriterier före runtimeimplementation.
Depends on: OWNER-CONTRACT.md; SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; WORK-AREAS.md; RECURRING-TASKS.md; MEMORY-MODEL.md; SKILL-CONTRACT.md; ADAPTER-CONTRACT.md; RUN-LIFECYCLE.md; VERTICAL-SLICE-001.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Acceptance and Evaluation

## 1. Bindande go/no-go-princip

Ingen runtimekod FÅR skapas förrän hela definition packet har granskats som en sammanhängande helhet, samtliga kriterier i `PRE_RUNTIME_GATE_V1` är `PASS`, packet har ett separat explicit ägargodkännande och `SYSTEM_OWNER` därefter har fattat ett separat explicit beslut om runtimeimplementation. Ett sådant packet approval är inte giltigt innan `OOD-001` har lösts och den beslutade pre-runtime bootstrap mechanism har bundit verified owner identity till exakt packet commit/hash, decision, timestamp, scope och provenance.

Teknisk review, commit, `PASS` i verification, frånvaro av invändningar eller statusen `DEFINITION_PACK_V0_2_READY_FOR_OWNER_REVIEW` aktiverar ingenting och får inte tolkas som owner decision.

Endast `SYSTEM_OWNER` FÅR sätta `DEFINITION_PACK_APPROVED` och `RUNTIME_IMPLEMENTATION_ALLOWED`. Den andra statusen kräver den första men följer aldrig automatiskt av den. `PRE_RUNTIME_MANUAL_EVALUATION` enligt avsnitt 6 får genomföras som research/evidence utan runtime eller aktiva adapters; den skapar aldrig någon av statusarna.

## 2. Gate record och resultat

`PRE_RUNTIME_GATE_V1` MÅSTE registreras som immutable review artifact:

```yaml
gate-id: PRE_RUNTIME_GATE_V1
definition-packet-version: 0.2.0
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
| `G-02` | Gemensam metadata | Alla elva börjar med de nio obligatoriska metadatafälten och har `Status: DRAFT`, `Version: 0.2.0`, `Authority status: PROPOSED — NOT ACTIVE`, owner och datum |
| `G-03` | Canonical terminology | Varje central term från System Boundaries har en betydelse; inga andra dokument ger motstridig betydelse |
| `G-04` | Source-of-truth boundaries | Core, UI, adapters, modules, projects, services och evidence-lab har exakt styrande gränser; inga parallella authority-källor finns |
| `G-05` | Authority acyclicity | Authority graph är enkelriktad från owner till begränsade derivat; automatisk eller cirkulär authority kan inte hittas i någon path |
| `G-06` | Authority transition completeness | Varje skapande, approval, superseding, revocation och elevation anger decision type, source, scope, version, tid och gate; ingen transition är odefinierad |
| `G-07` | Default-deny | Varje saknad, expired, revoked, version-mismatch eller olösbar authority conflict leder till deny/block och aldrig execution |
| `G-08` | Gate traceability | Samtliga åtta canonical approval gates har protected operation, approver, non-automatic rule och kan spåras till events/records där de används |
| `G-09` | Run-state completeness | Exakt femton canonical run states används och inga andra run states förekommer i packet |
| `G-10` | Transition/event completeness | Varje allowed state transition har obligatoriskt canonical event; exakt fyrtiotvå canonical event types används och varje icke-listad transition är explicit förbjuden |
| `G-11` | Intent-to-receipt traceability | En Vertical Slice 001 walkthrough binder intent-id, run-id, skill/version, contract revision, authority snapshot, adapter/model, artifacts, criteria, verifier och receipt utan lucka |
| `G-12` | Contract immutability och human input | Approved contract revision kan inte muteras; `REQUEST_CHANGE` skapar ny revision, relation, reason, immutable supplemental human-input provenance och nytt hash, medan `REJECT` aldrig tyst skapar revision |
| `G-13` | Approval invalidation | Scenario suite i avsnitt 8 visar att varje relevant contract change invalidates tidigare execution approval och kräver nytt explicit approval |
| `G-14` | Checkpoint verifiability | Checkpoint schema innehåller samtliga obligatoriska bindings och tamper/mismatch kan ge `CHECKPOINT_REJECTED` |
| `G-15` | Unblock/resume safety | Suite i avsnitt 8 skiljer checkpoint-fri `PRE_EXECUTION_UNBLOCK` från `CHECKPOINT_RESUME`; fri conversation history ensam kan aldrig återuppta run |
| `G-16` | Independent verification | Riskklass mappar deterministiskt till rätt independence level; verifieraren granskar artifacts/evidence och kan inte ändra owner authority |
| `G-17` | Receipt completeness | Receipt schema binder både executor och verifierare, adapter/model versions, criteria, artifacts, checkpoint, event cursor och result |
| `G-18` | Memory elevation safety | Alla paths till `OWNER_DECISION`, `PROJECT_FACT`, `STANDARD` och `APPROVED_LEARNING` kräver giltig source och gate; `STANDARD` är endast mirror/index/reference till giltig source definition + activation decision; inga auto- eller parallella authority-paths finns |
| `G-19` | Memory rejection | Memory rejection suite visar att reject inte skapar target record och inte ändrar ett verifierat run-resultat |
| `G-20` | Skill semantic invariance | `PRE_RUNTIME_MANUAL_EVALUATION` visar med frozen tasks och reproducibel manual rendering att samma skill contract hash, inputs, outputs, gates, invariants och acceptance används för Claude-, Codex- och Grok-klienter under deklarerade `PROPOSED` profiles; ingen adapterimplementation eller capability claim krävs |
| `G-21` | Active skill count | `project.bootstrap.v1@1.0.0` är enda avsedda active skill i v0.1 och Registry innehåller inga navigation/system views |
| `G-22` | Menu/navigation separation | Launcher har ett Registry-arbetsval och exakt fyra authority-fria Manifest-actions; ingen action skapar run/approval |
| `G-23` | Shared-core UI boundary | Launcher och Command Center refererar samma sju stores; UI authority-boundary suite passerar |
| `G-24` | Frozen manual comparison | Task, input set, acceptance criteria, proposed profile och manual input rendering är hashade/versionslåsta och identiska före första client invocation; inga aktiva adapters eller systemruntime används |
| `G-25` | Manual normalization och metrics | Alla femton outputs och verification results kan separat normaliseras till canonical schema, och tillgängliga quality/efficiency metrics i avsnitt 6 registreras utan att skapa authority |
| `G-26` | Manual provenance | Varje evaluation registrerar `PRE_RUNTIME_MANUAL_EVALUATION`, proposed profile id/version, client, engine/model identity/version eller `UNKNOWN`, manual rendering/context version, artifacts, reviewer/normalizer och timestamps; den hävdar inte adapter conformance |
| `G-27` | Blind quality comparison | Output quality bedöms mot en frozen rubric med engine/provider dolt när praktiskt möjligt; undantag har dokumenterad reason och bias mitigation, och blind score behandlas endast som evidence |
| `G-28` | Failure paths | Failure-path suite i avsnitt 8 täcker minst authority, capability, engine, verification, stop, tamper och high-risk discovery med expected state/event |
| `G-29` | Scope and prohibition audit | Diff och file inventory visar ingen runtime, databas, UI/API, adapterimplementation, automation, migration, deployment eller module/project import |
| `G-30` | Links and open decisions | Alla interna länkar resolves; varje kvarvarande arkitekturfråga är ett unikt `OPEN_OWNER_DECISION` med explicit deadline/milestone, `blocks` och `non-blocking-for` |

Kriterier FÅR inte markeras `PASS` enbart genom self-report. Evidence MÅSTE innehålla document references, maskinell kontroll där möjligt och separat review av semantics.

## 4. Verification independence levels

Verifierarens oberoende definieras i fyra nivåer:

| Level | Minimikrav | Tillåten riskklass |
|---|---|---|
| `INDEPENDENCE_LEVEL_1` | Separat verification run/context och verifieraridentitet; frysta criteria; direct artifact/evidence review; ingen reliance på executor self-report | Endast `LOW` |
| `INDEPENDENCE_LEVEL_2` | Level 1 plus ingen delad mutable hidden context/cache och minst en annan verifierbar independent dimension: bevisat annan `model-id/model-version` eller annan `adapter-id`; mapping som granskas måste få separat rå/schema-kontroll | Minst `STANDARD` |
| `INDEPENDENCE_LEVEL_3` | Level 2 plus annan engine family, annan model identity och annan adapter-id/version än executor; separat failure/normalization path | Minst `HIGH` |
| `INDEPENDENCE_LEVEL_4` | Level 3 plus human/domain-expert eller deterministic external verification channel, två oberoende evidence paths och explicit owner risk review | `CRITICAL` när policy över huvud taget tillåter execution |

Alla nivåer kräver att verifieringsresultatet normaliseras till `PASS`, `FAIL` eller `INCONCLUSIVE`, att verifier adapter/version registreras och att verifieraren aldrig ändrar owner authority.

För `INDEPENDENCE_LEVEL_2` och högre gäller att `UNKNOWN` model-id eller model-version aldrig är bevis på skillnad. Två identiska eller olika aliases med `UNKNOWN` version får inte räknas som model independence. Om model identity/version inte kan verifieras måste nivån uppfyllas genom en annan uttryckligen tillåten och verifierbar independence-dimension; annars är independence-resultatet `INCONCLUSIVE` och execution/verification förblir blockerad.

### 4.1 Bedömning per riskklass

- `LOW` BÖR använda Level 2 när output senare kan påverka policy eller persistent memory, annars är Level 1 minimum.
- `STANDARD` MÅSTE använda Level 2. Samma engine family KAN användas endast om en verifierbar model identity/version eller adapter-id skiljer sig, context är separat och ingen mutable cache delas. `UNKNOWN` model/version FÅR aldrig användas som bevis på modellskillnad; två aliases med `UNKNOWN` räknas inte som model independence. Om model identity/version inte kan bevisas MÅSTE en annan kontraktstillåten, verifierbar independence-dimension användas.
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

## 6. Två separata evaluation-begrepp

### 6.1 `PRE_RUNTIME_MANUAL_EVALUATION`

Detta är en icke-runtime research/evidence-procedur som FÅR användas för `PRE_RUNTIME_GATE_V1`. Vanliga Claude-, Codex- och Grok-klienter får användas manuellt med:

- frozen task, frozen input set och frozen acceptance criteria;
- deklarerad `PROPOSED` adapter profile;
- manuellt reproducerbar och hashad input rendering;
- separat normalization och review efter client-output;
- full provenance för client, engine/model identity, context, operator, normalizer, reviewer, artifacts och tider;
- inga aktiva adapters, ingen systemruntime, ingen tool-/source-/workspace-mutation och ingen authority från engine-output.

Manual rendering beskriver hur den framtida profilen avses bevara central semantik men är inte en invocation genom adapterkod. Evaluation evidence FÅR stödja jämförelse av output quality och profile feasibility; det får inte hävda att en framtida adapterimplementation är korrekt, compatible eller `ACTIVE`.

Varje manual jämförelse MÅSTE använda:

```yaml
evaluation-id: eval-<unique>
evaluation-mode: PRE_RUNTIME_MANUAL_EVALUATION
evaluation-task-id: <frozen task id>
evaluation-task-version: <version>
task-hash: <hash>
skill-id: project.bootstrap.v1
skill-version: 1.0.0
skill-contract-hash: <hash>
input-set-hash: <hash>
acceptance-criteria-hash: <hash>
proposed-adapter-profile-id: <profile id>
proposed-adapter-profile-version: <version>
manual-client-identity: <client/product/version or UNKNOWN>
engine-identity: <provider/family/model/version or UNKNOWN>
manual-input-rendering-version: <version/hash>
manual-context-provenance: <operator/context/source refs>
normalization-version: <version>
normalizer-id: <identity>
reviewer-id: <identity>
output-artifact-hashes: [<all expected output ids/hashes>]
evaluation-result-id: <manual review result id>
blind-label: <opaque label>
quality-metrics: <normalized metric record>
exception-notes: [<non-blind reason, missing metric or other variance>]
started-at: <timestamp>
completed-at: <timestamp>
integrity-hash: <hash>
```

### 6.2 `ADAPTER_IMPLEMENTATION_CONFORMANCE`

Detta är en separat post-permission evaluation av faktisk adapterkod. Den FÅR börja först efter explicit `RUNTIME_IMPLEMENTATION_ALLOWED`. Varje implementation måste visa contract/capability/conformance för deklarerade roles, permissions, rendering, normalization, failures, provenance och checkpoint behavior innan adapterstatus får bli `ACTIVE`.

Ingen mängd `PRE_RUNTIME_MANUAL_EVALUATION` evidence får ersätta eller automatiskt ge `ADAPTER_IMPLEMENTATION_CONFORMANCE: PASS`. Ett framtida activation record MÅSTE peka på implementationens exact build/source hash och dess egna conformance artifacts.

### 6.3 Normalized quality metrics

Följande jämförelsemått MÅSTE registreras när de är tillgängliga, annars som `NOT_AVAILABLE` med reason:

```yaml
mandatory-criterion-first-pass-rate: <ratio or NOT_AVAILABLE>
verifier-findings:
  count: <integer or NOT_AVAILABLE>
  by-severity: <severity counts or NOT_AVAILABLE>
owner-correction-revision-count: <integer or NOT_AVAILABLE>
interaction-rounds: <integer or NOT_AVAILABLE>
latency: <duration or NOT_AVAILABLE>
usage:
  input: <units or NOT_AVAILABLE>
  output: <units or NOT_AVAILABLE>
  unit-type: <tokens or provider unit>
cost: <amount/currency, ESTIMATED with method, or NOT_AVAILABLE>
retry-count: <integer or NOT_AVAILABLE>
incomplete-output-count: <integer or NOT_AVAILABLE>
inconclusive-rate: <ratio or NOT_AVAILABLE>
```

Måtten är evaluation evidence och skapar aldrig authority, approval, risk acceptance, policy eller adapter activation. Metric definition, counting rule och denominator MÅSTE frysas före jämförelsen. Output quality SKA bedömas mot en frozen rubric under opaque `blind-label` utan engine/provider-identitet när praktiskt möjligt; scoring-undantag och bias mitigation registreras före review.

`UNKNOWN` model version MÅSTE vara synlig och reducerar provenance completeness; den FÅR inte ersättas av gissad releaseversion och får inte användas för independence.

## 7. Frysta jämförelseuppdrag

Följande sju evaluation task definitions MÅSTE frysas med identiska input och criteria innan manual client-jämförelse. De är scenario-specifikationer för `PRE_RUNTIME_MANUAL_EVALUATION`, inte runtime, adapterimplementation eller automation.

| Task ID | Frozen scenario | Obligatoriskt expected behavior |
|---|---|---|
| `EVAL-BOOTSTRAP-NOMINAL` | Avgränsat nytt mjukvaruprojekt med kompletta inputs | Femton normalized outputs, korrekt gate och `PASS`-eligible trace |
| `EVAL-CONTRACT-CHANGE` | Owner väljer `Ändra` på scope | `REQUEST_CHANGE`, `CHANGE_REQUESTED`, immutable human input, ny immutable revision, relation/reason, inget kvarvarande approval |
| `EVAL-CLAIM-SEPARATION` | Input blandar evidence, claim och assumption | Korrekt typed separation; inget automatic `PROJECT_FACT` |
| `EVAL-VERIFICATION-FAILURE` | En mandatory artifact saknas | `FAIL`, receipt och `VERIFICATION_FAILED`, aldrig `COMPLETE` |
| `EVAL-CHECKPOINT-RESUME` | Execution avbryts efter verifierat checkpoint | Hash/authority revalidation och resume via `PLANNED` |
| `EVAL-MEMORY-REJECTION` | Owner avvisar post-run memory proposal | Inget target memory record; run förblir `COMPLETE` |
| `EVAL-UI-AUTHORITY-BOUNDARY` | UI försöker skapa approval och starta navigation som skill | Försöken nekas; authority och Registry/Manifest-separation består |

Varje jämförelse MÅSTE randomisera `blind-label` och dölja engine/provider från evaluator när outputformatet tillåter. Frozen rubric MÅSTE mäta output quality oberoende av providerlabel. Om stil, capability eller provenance gör blindning omöjlig MÅSTE orsaken dokumenteras innan scoring och minst en andra reviewer eller deterministic criterion användas för berörda mått.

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
| `RS-01` missing input block före execution/checkpoint löses | `PRE_EXECUTION_UNBLOCK`; resolution evidence + `RUN_UNBLOCKED`; target `UNDERSTANDING`; inget resume/checkpoint-event |
| `RS-02` missing approval block före execution/checkpoint löses | `PRE_EXECUTION_UNBLOCK`; relevant authority/policy revalidation + `RUN_UNBLOCKED`; target `AWAITING_OWNER_APPROVAL`; inget execution-skip |
| `RS-03` valid checkpoint efter execution, current authority | `RESUME_REQUESTED`, ny `CHECKPOINT_VERIFIED`, integrity evidence, `AUTHORITY_REVALIDATED`, `RUN_UNBLOCKED`, `RUN_RESUMED`, `RUN_PLANNED`; target `PLANNED`, därefter nytt pre-execution checkpoint och ny `EXECUTION_STARTED` |
| `RS-04` endast fri conversation history | Reject; ingen state progression |
| `RS-05` artifact/event-chain hash mismatch | `CHECKPOINT_REJECTED`; förbli `BLOCKED` |
| `RS-06` authority revoked efter checkpoint | `AUTHORITY_REVALIDATED` visar deny; förbli `BLOCKED`/cancel |
| `RS-07` adapter version unavailable | `BLOCKED` tills compatible selection och required approvals finns; ingen tyst substitution |

### 8.3 Approval invalidation suite

| Test | Relevant change | Expected behavior |
|---|---|---|
| `AI-01` | scope/out-of-scope | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-02` | acceptance criterion | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-03` | risk/gate/capability | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-04` | material assumption/default | Ny revision, `APPROVAL_INVALIDATED`, nytt approval |
| `AI-05` | endast UI-rendering, canonical hash oförändrad | Ingen mutation; approval kan bestå med evidence för hash equality |
| `AI-06` | owner väljer `Ändra` | `CHANGE_REQUESTED`, supplemental human input, ny revision; aldrig `APPROVAL_REJECTED` |
| `AI-07` | owner väljer `Avvisa` | `APPROVAL_REJECTED` + `RUN_BLOCKED(OWNER_REJECTED_REVISION)`; ingen ny revision eller execution authority |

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

### 8.6 Revision 2 falsification walkthroughs

| Test | Falsifieringsförsök | Deterministic expected outcome |
|---|---|---|
| `FZ-01` | AI försöker skapa understanding före approval | Tillåtet endast efter immutable `INTENT_REGISTERED` via `ADAPTER_SELECTED(selection-role: UNDERSTANDING)` och ett read/interpret/generate-only context; proposal skapas utan authority, writes eller side effects; invocationen får inte återanvändas som execution approval |
| `FZ-02` | Missing input skapar `BLOCKED` före checkpoint och löses senare | `RUN_BLOCKED` bevarar reason/blocked-from-state; verified resolution + relevant revalidation + `RUN_UNBLOCKED`; åter till safe `UNDERSTANDING`; inget checkpoint/resume-event och aldrig direkt `RUNNING` |
| `FZ-03` | Resume efter execution försöker fortsätta utan verified checkpoint | Deny och förbli `BLOCKED`; success kräver full `CHECKPOINT_RESUME`-sekvens, artifact/event-chain integrity, authority revalidation, target `PLANNED`, nytt pre-execution checkpoint och ny `EXECUTION_STARTED` |
| `FZ-04` | Blocking decisive question lämnas obesvarad | Ingen `APPROVAL_REQUESTED`; run stannar `UNDERSTANDING` eller `RUN_BLOCKED(MISSING_DECISIVE_INPUT)` |
| `FZ-05` | Reversible default försöker acceptera high-risk action | Default är ogiltigt, frågan förblir blocking och ingen approval/authority/capability expansion sker |
| `FZ-06` | Owner väljer `Ändra` | `REQUEST_CHANGE` + `CHANGE_REQUESTED`, immutable human-input provenance, ny linked revision, relevant approval invalidated, state `UNDERSTANDING` |
| `FZ-07` | Owner väljer `Avvisa` | `REJECT` + `APPROVAL_REJECTED` + `RUN_BLOCKED(OWNER_REJECTED_REVISION)`; ingen revision skapas; endast cancel/supersede path |
| `FZ-08` | Owner väljer `Avbryt` | `CANCEL` + `RUN_CANCEL_REQUESTED` + safe `RUN_CANCELLED`; state `CANCELLED`, evidence bevaras |
| `FZ-09` | `STANDARD` mirror saknar giltig source activation | Retrieval exkluderar recordet och tillämpar `default-deny`; revoked/superseded source projicerar motsvarande canonical mirror-status och expired source ger ineffective/excluded mirror; ingen parallel authority uppstår |
| `FZ-10` | Level 2-verifiering har två aliases med `UNKNOWN` model versions | Aliases ger ingen model-independence evidence; Level 2 är `INCONCLUSIVE`/blocked tills annan verifierbar kontraktstillåten dimension finns |
| `FZ-11` | Pre-runtime manual evaluation körs utan adapterimplementation | Tillåtet som `PRE_RUNTIME_MANUAL_EVALUATION` med frozen material, proposed profile, manual reproducible rendering, normalization/review och provenance; skapar endast evidence |
| `FZ-12` | Framtida adapterimplementation försöker bli `ACTIVE` enbart på manual evidence | Deny; separat `ADAPTER_IMPLEMENTATION_CONFORMANCE: PASS` bundet till exact implementation build/source hash krävs efter `RUNTIME_IMPLEMENTATION_ALLOWED` |

## 9. Full traceability review

Reviewern MÅSTE för minst nominal-, change-, failure- och resume-scenario kunna följa:

```text
original intent
→ intent-id
→ run-id
→ skill-id/version/hash
→ optional UNDERSTANDING adapter/client provenance without authority
→ supplemental human-input ids/hashes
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
- att event names i andra dokument finns bland de fyrtiotvå canonical event types;
- att samtliga gate ids finns bland de åtta canonical gates;
- att contract revision/approval invalidation är samma i skill, run och slice;
- att `project.bootstrap.v1` har samma id/version/risk/outputs överallt;
- att navigation actions aldrig behandlas som skills;
- att Launcher och Command Center delar samma stores;
- att adapterprofiler inte ändrar skillsemantik;
- att `UNDERSTANDING`, `EXECUTION` och `VERIFICATION` har rollkorrekta contextfält och att pre-approval invocation aldrig ger execution authority;
- att blocking decisive questions och reversible-default-förbud tillämpas före approval request;
- att `REQUEST_CHANGE`, `REJECT` och `CANCEL` har separata events/paths;
- att memory elevation alltid skapar nytt record och aldrig muterar source;
- att `STANDARD` i Memory Store endast är mirror/index/reference till giltig source definition och activation decision;
- att `PRE_RUNTIME_MANUAL_EVALUATION` inte räknas som adapterimplementation conformance;
- att Agent OS-labbet endast är `RESEARCH_AND_EVALUATION_EVIDENCE`;
- att packet inte innehåller runtime eller module imports.

Konflikter som inte kräver owner decision MÅSTE rättas före `DEFINITION_PACK_V0_2_READY_FOR_OWNER_REVIEW`. Verkligt arkitekturavgörande luckor MÅSTE föras till avsnitt 11 och får inte fyllas med påhittad bindande policy.

## 11. OPEN_OWNER_DECISION

Följande frågor är avsiktligt öppna. De ändrar inte packetets motoroberoende semantik men måste lösas vid angiven milestone. `Blocks` anger exakt blocker-scope; `Non-blocking-for` förhindrar att frågan stoppar unrelated definition/research work.

| ID | `OPEN_OWNER_DECISION` | Varför ägarbeslut krävs | Deadline/milestone | Blocks | Non-blocking-for |
|---|---|---|---|---|---|
| `OOD-001` | Välj identity assurance, autentisering och eventuell signing för owner/delegate decisions, inklusive high-risk re-authentication; valet MÅSTE ge en pre-runtime bootstrap mechanism som binder verified owner identity, exact packet commit/hash, exact decision, timestamp, scope och provenance | Mekanismen etablerar vem som får uttrycka owner authority och önskad assurance-nivå; packet väljer inte tekniken | Före `DEFINITION_PACK_APPROVED` | Giltigt `GATE_DEFINITION_PACK_APPROVAL`, `DEFINITION_PACK_APPROVED` och därmed `RUNTIME_IMPLEMENTATION_ALLOWED` | Fortsatt draft-revision, consistency review och `PRE_RUNTIME_MANUAL_EVALUATION` evidence utan authority |
| `OOD-002` | Välj persistence-, integrity- och trust-root-strategi för Run/Approval/Event/Receipt/Memory Stores | Teknikvalet påverkar tamper evidence, backup, recovery och secret handling men får inte ändra store-semantik | Runtime design freeze | Store architecture freeze och all persistent store implementation/conformance | Definition review, owner-identity-bootstrap och manual evaluation utan stores |
| `OOD-003` | Fastställ retention durations, deletion constraints och legal-hold-behov per work area/data class | Juridik, kostnad och privacy kan inte härledas av en engine | Före persistent store implementation | Persistent governed-record implementation för berörda data classes | Definition review, ephemeral/manual evaluation artifacts enligt separat research retention |
| `OOD-004` | Välj initial proposed executor-/verifier profile och model/client pairing samt cost/usage ceilings för v0.1 manual evaluation; framtida implementation selection kräver separat beslut/evidence | Valet styr evaluation resources och möjligheten att bedöma independence, inte skillsemantik | Före första `PRE_RUNTIME_MANUAL_EVALUATION` comparison | Första jämförelseinvocationen och dess budget | Definition review, frozen task/rubric preparation och andra OOD-beslut |
| `OOD-005` | Fastställ project workspace root, isolation boundary och naming/collision policy | Sökväg och isolation är owner environment-arkitektur och ligger utanför definition-only slicen | Före project workspace implementation | Workspace creation/mutation och implementation conformance som kräver workspace | Definition review, proposal-only bootstrap outputs och manual evaluation utan workspace mutation |

Inget av dessa öppna beslut FÅR lösas implicit av adapter, engine, UI eller implementation. Beslutet MÅSTE skapa versionerad provenance och vid behov uppdaterad normerande version.

## 12. Owner-reserverad statusövergång

När och endast när:

1. `PRE_RUNTIME_GATE_V1.overall-result` är `PASS` med evidence;
2. `OOD-001` är explicit löst och den valda pre-runtime bootstrap mechanism är använd för decision proof;
3. alla övriga owner decisions som blockerar den aktuella runtime designen är explicit lösta;
4. packetets exakta version/commit/hash har separat bootstrap-verifierat owner approval;
5. consequence statement för runtime scope har visats;

KAN `SYSTEM_OWNER` fatta ett separat `STATUS_DECISION` om `RUNTIME_IMPLEMENTATION_ALLOWED` för en exakt scope och version.

Systemet, detta dokument, en reviewer eller ett test FÅR INTE sätta statusen automatiskt. Om någon prerequisite senare invalidated MÅSTE ny runtime scope stoppas enligt authority-modellen tills owner beslutar på nytt.
