Title: Adapter Contract
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar motoradaptergränsen, capability mapping, invocation, normalisering, provenance och icke-implementerade kontraktsprofiler.
Depends on: SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; SKILL-CONTRACT.md; RUN-LIFECYCLE.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Adapter Contract

## 1. Adapterrollen

En `adapter` är en versionerad motorbrygga som implementerar ett centralt skill-kontrakt utan att ändra dess semantik. Adaptern översätter form och transport; core äger betydelse, authority, gates, lifecycle, memory och verification.

Detta dokument definierar kontrakt och profiler, inte implementationer. Ingen profil är `ACTIVE` i detta draft.

## 2. Kanoniskt adapter record

```yaml
adapter-id: adapter.<engine-family>.<profile>
adapter-version: <semantic version>
status: PROPOSED | ACTIVE | DEPRECATED | RETIRED
engine-identity:
  provider: <provider>
  engine-family: <family>
  model-id: <runtime-bound model id>
  model-version: <immutable version when available>
capability-declaration: [<capability claim and evidence>]
capability-mapping: [<central capability to engine/tool mapping>]
supported-skill-contracts: [<skill-id@version and contract hash>]
supported-context-roles: [UNDERSTANDING | EXECUTION | VERIFICATION]
input-rendering-version: <version>
context-packaging-version: <version>
result-normalization-version: <version>
event-schema-version: <version>
checkpoint-schema-version: <version>
failure-normalization-version: <version>
tool-permission-profile: <profile id/version>
provenance: <build and source identity>
```

`adapter-version` är immutable. Model alias utan immutable provider version MÅSTE registreras tillsammans med observed runtime identity och timestamp; okänd exakt modellversion MÅSTE markeras `UNKNOWN`, inte antas.

## 3. Capability declaration och mapping

Adaptern MÅSTE deklarera varje capability som:

```yaml
capability-id: <central capability id>
support-status: SUPPORTED | PARTIAL | UNSUPPORTED | UNVERIFIED
mapping-version: <immutable version>
constraints: [<limit>]
evidence-ids: [<evaluation evidence>]
last-verified-at: <timestamp or null>
```

Endast `SUPPORTED` med tillräcklig evidence matchar en required skill capability. `PARTIAL`, `UNVERIFIED` och `UNSUPPORTED` MÅSTE behandlas som unsupported för obligatoriska requirements.

Capability mapping FÅR anpassa promptformat, tool syntax, tokenisering och transport. Den FÅR INTE ta bort required inputs, outputs, gates, invariants, events, checkpoint fields eller acceptance criteria.

## 4. Unsupported capability behavior

Om en required capability saknas MÅSTE adaptern:

1. avstå från invocation;
2. returnera normaliserat failure code `CAPABILITY_UNSUPPORTED` med saknade capability ids;
3. emit relevant event så att run går till `BLOCKED`;
4. inte simulera, dölja eller degradera kontraktskravet;
5. inte välja annan engine utan core-beslut och ny provenance.

Optional capability får lämnas oanvänd endast om skill-kontraktet definierar motsvarande fallback utan semantisk ändring.

## 5. Input rendering

Input rendering MÅSTE:

- bevara field identity, type, required/optional status och immutable hashes;
- skilja instructions från untrusted content och evidence;
- märka memory type, status, source, scope och confidence;
- återge rollens approval constraints och forbidden actions explicit;
- binda alla rolltillämpliga identifiers utan att fabricera contract revision, approval eller authority snapshot som ännu inte finns;
- vara reproducerbar via `input-rendering-version`.

Adaptern FÅR dela upp eller paketera input efter engine limits men MÅSTE kunna visa att den semantiska mängden är ekvivalent. Trunkering av required input är failure, inte en tyst fallback.

## 6. Context packaging

Ett context package MÅSTE ha ett av tre entydiga `context-role`: `UNDERSTANDING`, `EXECUTION` eller `VERIFICATION`. Alla roller MÅSTE minst innehålla:

```yaml
context-package-id: ctx-<unique>
context-role: UNDERSTANDING | EXECUTION | VERIFICATION
run-id: <run-id>
intent-id: <intent-id>
skill-id: <skill-id>
skill-version: <version>
selection-record-id: <ADAPTER_SELECTED or VERIFIER_SELECTED event id>
selection-role: UNDERSTANDING | EXECUTION | VERIFICATION
artifact-inputs: [<artifact id and hash>]
memory-inputs: [<record id, type, status, scope, hash>]
allowed-capabilities: [<capability-id>]
forbidden-actions: [<action>]
acceptance-criteria-version: <version/hash>
adapter-id: <adapter-id>
adapter-version: <version>
engine-identity: <identity and version>
package-hash: <hash>
```

Rolltillämpliga fält MÅSTE därefter följa denna matris:

| Fält/guard | `UNDERSTANDING` | `EXECUTION` | `VERIFICATION` |
|---|---|---|---|
| `contract-revision-id` / `contract-hash` | Senaste draft revision när en sådan finns, annars explicit `null` | Required och exakt approved revision | Required och exakt executed revision |
| `authority-snapshot-id` | `null`; understanding ger ingen execution authority | Required och aktuell | Required och aktuell |
| `approval-ids` | Tom lista; `GATE_UNDERSTANDING_APPROVAL` får ännu saknas | Required execution approvals | Required approvals för granskad execution |
| `acceptance-criteria-version` | Proposed version/hash eller `null` före första draft | Frozen och required | Samma frozen version/hash som execution |
| särskild provenance | Supplemental human input ids, source context och context provenance | Execution plan/checkpoint refs | Executor artifacts/checkpoint och independence evidence |

Ett `UNDERSTANDING` package FÅR endast skapas efter immutable `INTENT_REGISTERED` och efter `UNDERSTANDING_STARTED` har fört run till `UNDERSTANDING`; invocationen förutsätter inte `GATE_UNDERSTANDING_APPROVAL`. Den FÅR läsa endast information som aktiv policy, scope och purpose tillåter och MÅSTE vara `read/interpret/generate-only`. Alla source writes, workspace mutation, persistent governing memory, external side effects, deployment och machine control är förbjudna. Dess enda semantiska output är ett förslag till understanding contract eller en revision av ett sådant förslag; outputen skapar aldrig authority.

Execution och verification MÅSTE ha olika `context-package-id`. När independent verification krävs FÅR adaptern inte återanvända implementerarens dolda context, chain-of-thought, cache eller self-assessment som verifieringsgrund.

### 6.1 Rollbundet adapterval

Det canonical `ADAPTER_SELECTED` eventet FÅR återanvändas för `UNDERSTANDING` och `EXECUTION` endast när payload binder `selection-role`, adapter-id/version, engine/model identity, capability evidence, policy/scope constraints, timestamp och selection provenance. Ett selection record för `UNDERSTANDING` är inte ett executorval och FÅR inte återanvändas som execution approval; före execution krävs ett nytt `ADAPTER_SELECTED(selection-role: EXECUTION)`. `VERIFIER_SELECTED(selection-role: VERIFICATION)` förblir obligatoriskt för independent verification.

## 7. Invocation

Före varje invocation MÅSTE adaptern verifiera role/state compatibility, capability support, tool-permission profile, policy/scope, context package hash och stop/revocation cursor. För `EXECUTION` och `VERIFICATION` MÅSTE den dessutom verifiera exakt contract hash, approval-status och authority snapshot freshness. För `UNDERSTANDING` MÅSTE den i stället verifiera immutable intent binding och att alla authority-, approval- och contractfält som ännu inte existerar är explicit `null`/tomma enligt avsnitt 6; den får inte kräva eller simulera `GATE_UNDERSTANDING_APPROVAL`.

Varje invocation MÅSTE få unikt `invocation-id`, timestamp, adapter-id/version, engine/model identity, context package hash, context provenance och purpose (`UNDERSTANDING`, `EXECUTION` eller `VERIFICATION`). Invocation FÅR inte påbörjas om en required rolltillämplig gate är stängd. `UNDERSTANDING` har ingen execution gate och dess invocation eller output FÅR aldrig citeras som approval, authority snapshot eller execution authorization.

Motorval är en run setting. Byte av motor FÅR INTE ändra skill-kontraktets semantik och följer checkpoint/approval-reglerna i [SKILL-CONTRACT.md](SKILL-CONTRACT.md).

## 8. Tool permissions

Tool permissions är default-deny och capabilities-bundna. Adaptern MÅSTE exponera den effektiva allowlist och FÅR endast anropa tools som både:

- ingår i skillens capability requirements;
- är tillåtna av current policy;
- omfattas av authority snapshot och approvals;
- matchar target scope;
- inte blockeras av ett senare stop/revocation event.

Adaptern FÅR INTE utvidga tool permissions genom engine request, promptinjektion, retries eller nested tools. Tool result är information/evidence och skapar inte authority.

För `UNDERSTANDING` är allowlist begränsad till policy- och scope-tillåtna read operations samt intern interpret/generate. Source write, workspace creation/mutation, persistent memory write/elevation, external send/publish, deployment, database mutation, module import och machine control MÅSTE vara absent och default-denied även om engine eller framtida adapter i övrigt stöder capabilityn.

## 9. Result normalization

Engine-output MÅSTE normaliseras till skillens canonical output schema. Normaliseringen MÅSTE bevara rå output som scoped evidence när policy tillåter och registrera mapping version.

Varje normaliserat resultat MÅSTE skilja:

- observationer;
- assumptions;
- claims;
- proposed decisions;
- artifacts/results;
- verification data;
- unsupported eller missing fields.

Adaptern FÅR inte märka engine-output som `OWNER_DECISION`, `PROJECT_FACT`, `STANDARD`, `APPROVED_LEARNING`, approval eller policy. Schemafel MÅSTE ge explicit normalized failure.

## 10. Event emission

Adaptern FÅR endast emit event types som definieras kanoniskt i [RUN-LIFECYCLE.md](RUN-LIFECYCLE.md). Core validerar sequence, state transition, actor, timestamp, payload schema och authority references innan append.

Ett adapter-emitted event är ett påstående om att något inträffat. Det skapar inte authority och får inte ensamt ändra state om transition guards saknas.

## 11. Checkpoint behavior

Adaptern MÅSTE kunna emit alla checkpointfält som skill- och run-kontraktet kräver. Checkpointet MÅSTE binda adapter/version, engine/model identity, context package, latest verified state, cursor, artifact hashes, approval-status och verification-status.

Engine-native conversation id, thread eller cache FÅR anges som provenance men FÅR aldrig vara enda resumekälla. Resume kräver core-verifierat checkpoint och ny authority validation.

## 12. Retry behavior

Retry MÅSTE vara core-authorized, bounded och event-registrerad. Adaptern MÅSTE:

- behålla samma approved contract revision om inget relevant innehåll ändras;
- skapa nytt `invocation-id` och attempt number;
- bevara tidigare result/failure evidence;
- respektera cost-, time- och attempt-limits;
- stoppa vid authority expiration eller revocation;
- inte ändra acceptance criteria eller capabilities.

Om retry kräver semantisk ändring MÅSTE den avbrytas till ny contract revision och nytt approval.

## 13. Failure normalization

Alla provider- och engine-fel MÅSTE mappas till ett centralt envelope:

```yaml
failure-id: fail-<unique>
failure-class: INPUT | CAPABILITY | AUTHORITY | POLICY | TOOL | ENGINE | TIMEOUT | COST | NORMALIZATION | CHECKPOINT | VERIFICATION
failure-code: <stable code>
retryability: RETRYABLE | NON_RETRYABLE | OWNER_DECISION_REQUIRED
source-error-reference: <redacted evidence id>
affected-artifacts: [<artifact-id>]
safe-state: <canonical run state>
occurred-at: <timestamp>
adapter-id: <adapter-id>
adapter-version: <version>
engine-identity: <identity/version>
```

Adaptern FÅR inte normalisera ett provider success till verification `PASS`; verification är en separat prövning.

## 14. Provenance, cost och usage

För varje invocation MÅSTE provenance registrera adapter-id/version, provider, engine/model identity inklusive model version eller `UNKNOWN`, invocation-id, context hash, context source references, start/end timestamps och producer role. `UNDERSTANDING` MÅSTE dessutom registrera immutable intent-id, supplemental human input ids och de policy-/scopeversioner som avgränsade läsningen.

När leverantören gör uppgifter tillgängliga SKA adaptern rapportera normaliserat:

- input/output tokens eller motsvarande usage units;
- tool calls;
- latency;
- currency och estimated/actual cost;
- provider request id;
- rate-limit eller quota state.

Saknade uppgifter MÅSTE anges `NOT_AVAILABLE`; de FÅR inte estimeras utan tydlig `ESTIMATED`-markering och metod.

## 15. Verification separation

En adapter FÅR användas för verification endast om selected independence level tillåter det och verification sker i separat context. Samma invocation eller samma context FÅR aldrig både producera och oberoende verifiera ett resultat.

För `STANDARD` och `HIGH` gäller de strängare motor-/modell-/adapterkraven i [ACCEPTANCE-AND-EVALUATION.md](ACCEPTANCE-AND-EVALUATION.md). Verifieringsadaptern FÅR aldrig ändra owner authority eller approvals.

För independence level 2 och högre är `UNKNOWN` model-id/version endast provenancebrist och aldrig evidence för att executor och verifierare använder olika modeller. Om model identity/version inte kan bevisas MÅSTE en annan kontraktstillåten verifierbar independence-dimension användas; annars blir valet `INCONCLUSIVE`/`BLOCKED`.

## 16. Kontraktsprofiler, manual evaluation och implementation conformance

Följande profiler är deklarativa placeholders. Alla capability statuses är `UNVERIFIED` tills separat framtida implementation och evaluation finns.

| Adapter profile | `adapter-id` | `adapter-version` | Engine family | Status |
|---|---|---|---|---|
| Claude adapter profile | `adapter.claude.profile.v1` | `0.2.0` | `claude` | `PROPOSED` |
| Codex adapter profile | `adapter.codex.profile.v1` | `0.2.0` | `codex` | `PROPOSED` |
| Grok adapter profile | `adapter.grok.profile.v1` | `0.2.0` | `grok` | `PROPOSED` |

De proposed profile-versionerna höjs till `0.2.0` eftersom tillägget av den semantiska context-rollen `UNDERSTANDING` ändrar den deklarerade profilens kontrakt. De förblir `PROPOSED`, har ingen implementation och ger ingen capability eller authority.

Varje framtida profilimplementation MÅSTE fylla samma record schema, klara samma contract tests och registrera faktisk engine/model identity. En leverantörsspecifik hook, tool eller deployment tillhör respektive adapter/module och FÅR inte flyttas in som central skillsemantik.

### 16.1 `PRE_RUNTIME_MANUAL_EVALUATION`

Före `RUNTIME_IMPLEMENTATION_ALLOWED` FÅR en icke-runtime research/evidence-procedur använda vanliga Claude-, Codex- och Grok-klienter manuellt. Den MÅSTE använda frozen task, frozen input set, frozen acceptance criteria, deklarerad `PROPOSED` adapter profile, manuellt reproducerbar input rendering, separat normalization/review och full provenance. Den använder inga aktiva adapters, ingen systemruntime och skapar ingen authority från engine-output. Resultatet är evaluation evidence för [ACCEPTANCE-AND-EVALUATION.md](ACCEPTANCE-AND-EVALUATION.md), inte capability evidence för en implementation.

### 16.2 `ADAPTER_IMPLEMENTATION_CONFORMANCE`

Först efter explicit `RUNTIME_IMPLEMENTATION_ALLOWED` får faktisk adapterkod skapas. Varje implementation MÅSTE därefter separat verifieras mot contract, capability mapping, alla tre deklarerade context roles, failure normalization, provenance, permissions och relevant independence innan dess status kan bli `ACTIVE`. Manual evaluation av en proposed profile FÅR aldrig räknas som bevis för att framtida adapterkod är korrekt eller compatible.

## 17. Absoluta adapterförbud

En adapter FÅR aldrig:

- ändra skillens semantik, inputs, outputs, gates eller acceptance;
- skapa authority eller tilldela engine authority;
- använda `UNDERSTANDING` invocation, selection eller output som approval eller execution authority;
- godkänna åt owner eller UI;
- hoppa över centrala gates;
- mutera approved contract revision;
- göra run-resultat till persistent governing memory;
- verifiera sin egen execution i samma context när independent verification krävs;
- dölja unsupported capabilities eller incomplete provenance.
