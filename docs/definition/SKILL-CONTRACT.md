Title: Skill Contract
Status: DRAFT
Version: 0.1.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar det motoroberoende skill-kontraktet, Skill Registry-regler och den fullständiga aktiva skillen project.bootstrap.v1.
Depends on: SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; WORK-AREAS.md; MEMORY-MODEL.md
Supersedes: None
Last updated: 2026-08-17

# Skill Contract

## 1. Grundprincip

En `skill` är ett versionerat, motoroberoende, körbart arbetskontrakt i `Skill Registry`. En skill definieras exakt en gång centralt. Engine-adapters MÅSTE implementera samma kontrakt och FÅR aldrig ändra dess semantik, authority, gates, inputs, outputs, acceptance criteria eller verification requirements.

`Skill Registry` innehåller endast körbara arbetskontrakt. Systemvyer och navigation actions hör till `Navigation Manifest` enligt [SYSTEM-BOUNDARIES.md](SYSTEM-BOUNDARIES.md) och FÅR INTE registreras som skills.

## 2. Kanoniskt skill record

Varje skill-version MÅSTE definiera:

```yaml
skill-id: <stable dotted id>
skill-version: <semantic version>
status: DRAFT | ACTIVE | DEPRECATED | RETIRED | SUPERSEDED
display-metadata:
  display-name: <localized label>
  description: <localized description>
  category: <canonical category-id>
menu-exposure:
  exposed: <boolean>
  menu-label: <label or null>
work-area-binding:
  primary: <work-area-id>
  secondary: [<work-area-id>]
intent-matching: <rules>
required-inputs: [<typed input>]
optional-inputs: [<typed input>]
canonical-outputs: [<typed output>]
preconditions: [<condition>]
postconditions: [<condition>]
invariants: [<invariant>]
risk-class: LOW | STANDARD | HIGH | CRITICAL
capability-requirements: [<capability-id>]
authority-requirements: [<authority constraint>]
approval-gates: [<approval-gate-id>]
verification-contract: <frozen contract>
failure-states: [<canonical run state and failure code>]
checkpoint-policy: <policy>
memory-read-policy: <policy>
memory-write-policy: <policy>
provenance: <definition provenance>
deprecation: <policy>
superseding: <policy>
compatibility: <compatibility constraints>
contract-hash: <content hash>
```

## 3. Identifiering och versionering

`skill-id` behåller stabil identitet över kompatibla versioner. `skill-version` följer semantic versioning:

- `MAJOR`: semantik, required inputs, canonical outputs, gates, invariants eller acceptance ändras inkompatibelt;
- `MINOR`: bakåtkompatibel capability eller optional field läggs till;
- `PATCH`: redaktionell precisering som inte ändrar körbar betydelse.

En publicerad version är immutable. Ändring kräver nytt versionerat record och ny `contract-hash`. En adapter FÅR inte hävda compatibility utan att varje requirement har verifierats.

`project.bootstrap.v1` är ett stabilt skill-id; dess initiala semantic version är `1.0.0`.

## 4. Risk classes

| Risk class | Kanonisk betydelse |
|---|---|
| `LOW` | Reversibelt, lokalt informationsarbete utan känslig authority eller extern sidoeffekt |
| `STANDARD` | Avgränsat professionellt arbete med krav på explicit understanding approval och oberoende verification |
| `HIGH` | Kan ge väsentlig data-, ekonomi-, säkerhets-, maskin- eller publiceringspåverkan och kräver high-risk gate |
| `CRITICAL` | Kan ge allvarlig eller irreversibel påverkan; default är deny utan särskild owner-aktiverad policy |

Om flera indikatorer gäller MÅSTE högsta relevanta klass användas. En adapter FÅR höja riskklass som försiktighetsåtgärd men FÅR INTE sänka den centralt definierade miniminivån.

## 5. Skill Registry-regler

Registry MÅSTE för varje entry exponera exakt `skill-id`, `skill-version`, status, contract hash, menu metadata, work-area binding, risk class och required capabilities.

En skill visas som körbart arbetsval endast när:

1. status är `ACTIVE` i en ägaraktiverad packet-version;
2. selected adapter visar verifierad capability compatibility;
3. aktuella policies inte blockerar användningen;
4. intentets scope matchar skillens work-area och boundaries.

I v0.1 MÅSTE Registry innehålla exakt en active entry: `project.bootstrap.v1@1.0.0`. Före owner activation är entryn i detta draft endast `PROPOSED`, även om den nedan beskriver avsedd status `ACTIVE` för v0.1.

## 6. `project.bootstrap.v1@1.0.0`

### 6.1 Identitet och presentation

```yaml
skill-id: project.bootstrap.v1
skill-version: 1.0.0
intended-v0.1-status: ACTIVE
display-metadata:
  display-name: Starta nytt projekt
  description: Skapa ett verifierat, motoroberoende besluts- och planeringsunderlag för ett nytt projekt.
  category: project_definition
menu-exposure:
  exposed: true
  menu-label: Starta nytt projekt
work-area-binding:
  primary: wa.software_ai
  secondary:
    - wa.documentation_communication
risk-class: STANDARD
```

Primary binding är standard för systemutvecklingsprojekt. Under understanding phase MÅSTE skillen föreslå korrekt primary/secondary work-area binding för andra projekttyper utan att aktivera nya work areas.

### 6.2 Intent matching

Skillen matchar när användaren explicit väljer `Starta nytt projekt` eller uttrycker avsikt att definiera/bootstrap ett nytt, avgränsat project. Automatisk klassificering FÅR föreslå matchen men FÅR INTE starta run eller godkänna förståelsekontraktet.

Om intent främst gäller ändring i ett befintligt project, runtimeimplementation, modulimport eller en navigation action MÅSTE matchningen avvisas eller föras till `BLOCKED`; skillens scope får inte tänjas för att täcka detta.

### 6.3 Required inputs

| Field | Type | Requirement |
|---|---|---|
| `intent-text` | string | Användarens registrerade ursprungliga intent, bevarat immutable |
| `project-name` | string | Föreslaget projektnamn; får markeras provisional |
| `project-purpose` | string | Önskat resultat och varför projektet behövs |
| `owner-id` | identity reference | Verifierbar beslutsägare |
| `constraints` | list | Kända tids-, säkerhets-, teknik- och scopeconstraints; tom lista är explicit |

### 6.4 Optional inputs

| Field | Type | Hantering |
|---|---|---|
| `known-facts` | typed record references | Behandlas enligt memory type/status; aldrig som implicit fact |
| `source-evidence` | evidence references | Hashas och provenance-registreras |
| `preferred-work-area-id` | work-area reference | Valideras mot taxonomin |
| `engine-preference` | engine selector | Endast run setting; ändrar aldrig kontraktet |
| `project-workspace-proposal` | path proposal | Valideras men inget workspace skapas i v0.1-slicen |
| `desired-deadline` | timestamp | Constraint, inte automatisk authority |
| `stakeholders` | identity list | Informativt; ger ingen authority |
| `prior-project-references` | project/evidence references | Read endast om scope och policy tillåter |

Saknade optional inputs MÅSTE redovisas som absence, assumption eller decisive question; de FÅR inte fyllas med dolda defaults.

### 6.5 Canonical outputs

Skillkedjan MÅSTE producera följande femton namngivna outputs:

1. `understanding-contract` — immutable, revisionshanterat kontrakt som godkänns före execution;
2. `verified-facts` — typed facts med evidence och validation;
3. `assumptions` — synliga assumptions med konsekvens och validation plan;
4. `decisive-questions` — frågor vars svar kan ändra scope, authority, risk eller acceptance;
5. `reversible-defaults` — explicit märkta, reversibla defaults med rollback/ändringspunkt;
6. `scope` — inkluderat arbete, gränser och deliverables;
7. `out-of-scope` — explicit exkluderat arbete;
8. `authority-map` — decisions, actors, scopes och gates; kartan skapar inte authority;
9. `project-structure-proposal` — föreslagen struktur, aldrig skapad workspace eller kod i denna slice;
10. `acceptance-criteria` — mätbara, frysta kriterier med ids;
11. `work-plan` — ordnade steg, dependencies och owner decision points;
12. `verification-plan` — artifacts, evidence, method, independence level och expected receipts;
13. `risk-register` — risk-id, sannolikhet, påverkan, mitigation, owner och residual risk;
14. `handoff` — självbärande överlämning som refererar samtliga relevanta artifacts och öppna decisions;
15. `verification-receipt` — normaliserat receipt utfärdat av verifieraren, inte implementeraren.

Varje output MÅSTE bära `run-id`, `intent-id`, `skill-id`, `skill-version`, `contract-revision-id`, artifact version, producer identity, source refs och content hash. Tomma sektioner MÅSTE vara explicita, inte utelämnade.

### 6.6 Understanding contract

Före execution MÅSTE skillens understanding phase skapa en contract revision som minst binder:

- ursprungligt intent och tolkad avsikt;
- required/optional input state;
- verified facts, claims och assumptions som förståelsen beror på;
- decisive questions och reversible defaults;
- scope och out-of-scope;
- selected work areas och risk class;
- preliminär authority map och approval gates;
- acceptance criteria och verification approach;
- föreslagen executor/adapter setting, uttryckligen icke-semantisk;
- revisionsorsak, parent revision och contract hash.

Endast exakt godkänd revision FÅR exekveras. Owner-valet `Ändra` MÅSTE skapa en ny revision, bevara den föregående, länka revisionerna, registrera reason, invalidatera tidigare execution approval när relevant innehåll ändras och kräva nytt explicit approval. En godkänd revision FÅR aldrig muteras.

### 6.7 Preconditions

Före `RUNNING` MÅSTE:

- intent vara registrerat och immutable;
- required inputs vara närvarande eller blockerande luckor synliga;
- understanding contract revision vara immutable;
- `GATE_UNDERSTANDING_APPROVAL` vara `APPROVED` för exakt revision;
- authority snapshot vara giltigt;
- executor adapter ha verifierade required capabilities;
- verifierare och independence level vara valda;
- acceptance criteria vara frysta;
- project workspace, modules och externa services förbli orörda.

### 6.8 Postconditions

En run får `COMPLETE` endast när:

- alla canonical outputs utom eventuellt separat memory proposal finns och är hashade;
- varje acceptance criterion har normaliserat result;
- independent verification är `PASS`;
- `verification-receipt` är utfärdat och lagrat;
- final run state och obligatoriska events är registrerade;
- unresolved items är märkta `OPEN_OWNER_DECISION`, assumption eller out-of-scope;
- inget run-resultat har upphöjts till persistent governing memory utan separat gate.

### 6.9 Invariants

Följande invariants gäller genom hela run:

- engine choice ändrar aldrig skillsemantik;
- UI, adapter och engine saknar systemauthority;
- original intent och tidigare contract revisions bevaras;
- inga gates hoppas över;
- claims presenteras aldrig som verified facts;
- reversible defaults är synliga och får ersättas av owner decision;
- verifieraren godkänner inte implementerarens self-report utan artifacts/evidence;
- output mutation efter hashning skapar ny artifact version;
- project structure är endast proposal i Vertical Slice 001;
- memory proposal är separat och får avvisas utan att ändra verifierat run-resultat.

### 6.10 Capability requirements

Required capability ids är:

- `cap.intent.interpret`;
- `cap.context.structured_read`;
- `cap.evidence.reference`;
- `cap.artifact.structured_generate`;
- `cap.provenance.emit`;
- `cap.event.emit`;
- `cap.checkpoint.emit`;
- `cap.result.normalize`.

Följande capabilities är uttryckligen inte required och FÅR INTE användas i denna slice: source write, workspace creation, external send, deployment, database mutation, module import eller machine control.

### 6.11 Authority och approval gates

Execution kräver `RUN_APPROVAL_AUTHORITY` härledd från `GATE_UNDERSTANDING_APPROVAL` för exakt revision. Om understanding identifierar high-risk eller external-side-effect arbete MÅSTE detta placeras out-of-scope eller blockeras; skillen får inte själv lägga till capabilityn.

`GATE_MEMORY_ELEVATION` används endast för ett valfritt separat persistent memory proposal efter verifierat resultat. Gaten påverkar inte receiptets verification result.

### 6.12 Verification contract

Risk class `STANDARD` kräver minst `INDEPENDENCE_LEVEL_2` enligt [ACCEPTANCE-AND-EVALUATION.md](ACCEPTANCE-AND-EVALUATION.md). Verifieraren MÅSTE använda en separat verification run eller context, frysta acceptance criteria, artifact hashes och source evidence.

Resultatet MÅSTE normaliseras som `PASS`, `FAIL` eller `INCONCLUSIVE`. `PASS` kräver att alla obligatoriska outputfält finns, att fact/assumption/claim är korrekt separerade, att authority map och gates är spårbara, att scope är internt konsekvent och att ingen förbjuden mutation eller side effect har skett.

### 6.13 Failure states och codes

| Run state | Skill failure code | Betydelse |
|---|---|---|
| `BLOCKED` | `MISSING_DECISIVE_INPUT` | Avgörande owner input saknas |
| `BLOCKED` | `AUTHORITY_UNAVAILABLE` | Giltig authority eller approval saknas |
| `BLOCKED` | `CAPABILITY_UNSUPPORTED` | Ingen kompatibel adapter kan uppfylla kontraktet |
| `VERIFICATION_FAILED` | `ACCEPTANCE_NOT_MET` | Artifacts/evidence uppfyller inte frysta kriterier |
| `VERIFICATION_FAILED` | `PROVENANCE_INCOMPLETE` | Required traceability saknas |
| `FAILED` | `UNRECOVERABLE_EXECUTION_FAILURE` | Execution kan inte återupptas säkert |
| `CANCELLED` | `OWNER_CANCELLED` | Giltig cancellation har tillämpats |

Failure FÅR INTE döljas genom en partiell `COMPLETE`.

### 6.14 Checkpoint policy

Checkpoint krävs före execution, efter varje material artifact set, före verification och före resume. Varje checkpoint MÅSTE minst binda:

- `run-id`, `intent-id`, `skill-id`, `skill-version`;
- `contract-revision-id` och contract hash;
- `authority-snapshot-id` och hash;
- `adapter-id`, `adapter-version`, engine identity och model/version;
- senaste verifierade state;
- event sequence/cursor;
- artifact ids och hashes;
- approval-status;
- verification-status;
- checkpoint timestamp, producer och hash.

Resume FÅR endast ske från ett verifierat checkpoint, aldrig enbart från fri konversationshistorik.

### 6.15 Memory read/write policy

Read är begränsad till records vars scope, status, confidentiality, validity och purpose matchar run. Adapter context MÅSTE visa record type/status så att claim inte framstår som fact.

Run-local outputs skrivs som artifacts/events/receipts till respektive logiska store. Ingen canonical output blir automatiskt persistent `PROJECT_FACT`, `STANDARD` eller `APPROVED_LEARNING`. Ett valfritt proposal följer [MEMORY-MODEL.md](MEMORY-MODEL.md) och `GATE_MEMORY_ELEVATION`.

### 6.16 Provenance, deprecation och superseding

Skilldefinitionens provenance MÅSTE inkludera definition packet-version, owner activation decision när sådan finns, contract hash och source document-version.

Deprecation hindrar nya runs efter ett annonserat datum men ändrar inte gamla run records. Retirement förbjuder nya runs. Superseding MÅSTE ange replacement skill-id/version, compatibility och migration semantics; det muterar inte äldre kontrakt eller receipts.

### 6.17 Compatibility

En adapterversion är compatible endast om den deklarerar och verifieras mot samtliga required capabilities och kan producera exakt canonical outputs/events/checkpoints utan semantisk omtolkning. Byte av adapter eller engine mellan runs är tillåtet. Byte under en run kräver nytt checkpoint, provenance, compatibility validation och vid relevant outputpåverkan nytt approval.
