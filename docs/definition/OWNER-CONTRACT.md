Title: Owner Contract
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar systemägarrollen, exklusiva ägarbeslut och regler för delegation, återkallande, stopp och cancellation.
Depends on: None
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Owner Contract

## 1. Normativ ställning

Detta dokument är kanonisk källa för rollen `SYSTEM_OWNER` och för vad som utgör ett explicit ägarbeslut. Termer som rör systemgränser definieras i [SYSTEM-BOUNDARIES.md](SYSTEM-BOUNDARIES.md), medan authority-typer, scopes och gates definieras i [AUTHORITY-MODEL.md](AUTHORITY-MODEL.md).

Dokumentets `DRAFT` och `PROPOSED — NOT ACTIVE` innebär att innehållet inte ger någon motor, adapter, modul eller användargränssnitt aktiv authority.

## 2. Systemägaren

`SYSTEM_OWNER` är den människa som ytterst äger systemets semantik, authority, policy, riskacceptans och aktivering. För detta definition packet är `owner-id` bundet till Kim Salvesen.

Ägaren MÅSTE kunna identifieras på ett verifierbart sätt i varje beslut som skapar, begränsar, delegerar, upphäver eller använder authority. En exekveringsmotor FÅR INTE anta rollen `SYSTEM_OWNER`.

### 2.1 Bootstrap av verifierbar owner identity

Innan `DEFINITION_PACK_APPROVED` över huvud taget kan vara ett giltigt beslut MÅSTE `OOD-001` i [ACCEPTANCE-AND-EVALUATION.md](ACCEPTANCE-AND-EVALUATION.md) vara explicit löst av owner. Lösningen MÅSTE ange en pre-runtime bootstrap mechanism som kan skapa ett immutable decision proof som binder:

- verifierad owner identity;
- packetets exakta commit och content hash;
- exakt decision type och decision value;
- decision timestamp;
- exakt scope;
- full provenance för identity verification och decision capture.

Detta packet väljer inte autentiserings-, identity assurance- eller signeringsteknik. Det valet förblir `OPEN_OWNER_DECISION: OOD-001`. Commit, kontoetikett, fri text eller en UI-session utan den beslutade bootstrap-mekanismen räcker inte. Före lösningen FÅR inget record hävda ett giltigt `DEFINITION_PACK_APPROVED`; därmed kan inte heller `RUNTIME_IMPLEMENTATION_ALLOWED` vara giltigt.

## 3. Beslut som endast ägaren får fatta

Endast `SYSTEM_OWNER` FÅR:

1. sätta `DEFINITION_PACK_APPROVED`;
2. sätta `RUNTIME_IMPLEMENTATION_ALLOWED` efter godkänd go/no-go-gate;
3. aktivera, ändra eller avaktivera global policy och standard;
4. skapa eller återkalla delegation;
5. acceptera en risk som ligger utanför redan aktiverad policy;
6. godkänna authority-höjande memory transitions;
7. godkänna ett förståelsekontrakt för egen körning eller uttryckligen delegera den beslutstypen;
8. godkänna externa irreversibla eller högriskklassade sidoeffekter;
9. ändra det centrala skill-kontraktets semantik, gates eller verifieringskrav genom en ny normerande version;
10. besluta att ett bindande dokument supersedes ett tidigare dokument;
11. besluta om systemomfattande stopp eller återstart efter stopp;
12. godkänna ett nytt `work-area-id`.

En delegation kan ge en namngiven person rätt att fatta vissa beslut, men delegationens existens, scope och giltighet är alltid ett ägarbeslut.

## 4. Explicit beslut

Ett beslut är explicit endast om samtliga följande fält finns och kan registreras i ett `authority record`:

```yaml
decision-id: dec-<unique>
decision-type: <canonical decision type>
decision-value: APPROVE | REQUEST_CHANGE | REJECT | REVOKE | STOP | CANCEL | SUPERSEDE
decided-by: <verified owner-id or delegate-id>
authority-source-id: <owner identity or delegation-id>
scope-type: single_action | run | project | work_area | global
scope-id: <bound identifier>
subject-id: <exact proposal, revision, policy, or action>
subject-version: <immutable version or hash>
valid-from: <timestamp>
valid-until: <timestamp or null>
recorded-at: <timestamp>
consequence-acknowledgement-id: <required for high risk, otherwise null>
reason: <owner-supplied or owner-confirmed rationale>
```

Beslutet MÅSTE vara en bekräftande handling riktad mot ett exakt objekt och en exakt version. En UI-knapp KAN registrera handlingen men skapar inte authority; authority härleds från verifierad beslutsfattare och en giltig authority-kedja enligt [AUTHORITY-MODEL.md](AUTHORITY-MODEL.md).

För `APPROVE`, `REQUEST_CHANGE`, `REJECT`, `REVOKE`, `STOP`, `CANCEL` och `SUPERSEDE` FÅR systemet inte tolka fri text tvetydigt. Om beslutets objekt, scope eller konsekvens är oklart SKA utfallet vara inget beslut och `default-deny`.

### 4.1 Deterministisk decision semantics i approval-UI

Följande etiketter MÅSTE bindas till exakt decision value och får inte omtolkas:

| UI-val | Decision value | Kanonisk följd |
|---|---|---|
| `Godkänn` | `APPROVE` | Godkänner endast exakt visad immutable revision; kan skapa avgränsad execution authority efter alla guards |
| `Ändra` | `REQUEST_CHANGE` | Skapar ingen authority; registrerar ett change request mot exakt revision, kräver en ny immutable revision, invalidates tidigare relevant approval och återför run till `UNDERSTANDING` |
| `Avvisa` | `REJECT` | Avvisar exakt proposal/revision, skapar ingen authority och följer den deterministiska reject-path som definieras i [RUN-LIFECYCLE.md](RUN-LIFECYCLE.md); betyder aldrig `REQUEST_CHANGE` |
| `Avbryt` | `CANCEL` | Begär safe cancellation av aktuell run; skapar ingen execution authority |

`REQUEST_CHANGE` är inte ett approval och inte ett reject. Change instructions eller annan human input som används av nästa revision MÅSTE registreras med immutable provenance; fri conversation history får inte vara enda källa.

## 5. Vad som inte är ett beslut

Följande räknas aldrig ensamt som ett explicit beslut:

- tystnad, frånvaro eller uteblivet svar;
- tidigare beteende eller antagen preferens;
- AI-genererad text, sammanfattning, rekommendation eller självvärdering;
- en observation, claim, assumption eller learning candidate;
- ett klick från en oidentifierad eller obehörig aktör;
- ett godkännande av en annan revision än den som ska exekveras;
- en generell formulering som inte binder scope, objekt och version;
- ett automatiskt timeout-utfall;
- ett beslut föreslaget av det UI, den adapter eller den motor som ska verkställa det.

## 6. Narrowest scope by default

All authority SKA som standard begränsas till minsta scope, kortaste giltighetstid och minsta capabilities som krävs för den uttryckliga handlingen.

Om ett beslut kan tolkas som både `single_action` och `run` MÅSTE `single_action` användas. Om det kan tolkas som både `run` och `project` MÅSTE `run` användas. Utvidgning till `work_area` eller `global` kräver att ägaren uttryckligen väljer detta och får konsekvensinformation före beslutet.

Authority FÅR INTE utvidgas genom arv, bekvämlighet, upprepning eller motorinferens.

## 7. Delegation

En giltig delegation MÅSTE innehålla:

- `delegation-id`;
- verifierad `delegate-id`;
- tillåtna `decision-types`;
- tillåtet scope och exakta scope-id:n;
- uttryckligen förbjudna handlingar;
- capability- och riskgränser;
- start- och sluttid;
- source owner decision;
- delegationsversion;
- återkallningsvillkor.

Delegation FÅR INTE vara implicit, självutfärdad, vidaredelegerad eller bredare än ägarbeslutet. En delegat FÅR INTE delegera vidare om inte ägaren har skapat en separat uttrycklig delegation för just den rätten.

Följande är icke-delegerbara i v0.1:

- `GATE_DEFINITION_PACK_APPROVAL`;
- `GATE_RUNTIME_IMPLEMENTATION`;
- ändring av global authority hierarchy;
- ändring av vem som är `SYSTEM_OWNER`;
- skapande av en rätt att vidaredelegera;
- aktivering av nya globala policyer eller standards.

## 8. Begränsning, giltighet och versionering

Varje delegation och beslut MÅSTE ha en immutable version. En ändring skapar en ny version med ny provenance; en registrerad version FÅR INTE muteras.

Authority är giltig endast när:

1. `valid-from` har inträffat;
2. `valid-until` saknas eller inte har passerat;
3. objektets version fortfarande matchar;
4. scope fortfarande matchar handlingen;
5. authority-källan inte har återkallats, löpt ut eller superseded;
6. inga striktare aktiva constraints blockerar handlingen.

Frånvaro av sluttid betyder inte obegränsad scope. Systemet BÖR kräva sluttid för delegation och för högriskbeslut.

## 9. Superseding och revocation

`SUPERSEDE` ersätter ett tidigare beslut framåt i tiden med ett nytt explicit beslut. Det tidigare recordet SKA bevaras som historik och länkas via `supersedes-id` och `superseded-by-id`.

`REVOKE` avslutar framtida giltighet utan att radera historik eller retroaktivt ogiltigförklara korrekt utförda handlingar. Revocation MÅSTE få omedelbar verkan för ännu inte påbörjade handlingar och MÅSTE kontrolleras på nytt före högrisksteg.

En motor, adapter, verifierare eller UI FÅR föreslå superseding eller revocation men FÅR INTE genomföra den authority-höjande eller authority-ändrande övergången.

## 10. Stop och cancellation

`STOP` är ett authority-beslut som hindrar nya steg inom angivet scope. `CANCEL` avslutar en angiven run eller single action enligt run-state-maskinen i [RUN-LIFECYCLE.md](RUN-LIFECYCLE.md).

- Ett giltigt `STOP` MÅSTE kontrolleras före varje nytt exekveringssteg.
- Pågående verktygsoperationer SKA avbrytas säkert när detta är tekniskt möjligt.
- Om omedelbart avbrott skulle öka skadan MÅSTE systemet gå till säkert stopp, registrera avvikelsen och inte påbörja nytt arbete.
- Cancellation FÅR INTE radera events, evidence, checkpoints eller receipts.
- Återstart efter `STOP` kräver ett nytt explicit ägarbeslut med minst samma scope-precision som stoppbeslutet.

## 11. Konsekvensinformation före högriskbeslut

Före ett högriskbeslut MÅSTE ägaren få ett fryst `consequence statement` som minst anger:

- exakt föreslagen handling och scope;
- berörda system, projekt och data;
- reversibilitet och föreslagen rollback;
- identifierade skadeutfall och osäkerheter;
- kostnad, tidsgräns och resursgräns när tillgängligt;
- vilka approvals och verifieringar som redan finns eller saknas;
- vad `APPROVE`, `REJECT`, `STOP` och uteblivet beslut innebär.

Konsekvensinformationen MÅSTE bindas med hash eller immutable version till beslutet. Om relevant innehåll ändras är tidigare approval ogiltig och ett nytt explicit beslut krävs.

## 12. Ägarens granskningsstatusar

`DEFINITION_PACK_V0_2_READY_FOR_OWNER_REVIEW` betyder endast att packet draft 0.2.0 är sammanställt för granskning. Statusen aktiverar ingenting.

`DEFINITION_PACK_APPROVED` och `RUNTIME_IMPLEMENTATION_ALLOWED` FÅR endast sättas av `SYSTEM_OWNER` genom separata explicita beslut. `DEFINITION_PACK_APPROVED` kräver dessutom att `OOD-001` är löst och att det resulterande decision proof binder verified owner identity, exakt packet commit/hash, exakt beslut, timestamp, scope och provenance enligt avsnitt 2.1. De FÅR INTE härledas från commit, merge, tystnad, testresultat eller denna text.
