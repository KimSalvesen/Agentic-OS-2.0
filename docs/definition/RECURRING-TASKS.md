Title: Recurring Tasks
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar record, mognadsflöde och approval- och verification-krav för återkommande arbetskandidater.
Depends on: AUTHORITY-MODEL.md; WORK-AREAS.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Recurring Tasks

## 1. Syfte

Ett `recurring task` beskriver ett observerat eller godkänt återkommande arbetsbehov. Det är inte en active skill, automation, schedule eller authority. En frekvens är beskrivande och FÅR INTE starta arbete automatiskt.

## 2. Kanoniskt task record

Varje recurring-task record MÅSTE innehålla:

```yaml
task-id: rt-<stable-unique-id>
work-area-id: <canonical work-area-id>
trigger:
  type: event | calendar_pattern | owner_request | observed_condition
  description: <non-executable trigger description>
frequency: <expected cadence or AD_HOC_REPEATED>
required-inputs: [<named input contract>]
expected-outputs: [<named output contract>]
owner: <accountable human role or owner-id>
risk-class: LOW | STANDARD | HIGH | CRITICAL
candidate-skill: <skill-id or null>
automation-eligibility: NOT_ELIGIBLE | REVIEW_REQUIRED | ELIGIBLE_IN_PRINCIPLE
approval-requirements: [<decision type or gate id>]
verification-requirements: [<frozen criteria or verification level>]
maturity-status: OBSERVED | CANDIDATE | APPROVED | SKILL_CANDIDATE | REJECTED | SUPERSEDED
provenance: [<source record ids>]
version: <immutable version>
```

`owner` betyder ansvarig människa för task-definitionen, inte att tasken har owner authority. `automation-eligibility: ELIGIBLE_IN_PRINCIPLE` är endast ett analysresultat; automation kräver ett separat framtida skill-kontrakt, policy, runtime approval och implementation.

## 3. Mognadsflöde

Det kanoniska flödet är:

```text
OBSERVATION
→ RECURRING_TASK_CANDIDATE
→ APPROVED_RECURRING_TASK
→ SKILL_CANDIDATE
```

Stegen är separata records och reviews, inte en automatisk state machine.

### 3.1 `OBSERVATION`

En typed observation enligt [MEMORY-MODEL.md](MEMORY-MODEL.md) kan indikera repetition. Observationen MÅSTE ha provenance och scope och skapar varken task, approval eller skill.

### 3.2 `RECURRING_TASK_CANDIDATE`

En candidate sammanställer minst två verifierbara occurrences eller en uttrycklig owner-request, task-fälten ovan, variationsanalys, riskindikatorer och föreslagen verification. AI FÅR skapa candidate-förslaget.

Candidate-review MÅSTE bedöma:

- om repetitionen är verklig och tillräckligt stabil;
- om inputs och outputs kan kontrakteras;
- om varje trigger kan observeras utan att exekvera;
- om risken förändras mellan occurrences;
- om uppgiften är lämplig för en skill eller bör förbli mänsklig/ad hoc;
- om automation skulle skapa authority eller oönskade externa effekter.

### 3.3 `APPROVED_RECURRING_TASK`

Detta record FÅR endast skapas efter explicit `APPROVAL_DECISION` av `SYSTEM_OWNER` eller särskilt delegerad work-area-ansvarig. Approval MÅSTE binda candidate-id, version, scope och riskklass.

Approved betyder endast att taskmönstret erkänns som legitimt och återkommande. Det betyder inte att tasken får köras, schemaläggas eller automatiseras.

### 3.4 `SKILL_CANDIDATE`

Ett skill candidate är ett separat designförslag som refererar det godkända task-recordet. Det MÅSTE fortfarande genomgå hela skill-definitionens review, versionering, riskklassning, authority requirements, approval gates och acceptance enligt [SKILL-CONTRACT.md](SKILL-CONTRACT.md).

I avsedd v0.1-runtime FÅR inga nya skill candidates aktiveras; `project.bootstrap.v1` är den enda avsedda active skillen och förblir `PROPOSED — NOT ACTIVE` i detta draft.

## 4. Förbjuden automatisk upphöjning

Ingen komponent, engine, adapter, module, UI eller process FÅR automatiskt:

- tolka upprepade observations som ett godkänt recurring task;
- flytta `CANDIDATE` till `APPROVED`;
- flytta `APPROVED` till `SKILL_CANDIDATE` utan separat review-record;
- lägga ett skill candidate i `Skill Registry` som active;
- ändra `automation-eligibility` till körbar automation;
- skapa schedule eller runtime execution.

Varje steg MÅSTE ha ny provenance och referera föregående record. Avslag, expiration och superseding SKA bevaras.

## 5. Approval requirements per risk class

| Risk class | Task-pattern approval | Skill-design approval | Execution implication |
|---|---|---|---|
| `LOW` | Explicit scoped approval | Separat skill review | Ingen automatisk execution |
| `STANDARD` | Explicit scoped approval och verifierad processstabilitet | Separat skill review och independence requirement | Understanding approval per run |
| `HIGH` | Owner approval med consequence statement | High-risk design review | `GATE_HIGH_RISK_EXECUTION` per definierat scope |
| `CRITICAL` | Endast owner; default är reject | Separat owner policy decision | Ingen eligibility utan framtida explicit policy |

## 6. Verification requirements

Före `APPROVED_RECURRING_TASK` MÅSTE verifieraren kontrollera occurrence evidence, input/output-stabilitet, riskklass och att tasken inte döljer authority-beslut. Före `SKILL_CANDIDATE` MÅSTE review dessutom kontrollera att uppgiften kan uttryckas motoroberoende och med mätbara acceptance criteria.

Verification output ska vara `PASS`, `FAIL` eller `INCONCLUSIVE`. Endast `PASS` möjliggör ett senare explicit approval; det skapar inte approval.

## 7. Ändring, superseding och retention

En ändring av trigger, frequency, inputs, outputs, risk class, approval eller verification skapar ny immutable version. Tidigare approval blir `INVALIDATED` om relevant innehåll ändras.

Rejected och superseded records MÅSTE behållas enligt gällande retention policy för att förhindra att samma förslag återkommer utan tidigare evidence. Ingen retentionregel ger recordet authority.
