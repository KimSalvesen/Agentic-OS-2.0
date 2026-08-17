Title: Memory Model
Status: DRAFT
Version: 0.1.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar typed persistent records, provenance, statusmaskiner, retention och authority-gated memory elevation.
Depends on: SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md; RECURRING-TASKS.md
Supersedes: None
Last updated: 2026-08-17

# Memory Model

## 1. Grundskillnader

Följande begrepp FÅR INTE sammanblandas:

- `information` är innehåll som finns tillgängligt i en run eller källa utan att dess sanningshalt eller beständighet är fastställd;
- `claim` är ett påstående som kan vara sant eller falskt och kräver validation och evidence;
- `memory` är ett beständigt typed record med provenance, scope, status och retention;
- `evidence` är identifierbart underlag som stödjer eller motsäger ett claim eller verification-resultat;
- `authority` är rätten att fatta ett bestämt beslut enligt [AUTHORITY-MODEL.md](AUTHORITY-MODEL.md).

Memory är inte evidence enbart för att det är lagrat. Evidence är inte authority enbart för att det är starkt. Authority är inte fact enbart för att ett beslut är giltigt. Ett record FÅR inte samtidigt behandlas som evidence och authority utan explicit typ, separata relationer och giltig gate.

## 2. Gemensamt record envelope

Varje persistent record i den logiska minnesmodellen MÅSTE ha:

```yaml
record-id: mem-<unique>
record-type: <canonical record type>
record-version: <immutable version>
status: <type-specific status>
content: <typed payload>
scope-type: run | project | work_area | global
scope-id: <exact scope id>
source:
  source-type: owner | engine | adapter | tool | external | system
  source-id: <identity>
  source-version: <version when available>
provenance:
  created-at: <timestamp>
  created-by: <actor or system component>
  run-id: <run-id or null>
  intent-id: <intent-id or null>
  derived-from: [<record/evidence ids>]
confidence: <0.0..1.0 or NOT_APPLICABLE>
validation:
  method: <method or NOT_VALIDATED>
  result: PASS | FAIL | INCONCLUSIVE | NOT_RUN
  validator-id: <identity or null>
  validated-at: <timestamp or null>
authority-reference: <decision/gate id or null>
valid-from: <timestamp>
expires-at: <timestamp or null>
retention-class: TRANSIENT | RUN | PROJECT | GOVERNED | LEGAL_HOLD
supersedes-id: <record-id or null>
content-hash: <hash>
```

`confidence` uttrycker källans eller bedömningens osäkerhet och FÅR INTE användas som authority. `confidence: 1.0` gör inte ett claim till `PROJECT_FACT`.

## 3. Tio kanoniska record types

| `record-type` | Betydelse | Primärt system of record |
|---|---|---|
| `OBSERVATION` | Tids- och källbunden iakttagelse utan automatisk generalisering | `Memory Store` |
| `ASSUMPTION` | Uttalat, ännu inte verifierat antagande som arbete tillfälligt kan villkoras på | `Memory Store` |
| `CLAIM` | Påstående som kräver validation och evidence | `Memory Store` |
| `OWNER_DECISION` | Spegling av verifierat explicit owner/delegate decision; authority ligger i refererat authority record | `Memory Store` + `Approval Store` reference |
| `PROJECT_FACT` | Gated, scoped och validerat fact för ett identifierat project | `Memory Store` |
| `STANDARD` | Gated, versionerad och styrande norm inom angivet scope | `Memory Store` + source definition reference |
| `LEARNING_CANDIDATE` | Föreslagen generalisering som ännu inte är godkänd learning | `Memory Store` |
| `APPROVED_LEARNING` | Gated och scopebunden learning med explicit approval | `Memory Store` |
| `RUN_EVENT` | Append-only event enligt den kanoniska eventtaxonomin | `Event Ledger` |
| `VERIFICATION_RECEIPT` | Immutable normaliserat verifieringskvitto | `Receipt Store` |

`RUN_EVENT` och `VERIFICATION_RECEIPT` ingår i den logiska recordtaxonomin men lagras i sina dedikerade stores. De FÅR inte dupliceras som ändringsbara sammanfattningar i `Memory Store`.

`POLICY` är inte en elfte memory type. Policy är en separat, versionslåst core-definition som aktiveras genom `GATE_POLICY_ACTIVATION`. En engine-output FÅR aldrig automatiskt bli policy.

## 4. Typvisa statusmaskiner

### 4.1 Evidentiary och epistemiska records

| Type | Tillåtna statusar | Tillåtna övergångar |
|---|---|---|
| `OBSERVATION` | `RECORDED`, `VALIDATED`, `DISPUTED`, `EXPIRED`, `SUPERSEDED`, `TOMBSTONED` | `RECORDED → VALIDATED/DISPUTED/EXPIRED/SUPERSEDED/TOMBSTONED`; `VALIDATED/DISPUTED → SUPERSEDED/EXPIRED/TOMBSTONED` |
| `ASSUMPTION` | `ACTIVE`, `CONFIRMED`, `REFUTED`, `EXPIRED`, `SUPERSEDED`, `TOMBSTONED` | `ACTIVE → CONFIRMED/REFUTED/EXPIRED/SUPERSEDED/TOMBSTONED`; terminal knowledge outcomes kan endast superseded eller tombstoned |
| `CLAIM` | `ASSERTED`, `SUPPORTED`, `REFUTED`, `INCONCLUSIVE`, `EXPIRED`, `SUPERSEDED`, `TOMBSTONED` | `ASSERTED → SUPPORTED/REFUTED/INCONCLUSIVE/EXPIRED/SUPERSEDED/TOMBSTONED`; evidenceförändring skapar ny version eller `SUPERSEDED` |
| `LEARNING_CANDIDATE` | `PROPOSED`, `VALIDATED`, `REJECTED`, `EXPIRED`, `SUPERSEDED`, `TOMBSTONED` | `PROPOSED → VALIDATED/REJECTED/EXPIRED/SUPERSEDED/TOMBSTONED`; `VALIDATED → REJECTED/EXPIRED/SUPERSEDED/TOMBSTONED` |

`CONFIRMED` assumption eller `SUPPORTED` claim blir inte automatiskt `PROJECT_FACT`; promotion skapar ett nytt gated record och bevarar källrelationen.

### 4.2 Authority-relaterade records

| Type | Tillåtna statusar | Skapande och övergångar |
|---|---|---|
| `OWNER_DECISION` | `ACTIVE`, `EXPIRED`, `REVOKED`, `SUPERSEDED`, `TOMBSTONED_REDACTED` | Skapas endast som `ACTIVE` från verifierat explicit decision; `ACTIVE → EXPIRED/REVOKED/SUPERSEDED`; payload raderas endast som redaction medan auditstub bevaras |
| `PROJECT_FACT` | `ACTIVE`, `DISPUTED`, `EXPIRED`, `SUPERSEDED`, `TOMBSTONED` | Skapas endast som `ACTIVE` efter `GATE_MEMORY_ELEVATION`; `ACTIVE → DISPUTED/EXPIRED/SUPERSEDED/TOMBSTONED` |
| `STANDARD` | `ACTIVE`, `DEPRECATED`, `REVOKED`, `SUPERSEDED`, `TOMBSTONED_REDACTED` | Skapas endast som `ACTIVE` efter giltigt `GATE_POLICY_ACTIVATION` och `GATE_MEMORY_ELEVATION`; ändring skapar ny version |
| `APPROVED_LEARNING` | `ACTIVE`, `DISPUTED`, `REVOKED`, `EXPIRED`, `SUPERSEDED`, `TOMBSTONED` | Skapas endast som `ACTIVE` från `LEARNING_CANDIDATE` efter `GATE_MEMORY_ELEVATION` |

Status `ACTIVE` betyder inte obegränsad global sanning. Scope, validity och constraints MÅSTE fortfarande matcha retrieval och användning.

### 4.3 Ledger- och receipt-records

- `RUN_EVENT` skapas endast i status `RECORDED` och är append-only. Korrigering sker med nytt event som refererar det tidigare; mutation och deletion är förbjudna utom lagkrävd payload-redaction med bevarad auditstub.
- `VERIFICATION_RECEIPT` skapas endast i status `ISSUED`, med `verification-result: PASS | FAIL | INCONCLUSIVE`. Ett nytt receipt FÅR supersede ett tidigare genom relation, men det tidigare receiptet muteras inte.

## 5. Authority-gated persistent memory

Persistent skrivning av `OBSERVATION`, `ASSUMPTION`, `CLAIM` och `LEARNING_CANDIDATE` FÅR ske enligt en aktiv, scopebunden write policy, eftersom typerna inte skapar authority. Utan sådan policy MÅSTE även skrivningen vänta på approval eller förbli run-local.

Skapande av `OWNER_DECISION`, `PROJECT_FACT`, `STANDARD` eller `APPROVED_LEARNING` kräver:

1. exact source record och immutable version;
2. tillräcklig provenance och evidence;
3. definierad validation med `PASS` när typen kräver sanningsprövning;
4. explicit scope och expiration/retention;
5. giltigt owner/delegate decision;
6. `GATE_MEMORY_ELEVATION: APPROVED`;
7. nytt record-id och relation till källrecordet.

För `STANDARD` krävs dessutom `GATE_POLICY_ACTIVATION: APPROVED`. Ett `OWNER_DECISION` skapas inte från AI-förslag utan från det verifierade beslutet och refererar dess authority record.

AI FÅR föreslå en statusövergång eller ett elevation proposal men FÅR INTE själv genomföra en authority-höjande övergång.

## 6. Tillåtna elevation paths

Följande är de enda authority-höjande paths som detta packet definierar:

| Source | Target | Obligatoriska gates/conditions |
|---|---|---|
| `CLAIM:SUPPORTED` | nytt `PROJECT_FACT:ACTIVE` | Validation `PASS` + `GATE_MEMORY_ELEVATION` |
| `OBSERVATION:VALIDATED` + supporting evidence | nytt `PROJECT_FACT:ACTIVE` | Validation `PASS` + `GATE_MEMORY_ELEVATION` |
| `LEARNING_CANDIDATE:VALIDATED` | nytt `APPROVED_LEARNING:ACTIVE` | `GATE_MEMORY_ELEVATION` |
| Godkänt standard proposal med source definition | nytt `STANDARD:ACTIVE` | `GATE_POLICY_ACTIVATION` + `GATE_MEMORY_ELEVATION` |
| Verifierat explicit authority decision | nytt `OWNER_DECISION:ACTIVE` | Valid authority chain + `GATE_MEMORY_ELEVATION` för persistent mirror |

Promotion muterar aldrig source recordets typ. Den skapar ett nytt record med egen provenance.

## 7. Förbjudna transitions

Följande transitions FÅR INTE ske:

- `OBSERVATION`, `ASSUMPTION`, `CLAIM` eller `LEARNING_CANDIDATE` direkt till `OWNER_DECISION`;
- AI-output direkt till `PROJECT_FACT`, `STANDARD`, `APPROVED_LEARNING` eller policy;
- `RUN_EVENT` eller `VERIFICATION_RECEIPT` till authority;
- `verification-result: PASS` direkt till owner approval;
- run-resultat direkt till `PROJECT_FACT`;
- confidence threshold direkt till authority-höjande status;
- record utan provenance till persistent memory;
- mutation av immutable content, type, source eller tidigare status;
- global retrieval av project-scoped record utan explicit tillåten scope;
- återaktivering av `REVOKED`, `EXPIRED` eller `SUPERSEDED` record; ny version krävs.

## 8. Provenance, source och validation

Provenance MÅSTE vara komplett nog att en verifierare kan återskapa varför recordet finns. Derived content MÅSTE länka alla materiella source records och evidence hashes.

Source identity och version MÅSTE registreras för engine, adapter, model, tool och external source när de finns. Okänd source MÅSTE märkas `UNKNOWN` och kan inte användas för authority elevation.

Validation MÅSTE vara separat från source self-report när recordet ska höjas till `PROJECT_FACT`, `STANDARD` eller `APPROVED_LEARNING`. `INCONCLUSIVE` blockerar elevation.

## 9. Scope, retrieval och användning

Retrieval MÅSTE filtrera på:

- caller capability;
- requested scope och project/work-area binding;
- record type och status;
- expiration och revocation;
- confidentiality och data classification;
- purpose limitation;
- aktuell policyversion.

Default retrieval inkluderar inte `REJECTED`, `REFUTED`, `EXPIRED`, `REVOKED`, `SUPERSEDED` eller tombstoned payload. Dessa KAN hämtas i audit-context när authority och behov finns.

En engine MÅSTE få record type, status, scope, confidence, source och relevant validation tillsammans med content. Context packaging FÅR INTE göra ett claim visuellt eller semantiskt likvärdigt med fact eller authority.

## 10. Expiration, superseding, retention och deletion

Expiration avslutar användning efter `expires-at` men raderar inte historik. Superseding bevarar båda records och binder relationerna.

Retention classes betyder:

- `TRANSIENT`: behålls endast så länge explicit run/policy kräver;
- `RUN`: behålls med run audit-period;
- `PROJECT`: behålls enligt project policy;
- `GOVERNED`: behålls enligt owner-aktiverad governance policy;
- `LEGAL_HOLD`: får inte raderas innan hold hävs av giltig authority.

Deletion MÅSTE vara policy- och authority-styrd. När full deletion kolliderar med auditkrav SKA payload redigeras eller kryptografiskt raderas och en minimal tombstone bevaras med record-id, type, timestamps, deletion authority och integritetsreferens. Event Ledger och Receipt Store FÅR inte tyst omskrivas.

## 11. Memory proposal från run

En run KAN avslutas utan persistent memory proposal. Om ett proposal skapas MÅSTE det vara separat från run-resultatet, ange source records, target type, scope, retention, validation och gate. Avslag påverkar inte ett redan verifierat run-resultat och MÅSTE registreras utan att target record skapas.
