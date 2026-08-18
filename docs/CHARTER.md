# KIM OS Autonomous Operation Charter

> **NON-NORMATIVE — PRODUCT DIRECTION ONLY**
>
> Denna charter beskriver målbild, prioritering och byggordning. Den skapar ingen
> authority, aktiverar ingen policy, inför inga run states eller contracts och
> öppnar eller ersätter ingen gate.

## Normerande gräns

`docs/definition/` är ensam normerande source of truth. Vid varje skillnad,
oklarhet eller framtida ändring gäller definition packet före denna charter.
Bindande semantik finns i:

- [Owner Contract](./definition/OWNER-CONTRACT.md) för explicita owner-beslut;
- [Authority Model](./definition/AUTHORITY-MODEL.md) för authority, scopes och gates;
- [Run Lifecycle](./definition/RUN-LIFECYCLE.md) för states, transitions, events,
  checkpoints och completion;
- [Skill Contract](./definition/SKILL-CONTRACT.md) för skill-semantik och
  `project.bootstrap.v1`;
- [Vertical Slice 001](./definition/VERTICAL-SLICE-001.md) för det nuvarande
  end-to-end-flödet;
- [Acceptance and Evaluation](./definition/ACCEPTANCE-AND-EVALUATION.md) för
  verification, acceptance och go/no-go;
- [System Boundaries](./definition/SYSTEM-BOUNDARIES.md) och
  [Work Areas](./definition/WORK-AREAS.md) för system- och domängränser.

Chartern återger därför inte de normerande besluten i detalj. I synnerhet får
den inte användas för att lätta en befintlig approval-, authority-, capability-,
checkpoint-, verification- eller safety-gate.

## Målbild

KIM OS ska ge ägaren ett naturligt förståelse- och godkännandeflöde och därefter
kunna slutföra vanligt tekniskt arbete utan en operatörsloop.

Huvudprincipen är låst:

> **Efter ett explicit GODKÄNN OCH KÖR ska KIM OS kunna arbeta autonomt inom
> godkänt scope tills Definition of Done är uppfylld eller en verklig
> owner-gate inträffar.**

Autonomi betyder här fortsatt arbete inom redan godkänt scope och redan giltiga
constraints. Det betyder aldrig rätt att utvidga scope, skapa authority, hoppa
över en gate eller omtolka tystnad som approval.

## Normal owner interaction

I den avsedda normalvägen, när arbetet ligger inom godkänt scope och ingen annan
normerande gate träffas, har ägaren två huvudsakliga interaction points:

1. **GODKÄNN OCH KÖR** före det autonoma arbetet.
2. **Resultattest/resultatacceptans** efter att runnen har nått målbildens
   `AWAITING_OWNER_RESULT_TEST`.

`GODKÄNN OCH KÖR` och `AWAITING_OWNER_RESULT_TEST` är charterbegrepp för önskad
UX och framtida utveckling. De lägger inte genom denna fil till eller byter namn
på någon kanonisk decision, gate eller state. Exakt semantik måste först
definieras i relevanta dokument under `docs/definition/`.

Vanligt tekniskt arbete inom scope ska inte kräva löpande owner approvals.
Owner-interaktion under autonomt arbete ska vara exception-driven: systemet
stannar eller frågar när en verklig normerande gate eller ett verkligt
scope-/riskundantag inträffar, inte för rutinmässiga interna steg.

## Autonom arbetsmodell

- En blockerad task ska inte stoppa oberoende tasks som fortfarande ligger inom
  godkänt scope och kan utföras säkert.
- Blockering ska vara lokal till den berörda tasken när beroenden och gates
  tillåter det; beroende arbete får vänta medan oberoende arbete fortsätter.
- AI-verifiering och den framtida signalen `AUTONOMOUS_WORK_COMPLETE` är teknisk
  evidence, inte owner acceptance.
- Definition of Done ska bedömas mot godkända och frysta kriterier; ownerns
  efterföljande resultattest/resultatacceptans är en separat mänsklig handling.
- Provenance, evidence och tidigare immutable records ska bevaras genom hela
  arbetet enligt definition packet.

`AUTONOMOUS_WORK_COMPLETE` är, liksom `AWAITING_OWNER_RESULT_TEST`, endast ett
målbildsbegrepp tills normerande definitioner uttryckligen inför motsvarande
semantik.

## Constraints och säkerhetsgränser

- Push, deploy, betalning, produktion, maskinrörelse och andra externa
  irreversibla sidoeffekter förblir **DENY** om de inte uttryckligen har
  förhandsgodkänts med den authority, scope och gate som definition packet
  kräver.
- Live CAD/CAM-skrivning behåller projektspecifika säkerhetsgates. Denna charter
  ger ingen generell write-, controller-transfer- eller machine-control-
  authority.
- Autonomt arbete får endast använda godkända capabilities, workspace-gränser,
  riskklassning, acceptance criteria och verifieringskrav.
- En framtida autonomy policy får begränsa arbete men aldrig skapa bredare
  authority än ett giltigt owner-beslut.
- Ett tekniskt fel, en ofullständig task eller otillräcklig evidence får inte
  döljas som completion.

## Non-goals

- Att ersätta eller ändra `docs/definition/` genom en roadmaptext.
- Att minska antalet normerande gates eller göra någon gate automatisk.
- Att implementera `project.execute.v1` i detta dokumentuppdrag.
- Att bygga ett Command Center i detta skede.
- Att behandla AI-verifiering eller `AUTONOMOUS_WORK_COMPLETE` som owner
  acceptance.
- Att göra den manuella kedjan **ChatGPT → användare → Codex/Grok** till
  slutproduktens arbetssätt. Den kedjan är endast ett bootstrap-arbetssätt.
- Att ge generell authority för push, deploy, betalning, produktion,
  maskinrörelse, live CAD/CAM-skrivning eller andra externa irreversibla
  sidoeffekter.

## Charter decisions

Följande är produktinriktningsbeslut, inte normerande `OWNER_DECISION`- eller
authority-records:

1. Normalflödet ska optimeras för ett förståelsekontrakt, ett explicit
   **GODKÄNN OCH KÖR**, autonomt arbete inom scope och en separat
   resultattest/resultatacceptans.
2. Löpande approvals för vanligt tekniskt arbete inom scope är ett UX- och
   arkitekturantimål.
3. Autonomi ska vara `UNTIL_DONE` i normalfallet och owner-interaktion
   `EXCEPTION_ONLY`, med alla normerande gates fortsatt intakta.
4. Task-nivå blockering ska göra fortsatt oberoende arbete möjligt.
5. Teknisk eller AI-baserad verifiering ska hållas skild från owner acceptance.
6. Den manuella relay-kedjan är bootstrap, inte slutprodukt.
7. Externa irreversibla sidoeffekter är default-deny utanför exakt
   förhandsgodkänt scope.
8. CAD/CAM- och maskinarbete behåller projektspecifika safety gates.

## Milestones

| Ordning | Milestone | Status |
|---:|---|---|
| 1 | Lås autonom ägarprincip. | **DONE — 2026-08-18** |
| 2 | Stabilisera `project.bootstrap.v1`. | **IN PROGRESS** |
| 3 | `project.execute.v1` + Autonomy Policy `UNTIL_DONE` / `EXCEPTION_ONLY`. | **NOT STARTED** |
| 4 | `AWAITING_OWNER_RESULT_TEST`. | **NOT STARTED** |
| 5 | Task-nivå blockering och fortsatt oberoende arbete. | **NOT STARTED** |

Milestone 1 betyder endast att denna non-normative ägarprincip har skrivits och
verifierats som charter. Den aktiverar ingen runtime-, authority- eller
policysemantik.

## Nästa bygguppdrag

Nästa bygguppdrag är fortfarande att stabilisera `project.bootstrap.v1` till ett
naturligt flöde med ett förståelsekontrakt och ett **GODKÄNN OCH KÖR** — utan
`DQ-004` eller operatörsloopar.
