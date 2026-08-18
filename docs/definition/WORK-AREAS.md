Title: Work Areas
Status: DRAFT
Version: 0.2.0
Authority status: PROPOSED — NOT ACTIVE
Owner: Kim Salvesen
Canonical responsibility: Definierar den första generella work-area-taxonomin, dess gränser, riskindikatorer och ändringsprocess.
Depends on: SYSTEM-BOUNDARIES.md; AUTHORITY-MODEL.md
Supersedes: Draft 0.1.0 at commit 90551796d28ee454669261952a33402fbd18711f
Last updated: 2026-08-17

# Work Areas

## 1. Syfte och användning

En `work area` är en generell klassificering av intents, skills och riskindikatorer enligt [SYSTEM-BOUNDARIES.md](SYSTEM-BOUNDARIES.md). Den ger ingen authority och är inte en organisationsenhet, engine, module eller project.

Varje intent och skill SKA bindas till minst ett godkänt `work-area-id`. Flera bindings är tillåtna endast när ett primärt område anges och riskregler från samtliga berörda områden tillämpas. Klassificering FÅR INTE användas för att kringgå approval eller verification.

## 2. Kanoniskt work-area record

```yaml
work-area-id: wa.<stable-name>
display-name: <Swedish display name>
purpose: <bounded purpose>
boundaries:
  includes: [<included work>]
  excludes: [<excluded work>]
example-intents: [<illustrative intent>]
allowed-skill-categories: [<category-id>]
risk-indicators: [<indicator-id>]
status: PROPOSED | ACTIVE | DEPRECATED | SUPERSEDED
version: <semantic version>
owner-decision-id: <required for ACTIVE>
```

En work area-version är immutable. Nya gränser eller riskindikatorer SKA ge en ny version.

## 3. Första generella taxonomin

### 3.1 Programutveckling och AI

- `work-area-id`: `wa.software_ai`
- Syfte: planera, skapa, granska och underhålla programvara, dataflöden och AI-relaterade system.
- Gränser: omfattar krav, arkitektur, kod, tester, säkerhetsgranskning och modellutvärdering; omfattar inte fysisk maskinkörning, bokföringsbeslut eller investeringsorder.
- Exempel på intents: ”bootstrap ett nytt programvaruprojekt”, ”granska en ändring”, ”utvärdera två motorer på samma spec”.
- Tillåtna skill-kategorier: `project_definition`, `software_design`, `implementation`, `code_review`, `testing`, `security_review`, `model_evaluation`.
- Riskindikatorer: `source_write`, `dependency_install`, `secret_access`, `production_change`, `external_publish`, `autonomous_execution`, `security_boundary_change`.

### 3.2 CNC, CAM och maskiner

- `work-area-id`: `wa.cnc_cam_machines`
- Syfte: stödja säkert arbete med CAD/CAM, toolpaths, maskindata, postprocessorer och tillverkningsunderlag.
- Gränser: omfattar analys, simulering, dokumentation och verifiering; fysisk maskinrörelse eller överföring till produktionsmaskin kräver separat extern-side-effect authority.
- Exempel på intents: ”granska en toolpath-strategi”, ”jämför postprocessor-output”, ”ta fram ett säkert provningsunderlag”.
- Tillåtna skill-kategorier: `cam_analysis`, `toolpath_review`, `machine_documentation`, `simulation`, `manufacturing_verification`.
- Riskindikatorer: `machine_motion`, `collision_risk`, `tool_breakage`, `workpiece_damage`, `unsafe_feed_speed`, `controller_transfer`, `safety_interlock_change`.

### 3.3 Företag och administration

- `work-area-id`: `wa.business_admin`
- Syfte: strukturera företagets administrativa, ekonomiska och operativa informationsarbete.
- Gränser: omfattar utkast, analys, sammanställning och processförslag; juridiskt bindande signering, betalning och myndighetsinlämning är externa sidoeffekter.
- Exempel på intents: ”sammanställ månadsunderlag”, ”förbered ett leverantörsbeslut”, ”skapa en administrativ checklista”.
- Tillåtna skill-kategorier: `administration`, `financial_analysis`, `process_definition`, `record_preparation`, `compliance_review`.
- Riskindikatorer: `payment`, `tax_submission`, `legal_commitment`, `personal_data`, `regulated_record`, `external_send`.

### 3.4 Research och teknisk utveckling

- `work-area-id`: `wa.research_technical`
- Syfte: bedriva spårbar research, hypotesarbete, experimentdesign och teknisk utvärdering.
- Gränser: omfattar evidence-insamling och analyser; claims blir inte facts och experiment får inte skapa okontrollerade externa effekter.
- Exempel på intents: ”kartlägg tekniska alternativ”, ”designa ett reproducerbart jämförelseuppdrag”, ”värdera evidence för en hypotes”.
- Tillåtna skill-kategorier: `research`, `evidence_collection`, `experiment_design`, `technical_evaluation`, `literature_review`.
- Riskindikatorer: `untrusted_source`, `weak_provenance`, `dual_use`, `physical_experiment`, `external_data_license`, `irreproducible_result`.

### 3.5 Dokumentation och kommunikation

- `work-area-id`: `wa.documentation_communication`
- Syfte: skapa, granska, versionera och paketera dokumentation och kommunikationsunderlag.
- Gränser: omfattar lokala utkast och godkända publikationer; utskick, publicering eller representation av ägarens ståndpunkt kräver explicit authority.
- Exempel på intents: ”skriv ett tekniskt handoff”, ”granska konsekvens i en dokumentsvit”, ”förbered ett kundmeddelande”.
- Tillåtna skill-kategorier: `documentation`, `editing`, `translation`, `reporting`, `communication_preparation`.
- Riskindikatorer: `external_publish`, `external_send`, `confidential_content`, `identity_representation`, `contractual_language`, `misleading_summary`.

### 3.6 Börs och omvärldsbevakning

- `work-area-id`: `wa.market_environment_monitoring`
- Syfte: samla, normalisera och analysera marknads- och omvärldsinformation som beslutsunderlag.
- Gränser: omfattar research, bevakning och analys; orderläggning, investeringsråd som owner fact och automatisk handel ingår inte.
- Exempel på intents: ”sammanfatta ett bolags rapport”, ”bevaka en definierad marknadssignal”, ”jämför källor om en omvärldshändelse”.
- Tillåtna skill-kategorier: `market_research`, `news_monitoring`, `source_comparison`, `trend_analysis`, `briefing`.
- Riskindikatorer: `stale_market_data`, `financial_decision`, `automated_trading`, `source_manipulation`, `rumor`, `conflict_of_interest`.

### 3.7 Privata arbetsflöden

- `work-area-id`: `wa.private_workflows`
- Syfte: stödja ägarens privata planering, informationshantering och återkommande personliga processer.
- Gränser: omfattar owner-controlled privat data; hälsa, juridik, betalningar, fysisk säkerhet och kommunikation till tredje part kräver striktare riskbedömning.
- Exempel på intents: ”strukturera ett privat projekt”, ”förbered en återkommande checklista”, ”sammanställ privata dokument”.
- Tillåtna skill-kategorier: `personal_planning`, `private_documentation`, `personal_research`, `household_admin`, `reminder_definition`.
- Riskindikatorer: `sensitive_personal_data`, `health`, `legal`, `payment`, `third_party_contact`, `location_data`, `family_data`.

## 4. Cross-area risk

När ett intent berör flera work areas MÅSTE riskklassningen använda den strängaste identifierade indikatorn. Ett primary `work-area-id` FÅR inte dölja risk från secondary bindings.

Work area avgör aldrig i sig om en handling är tillåten. Skill-kontrakt, capabilities, active policy och authority gates MÅSTE alla valideras separat.

## 5. Process för nya arbetsområden

En ny work area SKA följa detta flöde:

1. Ett proposal skapas med unikt föreslaget `work-area-id`, syfte, includes, excludes, example intents, skill categories, risk indicators och överlapp mot befintliga områden.
2. Proposal registreras som `PROPOSED` med provenance; AI FÅR skapa förslaget men inte aktivera det.
3. En cross-area review MÅSTE visa att området inte används för att skapa ny authority eller duplicera en befintlig betydelse.
4. Risk- och boundary-review MÅSTE vara `PASS`.
5. `SYSTEM_OWNER` MÅSTE fatta ett explicit `OWNER_DECISION` med exakt version och scope.
6. Först därefter FÅR recordet publiceras som `ACTIVE`.

Avslag bevaras som review evidence. Ändring av ett aktivt område skapar en ny version och en explicit superseding-relation; den aktiva versionen FÅR INTE muteras.

## 6. Initial status

De sju work areas i detta dokument är `PROPOSED — NOT ACTIVE` så länge packet är `DRAFT`. De blir inte aktiva genom att dokumentet finns eller committas.
