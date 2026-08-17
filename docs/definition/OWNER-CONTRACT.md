Title: Owner Contract
Status: DRAFT
Version: 0.1.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar systemägarrollen, exklusiva ägarbeslut och regler för delegation, återkallande, stopp och cancellation.
Depends on: None
Supersedes: None
Last updated: 2026-08-17

# Owner Contract

## 1. Normativ ställning

Detta dokument är kanonisk källa för rollen `SYSTEM_OWNER` och för vad som utgör ett explicit ägarbeslut. Termer som rör systemgränser definieras i [SYSTEM-BOUNDARIES.md](SYSTEM-BOUNDARIES.md), medan authority-typer, scopes och gates definieras i [AUTHORITY-MODEL.md](AUTHORITY-MODEL.md).

Dokumentets `DRAFT` och `PROPOSED — NOT ACTIVE` innebär att innehållet inte ger någon motor, adapter, modul eller användargränssnitt aktiv authority.

## 2. Systemägaren

`SYSTEM_OWNER` är den människa som ytterst äger systemets semantik, authority, policy, riskacceptans och aktivering. För detta definition packet är `owner-id` bundet till Kim Salvesen.

Ägaren MÅSTE kunna identifieras på ett verifierbart sätt i varje beslut som skapar, begränsar, delegerar, upphäver eller använder authority. En exekveringsmotor FÅR INTE anta rollen `SYSTEM_OWNER`.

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
decision-value: APPROVE | REJECT | REVOKE | STOP | CANCEL | SUPERSEDE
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

För `APPROVE`, `REVOKE`, `STOP`, `CANCEL` och `SUPERSEDE` FÅR systemet inte tolka fri text tvetydigt. Om beslutets objekt, scope eller konsekvens är oklart SKA utfallet vara inget beslut och `default-deny`.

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

`DEFINITION_PACK_READY_FOR_OWNER_REVIEW` betyder endast att paketet är sammanställt för granskning. Statusen aktiverar ingenting.

`DEFINITION_PACK_APPROVED` och `RUNTIME_IMPLEMENTATION_ALLOWED` FÅR endast sättas av `SYSTEM_OWNER` genom separata explicita beslut. De FÅR INTE härledas från commit, merge, tystnad, testresultat eller denna text.
