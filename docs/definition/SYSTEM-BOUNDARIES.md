Title: System Boundaries
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar systemets identitet, komponentgränser, kanoniska terminologi, informationslager och v0.1-scope.
Depends on: OWNER-CONTRACT.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# System Boundaries

## 1. Systemidentitet

`KIM / CADCAM Agentic OS` är enda source of truth för all motoroberoende semantik, authority, policy, skill-kontrakt, minnesmodell, verifiering, körlivscykel samt event- och receipt-semantik.

Systemet är en styrd kontrakts- och livscykelkärna för agentiskt arbete. Det är inte en exekveringsmotor, ett chattgränssnitt, en adaptersamling, en generell agentplattform eller ett specifikt projekt.

Kanoniskt source repository för detta definition packet är:

`C:\Users\Admin\Documents\00_Projekt\KIM-CADCAM-Agentic-OS`

I detta repository är `docs/definition/` normerande när och endast när ägaren senare aktiverar en bestämd version. `README.md` är alltid ett icke-normerande index och FÅR INTE fungera som parallell authority.

## 2. Kanoniska lager och gränser

| Lager | Kan äga | FÅR INTE äga |
|---|---|---|
| `core` | Motoroberoende kontrakt, state machines, policytolkning, registries och store-semantik | Motorspecifika prompts, hooks eller deployment |
| `ui` | Insamling och visning av intent, approvals, status, evidence och receipts | Authority, policy, skillsemantik eller egna backendregler |
| `adapter` | Rollbunden `UNDERSTANDING`, `EXECUTION` eller `VERIFICATION` rendering/invocation, capability mapping, normalisering och motorprovenance | Central semantik, authority eller gate-bypass; understanding är aldrig execution approval |
| `module` | Versionslåst, avgränsad förmåga via uttryckligt kontrakt | Fundament, implicit authority eller ägarskap över core |
| `project` | Egen workspace-data, lokala mål och konsumtion av godkända skills | Ändring av systemets centrala kontrakt genom lokal konfiguration |
| `external_service` | Extern funktion eller data enligt capability och policy | Automatisk authority eller förtroende utan evidence |

Gränsen är semantisk, inte enbart fysisk. Att kod eller data senare ligger i samma process FÅR INTE sammanblanda authority eller ansvar.

## 3. Core-komponenter

Följande logiska kärnkomponenter är gemensamma för Launcher och ett framtida Command Center:

- `Skill Registry`: katalog över körbara, motoroberoende skill-kontrakt;
- `Navigation Manifest`: authority-fri katalog över systemvyer och navigation actions;
- `Run Store`: kanoniska run records och aktuella run states;
- `Approval Store`: explicita beslut, approval-status och authority-referenser;
- `Event Ledger`: append-only sekvens av kanoniska events;
- `Receipt Store`: immutable verification receipts och deras provenance;
- `Memory Store`: typed memory records enligt [MEMORY-MODEL.md](MEMORY-MODEL.md); `STANDARD` är endast mirror/index/reference till canonical source definition och activation authority.

Detta definition packet definierar endast semantiken. Ingen store, databas eller runtime skapas här.

## 4. UI-gränsen

`KIM OS Launcher` är systemets första planerade användargränssnitt. Ett framtida `Command Center` är ytterligare ett gränssnitt mot samma core. Båda är `authority-free UI`.

Launcher och Command Center MÅSTE använda samma `Skill Registry`, `Navigation Manifest`, `Run Store`, `Approval Store`, `Event Ledger`, `Receipt Store` och `Memory Store`. De FÅR INTE ha egen backendsemantik, egen policy eller egen authority-modell.

Ett UI FÅR:

- registrera användar-intent;
- samla input;
- visa förståelsekontrakt och deras revisioner;
- visa run-status, väntande approvals och receipts;
- vidarebefordra explicita ägarbeslut.

Approval-UI MÅSTE återge `Godkänn` som `APPROVE`, `Ändra` som `REQUEST_CHANGE`, `Avvisa` som `REJECT` och `Avbryt` som `CANCEL`. UI får inte slå samman, förvälja eller tyst omtolka dessa beslut.

Ett UI FÅR INTE:

- ändra skill-kontrakt eller policy;
- skapa authority eller upphöja claims;
- godkänna åt användaren eller sitt eget förslag;
- ändra minnesstatus utan giltig gate;
- hoppa över obligatoriska gates.

## 5. Skill- och navigationsseparation

Körbara arbetsval kommer endast från `Skill Registry`. I avsedd v0.1-runtime finns exakt ett active arbetsval, men i detta `DRAFT` packet är det fortfarande `PROPOSED — NOT ACTIVE`:

`Starta nytt projekt` → `project.bootstrap.v1`

Systemvyer och navigation kommer endast från ett authority-fritt `Navigation Manifest`:

- `Visa aktiva körningar`;
- `Visa väntande beslut`;
- `Visa körningskvitto`;
- `Avsluta`.

En `navigation action` är inte en skill, skapar inte en run och skapar inte authority. Systemvyer FÅR INTE modelleras som domänskills.

## 6. Motorer, adapters och moduler

Claude, Codex och Grok är utbytbara `engine`-identiteter. En engine har ingen systemauthority. Den FÅR rapportera observationer, claims, assumptions, förslag, resultat och verification data, men outputen skapar aldrig automatiskt authority. Före runtime kan vanliga manuella klienter användas endast som `PRE_RUNTIME_MANUAL_EVALUATION` research/evidence; det är varken adapterimplementation, runtime eller conformance för framtida kod.

`ClaudeToolkit` äger endast Claude-specifik implementation, deployment, hooks, verktyg och adapterbeteende. Det är en modul och inte authority-källa.

`Builder Methods Agent OS` är en extern, versionslåst och utbytbar modul för möjlig spec-driven programutveckling. Den är inte systemets fundament och dess terminologi är inte kanonisk om den inte uttryckligen återdefinieras i core.

`FusionToolpaths` och andra projekt är konsumenter. De FÅR använda publicerade kontrakt men FÅR INTE genom import eller lokal konfiguration ändra central semantik.

`/home/cadcam/agent-os-lab` är fryst som `RESEARCH_AND_EVALUATION_EVIDENCE`. Det FÅR INTE användas som grundstruktur, mall, runtime eller authority för huvudsystemet.

## 7. Informations- och lagringsgränser

| Område | Kanonisk betydelse | System of record |
|---|---|---|
| `source repository` | Versionshanterade definitioner och senare godkänd implementation | Git repository |
| `runtime state` | Icke-källkod: pågående run state, locks, cursors och sessionsdata | `Run Store` och relaterade stores |
| `project workspace` | Konsumentprojektets avgränsade artefakter och lokala context | Projektägt workspace |
| `evidence store` | Artefakter, hashade underlag, testresultat och externa källor som receipts kan peka på | Avgränsat evidence-lager |

Runtime state FÅR INTE skrivas in som normerande source definition. Projektartefakter FÅR INTE utan explicit kontrakt och authority kopieras till core. Evidence är underlag, inte authority.

## 8. Kanonisk terminologi

Följande betydelser är kanoniska för hela packet. Detaljerade state machines och fält definieras i angivna dokument.

- `intent`: en registrerad, användarinitierad viljeyttring före full tolkning; intent är inte approval.
- `run`: en spårbar instans av ett skill-kontrakt för ett intent, med egen state, provenance och eventsekvens.
- `skill`: ett versionerat, motoroberoende, körbart arbetskontrakt i `Skill Registry`.
- `adapter`: en versionerad motorbrygga som implementerar ett centralt skill-kontrakt utan att ändra dess semantik.
- `adapter context role`: en explicit `UNDERSTANDING`, `EXECUTION` eller `VERIFICATION`-roll med egna required/null-fält och guards; rollval skapar inte authority.
- `contract revision`: en immutable version av förståelsekontraktet för ett visst intent och run.
- `approval`: ett explicit, scope- och versionsbundet beslut från en aktör med giltig authority.
- `authority`: verifierbar rätt att fatta en bestämd beslutstyp inom ett bestämt scope och en bestämd tid/version.
- `event`: ett immutable, append-only record av något som har inträffat i en run; event skapar inte authority utan giltig authority-referens.
- `checkpoint`: en hashbunden, verifierbar återupptagningspunkt för en run; den är inte fri konversationshistorik.
- `claim`: ett påstående vars sanningshalt kräver validation och evidence; det är inte ett fact eller beslut.
- `memory record`: ett beständigt, typed record med provenance, scope, status och retention; beständighet ger inte authority.
- `verification`: en oberoende prövning av artefakter och evidence mot frysta acceptanskriterier.
- `receipt`: ett immutable, normaliserat record av verifieringsresultat, underlag, identiteter och versioner.
- `module`: en versionslåst, utbytbar extern förmåga bakom ett uttryckligt kontrakt.
- `project`: en konsumentkontext med eget scope, workspace och lokala mål.
- `work area`: en generell klassificering av intents, skills och riskindikatorer; den ger inte authority.
- `navigation action`: en authority-fri UI-handling som öppnar en systemvy eller avslutar UI:t utan att vara en skill.
- `engine`: en utbytbar exekveringsmotor utan systemauthority.
- `understanding contract`: den användargranskade kontraktsrevision som binder tolkad avsikt, scope, frågor, antaganden, defaults, risk och acceptanskriterier före execution approval.
- `supplemental human input`: senare mänsklig input efter original intent, registrerad immutable med actor, run/intent, source context, content hash, causation och användande contract revision.
- `pre-execution unblock`: checkpoint-fri upplösning av ett block innan execution eller verified checkpoint finns; återgår endast till säker pre-execution state.
- `checkpoint resume`: återupptagning efter påbörjad execution eller verified checkpoint, med checkpoint/integrity/authority validation och väg via `PLANNED` samt ny `EXECUTION_STARTED`.
- `evidence`: identifierbart underlag som kan stödja eller motsäga ett claim; evidence är inte i sig authority.

Andra dokument MÅSTE använda dessa betydelser och FÅR endast precisera sina egna ansvarsområden.

## 9. v0.1 scope

Definition scope för v0.1 omfattar:

- de elva normerande dokumenten i detta packet;
- det logiska gränssnittet `KIM OS Launcher v0.1`;
- ett `Navigation Manifest` med fyra navigation actions;
- den enda för v0.1 avsedda active skillen `project.bootstrap.v1`, fortfarande `PROPOSED` i detta draft;
- den första vertikala kedjan från intent till receipt och avslutande run-status;
- en separat, valfri authority-gate för persistent memory;
- kontraktsprofiler för Claude-, Codex- och Grok-adapters;
- jämförelse- och go/no-go-kriterier inför eventuell runtime.

## 10. Explicit out of scope för v0.1

Följande är uttryckligen utanför scope och FÅR INTE skapas av detta uppdrag:

- runtimekod, CLI, menyimplementation, dashboard, webbgränssnitt eller API;
- databas, migration, automation, deployment eller schemalagda jobb;
- adapterimplementation, engine-konfiguration eller verktygshooks;
- Claude skills, Codex `AGENTS.md` eller Grok-konfiguration;
- import av ClaudeToolkit, Builder Methods Agent OS eller FusionToolpaths;
- projektintegration eller modulimport;
- automatisk memory promotion;
- fler aktiva skills än `project.bootstrap.v1`;
- parallell backend, policy eller authority för Command Center.
