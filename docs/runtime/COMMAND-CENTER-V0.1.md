# KIM OS Command Center v0.1 (EXPERIMENTAL)

Det grafiska huvudgränssnittet för KIM / CADCAM Agentic OS. Byggt med
PySide6 (Qt Widgets) — lokalt, offline, ingen telemetri, ingen server.

## Starta

Dubbelklicka:

    START-KIM-OS.cmd

Valfri skrivbordsgenväg skapas med `CREATE-DESKTOP-SHORTCUT.ps1` (körs
manuellt av ägaren). Terminal-CLI:t finns kvar som fallback/diagnostik:

    .\kim-os.ps1

GUI och CLI arbetar mot samma kanoniska state root
(`%LOCALAPPDATA%\KIM-CADCAM-Agentic-OS\experimental-v0.1`).

## Arkitekturregel: GUI:t äger ingen authority

Command Center är ett authority-fritt gränssnitt ovanpå befintlig core:

| Lager | Fil | Regel |
|---|---|---|
| Viewmodels | `src/kim_os/gui/viewmodels.py` | Ren mappning kanonisk state → visning. Ingen I/O, ingen Qt. |
| Services | `src/kim_os/gui/services.py` | Läser stores; vidarebefordrar ägarbeslut till `KimRuntime`/`ExecutionRuntime`. GUI-processen startar aldrig en engine. |
| Fönster/vyer | `src/kim_os/gui/app.py`, `views/` | Observatör + knappar. En knapp skickar ett ägarbeslut; authority-lagret validerar. |
| Detached runner | `src/kim_os/exec_runner.py` | Egen process för autonom exekvering. Överlever att GUI:t stängs. |

Allt som visas härleds ur run store, event ledger, receipt store, work
package store och execution-rapporten. GUI:t skriver aldrig run-state
direkt; dess enda extra fil är `runner-status.json` (pid + heartbeat,
ren observability) samt `config/gui.json` (tema, ofarliga preferenser).

## Flöde

1. **Nytt projekt** — multiline-beskrivning (ingen KLAR-rad), folder picker,
   valfria begränsningar → `ANALYSERA PROJEKT` → UNDERSTANDING med
   live-aktivitet (fas, motor, elapsed; ingen påhittad procent).
   **Existerande projekt:** väljs en mapp som redan innehåller filer frågar
   Command Center om du vill fortsätta på det existerande projektet. En
   read-only-inventering (toppnivå, filantal, README-utdrag) registreras i
   det immutable intentet så UNDERSTANDING grundar kontraktet i det som
   finns. Bootstrap lägger bara till KIM-BOOTSTRAP/; befintliga filer ändras
   först av den godkända autonoma exekveringen, inom projektroten. En mapp
   som redan har KIM-BOOTSTRAP hänvisas till Projekt-vyn.
2. **Förståelsekontrakt** — grafiska sektioner, blockerande frågor separat,
   contract hash bakom "Visa tekniska detaljer".
3. **GODKÄNN OCH KÖR** — den enda ägargaten. Med inställningen
   *Autonom exekvering* på (Command Center-default, visas i dialogen)
   följer bootstrap + autonom exekvering i den fristående runnern.
4. **Aktiv körning** — arbetspaket med symboler (✓ ● ○ ⚠ ✗ ⊘),
   agentpanel (Claude/Codex/Grok), händelselinje, STOPPA/ÅTERUPPTA,
   BLOCKED-panel med "vad hände / vad har provats / vad behövs från dig".
5. **Resultat** — vid `AWAITING_OWNER_RESULT_TEST`: verifiering,
   arbetspaket, tester, reparationsloopar, oberoende granskning,
   parkerade kriterier, kvitto med integritetsstatus. Stora knappar:
   ÖPPNA PROGRAMMET (endast validerad launcher i projektroten),
   ACCEPTERA / BEGÄR ÄNDRING / AVVISA / STOPPA.
6. **BEGÄR ÄNDRING efter resultat** — texten blir en immutable human
   input; `ExecutionRuntime.request_result_change` + `plan_change`
   planerar tilläggspaket under det frysta kontraktet (fail-closed till
   BLOCKED om ingen giltig ändringsplan kan produceras) och runnern
   kör den autonoma loopen igen. Verifierat arbete återanvänds.

## Städning: arkivera och ta bort

- **ARKIVERA** (körning eller helt projekt) döljer avslutade körningar från
  arbetsvyerna. Ingenting raderas: ledger, kvitton och arbetspaket finns
  kvar och visas under Historik med "Visa arkiverade". Aktiva körningar kan
  inte arkiveras — avsluta dem först.
- **TA BORT PROJEKTMAPP** flyttar projektets mapp till Papperskorgen
  (ångerbart där) och arkiverar körningarna. Kräver att alla projektets
  körningar är avslutade; state root och KIM OS-repot kan aldrig väljas.
  Ingen hård radering finns i Command Center.

## Frågehjälpen (rådgivande AI)

När ett kontrakt har avgörande frågor visar BEGÄR ÄNDRING-dialogen frågorna,
förifyller en svarsmall per fråga, och erbjuder **FRÅGA ASSISTENTEN**: en rådgivande
hjälp (Grok, ärlig fallback till Claude) som förklarar frågan på svenska och
föreslår ett svarsutkast. Hjälpen har ingen beslutsrätt — utkastet hamnar i
ägarens redigerbara svarsfält, och varje konsultation bokförs i körningens
invocations som `OWNER_QUESTION_HELPER`.

## Autopilot (prototyp-läge)

Knappen **AUTOPILOT** i topplisten (och kryssrutan i Inställningar) slår på ett
globalt prototyp-läge: en AI (Grok, ärlig fallback till Claude) svarar i ägarens
ställe på alla väntande beslut så att körningar blåser igenom utan att stanna.

- Kontrakt utan blockerande frågor godkänns automatiskt (GODKÄNN OCH KÖR).
- Blockerande frågor besvaras av AI:n och skickas som BEGÄR ÄNDRING.
- Resultattest avgörs av AI:n: ACCEPTERA RESULTAT eller BEGÄR ÄNDRING med
  färdig ändringstext.
- Blockerade körningar får AI-vägledning och PLANERA OM OCH FORTSÄTT.

Spårbarhet och gränser: varje ingripande loggas med aktör `AUTOPILOT (<motor>)`
— aldrig som ägaren — och konsultationen bokförs som `AUTOPILOT_DECISION` i
körningens invocations. Efter 5 ingripanden per körning pausar autopiloten den
körningen och väntar på riktig ägare (skydd mot AI↔AI-loopar). Påslag kräver
en bekräftelsedialog som beskriver exakt vad läget omfattar.
Säkerhetsgränserna (ingen push, deploy, externa konton eller CAD/CAM-write)
påverkas aldrig av autopiloten.

## KIM-assistenten

Knappen **ASSISTENT** öppnar en dockad panel till höger och låter ägaren behålla
den aktuella körningen, rapporten eller beslutet synligt under samtalet. Panelen
läser samma kanoniska system- och körningsstate som övriga Command Center och är
fortsatt strikt rådgivande.

- Frågefältet är flerradigt och accepterar vanlig inklistring. `Ctrl + Enter`
  skickar.
- Bilder kan väljas, dras in eller klistras in direkt från Urklipp.
- **MARKERA** placerar upp till nio numrerade pekmarkeringar i bilden. En lokal,
  markerad kopia sparas under KIM OS state och skickas enbart till den lokalt
  tillgängliga Codex-motorns bildingång.
- Svaren kan innehålla föreslagna steg och säkra navigeringsknappar. De kan
  aldrig utföra authority-bärande åtgärder.
- Panelen radbryter text och knappar utan horisontell skroll. Svar hålls till en
  kort förklaring, högst fyra separata steg och högst två relevanta genvägar.
- Feldialoger erbjuder **FRÅGA ASSISTENTEN** och förifyller endast den synliga,
  ägarvänliga feltexten; tekniska detaljer skickas inte automatiskt.

## Stängning, krasch, omstart

- Stängs fönstret medan KIM OS arbetar minimeras det till systemfältet
  (klicka ikonen för att öppna; Avsluta i högerklicksmenyn). En autonom
  körning fortsätter alltid i `kim_os.exec_runner` (detached process).
- Alla underprocesser körs fönsterlöst — inga svarta konsolfönster; ett
  vakttest i sviten låser regeln.
- Runnern självläker övergående motorfel: blockeras en körning enbart av
  RETRYABLE-fel (CLI-krasch, rate limit) görs ett automatiskt omförsök.
- Oväntade GUI-fel loggas i `logs/gui-errors.log` och visas i en dialog —
  inget kan försvinna tyst i den fönsterlösa processen.
- Vid omstart rekonstrueras allt ur kanoniska stores; att GUI:t pollar
  genererar aldrig authority-events.
- Runnern vägrar dubbelstart per run (pid + färsk heartbeat).
- STOP från GUI:t går via `ExecutionRuntime.stop`; runnern ser flaggan i
  run-projektionen och avbryter säkert.

## Kända begränsningar (v0.1)

- Bootstrap-fasen (UNDERSTANDING och bootstrap-verifiering via Codex) körs i
  en arbetstråd i GUI-processen, precis som i CLI:t. Stängs fönstret mitt i
  varnas ägaren och körningen kan återupptas från Väntande beslut. Den
  autonoma exekveringen körs alltid i den fristående runnern.
- En korrupt run.json utesluts tyst ur listorna (fail-closed läsning);
  händelseloggen visar däremot ett tydligt fel om ledgern inte kan läsas.

## Felsökning

- **"Codex kunde inte startas" / motor EJ TILLGÄNGLIG** — kör
  `Agenter → TESTA ENGINES`. Kontrollera att CLI:t finns i PATH.
- **Körning står stilla utan aktiv övervakare** — öppna körningen och
  klicka `ÅTERUPPTA` (startar en ny runner som fortsätter från lagrad
  sanning).
- **Loggar** — `Inställningar → VISA LOGG` öppnar loggmappen;
  runnerloggen heter `exec-runner-<run-id>.log`.
- **Tekniska detaljer** — varje vy har "Visa tekniska detaljer";
  stacktraces hamnar i feldialogens detaljfält, aldrig i normalvyn.

## Utveckling och test

- Testerna kör Qt offscreen (`QT_QPA_PLATFORM=offscreen`) — ingen skärm
  eller ägarinteraktion krävs:
  `tests/test_gui_viewmodels.py` (ren mappning),
  `tests/test_gui_services.py` (integration, säkerhet, fault injection),
  `tests/test_gui_app.py` (UI-automation, full E2E med mock-engines),
  `tests/test_exec_runner.py` (runner-liveness och dispatch).
- Dogfood-kvalificering med riktiga engines:
  `python scripts/gui_qualification_driver.py`.
- GUI:t får aldrig: skapa PASS ur knapptryck, ändra immutable records,
  köra godtyckliga kommandon ur text, eller acceptera resultat för fel
  run — negativa tester finns i test_gui_services/test_gui_app.
