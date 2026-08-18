Title: Authority Model
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar authority hierarchy, authority- och decision-typer, scopes, konflikter, gates och authority snapshots.
Depends on: OWNER-CONTRACT.md; SYSTEM-BOUNDARIES.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Authority Model

## 1. Grundregel

Authority är en verifierbar rätt att fatta en bestämd beslutstyp inom ett bestämt scope, en bestämd tid och mot en bestämd objektversion. Definitionen av explicit beslut och `SYSTEM_OWNER` finns i [OWNER-CONTRACT.md](OWNER-CONTRACT.md).

Om giltig authority inte kan bevisas MÅSTE systemet tillämpa `default-deny`. Observationer, claims, assumptions, modeller, historik, UI-state eller sannolik avsikt FÅR INTE ersätta authority.

## 2. Authority hierarchy

Hierarkin är enkelriktad och får inte bilda cirklar:

1. `OWNER_AUTHORITY` — yttersta authority hos verifierad `SYSTEM_OWNER`.
2. `DELEGATED_AUTHORITY` — smal, tids- och versionsbegränsad authority som skapats av ett explicit ägarbeslut.
3. `POLICY_AUTHORITY` — maskinellt tillämpbar constraint eller tillåtelse från en ägaraktiverad, versionslåst policy.
4. `RUN_APPROVAL_AUTHORITY` — engångsrätt att utföra godkända steg i en specifik run och kontraktsrevision, härledd från ett giltigt approval.

`RUN_APPROVAL_AUTHORITY` FÅR endast härledas inom gränserna för den authority som utfärdade approval. En lägre nivå FÅR aldrig skapa, utvidga eller återaktivera en högre nivå.

Policy kan begränsa ett beslut men FÅR INTE utvidga ägarens uttryckliga scope. Ett UI, en engine, adapter, verifierare, module, project eller store har ingen egen plats i authority hierarchy.

## 3. Authority record

Varje använd authority MÅSTE kunna spåras till ett immutable `authority record`:

```yaml
authority-id: auth-<unique>
authority-type: OWNER_AUTHORITY | DELEGATED_AUTHORITY | POLICY_AUTHORITY | RUN_APPROVAL_AUTHORITY
source-decision-id: <decision-id>
holder-id: <verified actor-id>
allowed-decision-types: [<decision-type>]
scope-type: single_action | run | project | work_area | global
scope-id: <exact id>
subject-version-constraint: <version, hash, or null>
valid-from: <timestamp>
valid-until: <timestamp or null>
constraints: [<constraint>]
status: ACTIVE | EXPIRED | REVOKED | SUPERSEDED
record-version: <immutable version>
provenance: <source chain>
```

Ett record med status annan än `ACTIVE` ger ingen authority. Lagring av recordet är inte i sig bevis på att källkedjan är giltig.

## 4. Decision types

| `decision-type` | Betydelse | Minsta authority |
|---|---|---|
| `OWNER_DECISION` | Ägarens bindande val i en definierad fråga | `OWNER_AUTHORITY` |
| `APPROVAL_DECISION` | `APPROVE`, `REQUEST_CHANGE` eller `REJECT` av exakt proposal/revision/action; endast `APPROVE` kan öppna en gate | Giltig owner eller uttryckligen delegerad authority |
| `DELEGATION_DECISION` | Skapa eller begränsa delegation | `OWNER_AUTHORITY` |
| `REVOCATION_DECISION` | Återkalla authority, delegation, approval eller policy | Samma eller högre authority än källan |
| `CANCELLATION_DECISION` | Stoppa en run eller single action | Authority som omfattar berört scope |
| `POLICY_DECISION` | Aktivera, ändra eller avaktivera policy/standard | `OWNER_AUTHORITY` |
| `STATUS_DECISION` | Sätta en ägarreserverad gransknings- eller release-status | `OWNER_AUTHORITY` |
| `MEMORY_DECISION` | Godkänna eller avvisa authority-höjande persistent memory | Giltig owner eller specifikt delegerad authority |

Att registrera ett tekniskt resultat, event eller receipt är inte en decision type och skapar inte authority.

## 5. Valid decision scopes

Scopes ordnas från smalast till bredast:

1. `single_action` — exakt en identifierad handling mot ett bestämt objekt och version;
2. `run` — en identifierad run och dess godkända contract revision;
3. `project` — ett identifierat konsumentprojekt;
4. `work_area` — ett godkänt `work-area-id`;
5. `global` — hela KIM / CADCAM Agentic OS.

`narrowest-scope-by-default` gäller enligt [OWNER-CONTRACT.md](OWNER-CONTRACT.md). En bredare scope inkluderar inte automatiskt alla smalare beslutstyper. Både scope och `allowed-decision-types` MÅSTE matcha.

## 6. Tids- och versionsbegränsning

Authority MÅSTE valideras vid beslutet och omedelbart före verkställighet. För högrisksteg MÅSTE den valideras på nytt även efter checkpoint eller vänteläge.

Approval binds till:

- proposal eller contract revision;
- exakt immutable version eller hash;
- run-id när scope är `run`;
- authority snapshot;
- giltighetstid;
- definierade capabilities och riskklass.

En relevant versionsändring ogiltigförklarar tidigare approval. En tidsbegränsning FÅR aldrig förlängas automatiskt.

## 7. Konflikter och constraints

Vid konflikt används följande ordning:

1. giltigt `STOP` eller revocation blockerar fortsatt handling;
2. striktare aktiv constraint vinner över en tillåtelse;
3. `OWNER_AUTHORITY` vinner över motsägande delegation inom samma objekt och tid;
4. mer specifik scope vinner när authority-nivå och beslutskälla i övrigt är likvärdiga;
5. en senare explicit `SUPERSEDE` vinner över den recordversion som uttryckligen ersätts;
6. om konflikten inte kan lösas deterministiskt gäller `default-deny` och run blir `BLOCKED`.

Senaste timestamp ensam FÅR INTE upphäva högre eller mer specifik authority. En engine FÅR inte lösa authority-konflikter genom sannolikhetsbedömning.

## 8. Superseding och revocation

Superseding MÅSTE skapa ett nytt record, bevara det gamla och registrera explicit relation. Revocation MÅSTE avsluta framtida giltighet och bevara historik. Båda kräver en giltig decision type och får aldrig genomföras av en adapter eller engine.

När authority som ingår i en aktiv runs snapshot återkallas MÅSTE:

1. ett event registreras;
2. nya exekveringssteg stoppas;
3. run gå till `BLOCKED` eller `CANCELLED` enligt [RUN-LIFECYCLE.md](RUN-LIFECYCLE.md);
4. återupptagning kräva ett nytt verifierat snapshot och, när relevant, nytt approval.

## 9. Owner approval gates

Följande åtta gates är kanoniska för detta packet:

| `approval-gate-id` | Skyddar | Godkännare | Automatisk approval |
|---|---|---|---|
| `GATE_DEFINITION_PACK_APPROVAL` | Aktivering av sammanhängande definition packet; kräver löst `OOD-001` och bootstrap-verifierat decision proof bundet till exakt commit/hash | Endast `SYSTEM_OWNER` | Förbjuden |
| `GATE_RUNTIME_IMPLEMENTATION` | Tillstånd att börja skapa runtimekod | Endast `SYSTEM_OWNER` | Förbjuden |
| `GATE_UNDERSTANDING_APPROVAL` | Execution av en exakt contract revision | Owner eller explicit run-delegat | Förbjuden |
| `GATE_HIGH_RISK_EXECUTION` | Högrisk- eller irreversibelt steg | Owner eller uttryckligen godkänd högriskdelegat | Förbjuden |
| `GATE_MEMORY_ELEVATION` | Persistent authority-höjande memory transition | Owner eller explicit memory-delegat | Förbjuden |
| `GATE_DELEGATION_GRANT` | Skapande eller utvidgning av delegation | Endast `SYSTEM_OWNER` | Förbjuden |
| `GATE_POLICY_ACTIVATION` | Aktivering/ändring av policy eller standard | Endast `SYSTEM_OWNER` | Förbjuden |
| `GATE_EXTERNAL_SIDE_EFFECT` | Extern sidoeffekt utanför förgodkänd reversibel policy | Owner eller explicit action-delegat | Förbjuden |

Ett gate-resultat är `APPROVED`, `REJECTED`, `EXPIRED`, `REVOKED` eller `INVALIDATED`. Endast `APPROVED` med giltig authority och exakt versionsmatchning öppnar gaten.

`REQUEST_CHANGE` är aldrig ett gate-resultat och öppnar ingen gate. Det är ett explicit beslut att en exakt revision ska ersättas av en ny immutable revision. Ett reversible default, en engine-output eller frånvaro av svar FÅR aldrig skapa ett gate-resultat eller någon authority.

## 10. Operationer som aldrig får auto-godkännas

Följande operationer FÅR aldrig auto-godkännas:

- någon av de åtta gates ovan;
- skapande, utvidgning eller återaktivering av authority;
- byte från AI-genererad information till `OWNER_DECISION`, `PROJECT_FACT`, `STANDARD`, `POLICY` eller `APPROVED_LEARNING`;
- mutation av en godkänd contract revision;
- irreversible destructive action eller accepterande av oavgränsad kostnad;
- kringgående av verification eller ändring av frysta acceptance criteria efter execution;
- upphöjning av ett run-resultat till beständigt styrande memory;
- ägarreserverade statusar.

## 11. Authority snapshot

Varje run MÅSTE få ett immutable `authority snapshot` före `APPROVED`, vid varje verifierat checkpoint och före resume. Snapshotet MÅSTE minst binda:

```yaml
authority-snapshot-id: as-<unique>
run-id: <run-id>
intent-id: <intent-id>
contract-revision-id: <revision-id>
captured-at: <timestamp>
owner-identity-version: <version>
active-authority-record-ids: [<authority-id>]
active-approval-ids: [<approval-id>]
active-policy-versions: [<policy-id@version>]
revocation-cursor: <event cursor>
scope-constraints: [<constraint>]
snapshot-hash: <content hash>
```

Snapshotet beskriver vad som var verifierat vid tidpunkten men fryser inte authority mot framtida revocation. Resume MÅSTE kontrollera snapshotet mot senare revocation, expiration, policyversion och objektversion.

## 12. Motoroutput och authority

Claude, Codex, Grok och varje framtida engine FÅR rapportera:

- `OBSERVATION`;
- `ASSUMPTION`;
- `CLAIM`;
- förslag och rekommendationer;
- resultatartefakter;
- verification data.

Ingen sådan output skapar authority. Engine-output FÅR föreslå en decision eller statusövergång, men endast en giltig authority-gate får verkställa en authority-höjande övergång. Ett verifieringsresultat `PASS` bevisar acceptanskriterier; det ersätter inte owner approval.
