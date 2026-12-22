<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Where every engine input comes from, and how to change it

Status: ready-for-agent (PR 1: GO from UX (68) and GK GridSpine (12), both with conditions below)

Owner decision SOURCE-FLAG-1, 22 December 2026: "Make sure that if an engine uses data outside of the results of the previous engine that produced some of the results, then flag them as default or flag them as calculated using reasonable assumptions or industry data or library or calculation or whatever makes sense. For example, reactive power can be set from industry standard from grid code, and then you just calculate that, right? […] Flag them as calculated, or flag them, but give the options so that they can be updated."

Paths are relative to `pypsa-gui/backend/`, `src/` is `pypsa-gui/frontend/src/`, and `gridspine/` is at the root. Read on master 0f35efbb by code reading only; nothing was run.

## The plan in short

1. The study chain's five provenances (`services/study_chain/record.py:115`) become the shared list. Four words are added. Every other vocabulary keeps its stored words and gets a mapping onto the list.
2. "Where from" and "is it assumed" are two separate facts. A library price nobody chose is from the library and assumed.
3. Values stay stored where they are today. The study chain's assumptions list, which the Guided card, the Expert table, the report and chat already read, becomes the list of all inputs.
4. `AssumedChip` becomes the one chip. One "Change" control lists the choices with the value each gives.
5. First: the campus's reactive power and power factor, from input to report.

## (a) The vocabularies today

| Words | Stored | Shown | Read by |
|---|---|---|---|
| library, user, imported, measured, assumed (`study_chain/record.py:115`); `client-supplied` and `datasheet` map onto them (`data_gaps.py:26`) | stage records, template ledger `source` | Guided "What we assumed", Expert assumptions table (`AssumptionsBehindResult.tsx`) | report appendix (`reports/chapters.py:997`), data-request workbook, chat (`harness/catalogue_tools/study_chain_reads.py`), integrated design P0 (adds `calculated`) |
| library, user, imported, measured; status default, customised, needs_attention (`models/study.py:111`) | decision study ledger | `src/utils/decisionVocabulary.ts:144` | study report, study workbook |
| default, customised, measured, with source, year, range, approval (`services/asset_schema/provenance.py`) | network `meta["asset_params"]` | asset panel, canvas dot | provenance graph, chat "why this number" |
| Assumed, Confirmed, Stated (`src/components/AssumedChip.tsx`) | nothing itself; the caller passes the state | about 15 cards in both modes | none |
| measured, datasheet, assumed (`gridspine/ingest/campus.py:224`, `schema/island.py:38`) | campus file and island settings, as `{value, source}` | `src/pages/islandWords.ts:17` | every campus engine, equipment schedule |
| code, assumed, extracted (grid-code profiles); code, assumed (`gridspine/schema/connection.py:23`) | profile files, `requirement.json`, compliance table | raw word as a tag (`CampusElectricalPanel.tsx:962`) | compliance, readiness, packs |
| code, datasheet, measured, assumed (connection limits) | user limits file | `ConnectionLimits.tsx:48` | grid readiness, sizing loop |
| computed, declared, assumed, not sized (`services/equipment_schedule.py`) | computed on read | `src/pages/results/equipmentSchedule.tsx:54` | schedule, workbook |
| project, assumed, load_envelope, grid_code (`services/compare/intent_inputs.py:32`) | job record, as free text | `src/pages/intentSources.ts:5` | intent comparison |
| goal, finance, code, cited, default, user | study basis | `studyBasisWords.ts:146` | study basis view |
| set, last_run, default (`services/grid_code_setting.py:37`) | `grid_code.json` | grid code select | all grid-code readers |
| file, assumed (`services/assumed_rating.py`: `s_nom_source`, `p_nom_source`, `marginal_cost_source`) | network columns | import preview, load flow | overload counts |
| value, source, source_year, note (`models/finance.py:338`) | finance inputs | finance cards | business case workbook |
| `dc_load.assumed`: a list of field names (`services/dc_assumed.py`) | template marker | data-centre cards | `data_gaps` |
| measured, generated, assumed, from the network, missing | series records | `SeriesKit.tsx:41` | profile editors |
| proposed, confirmed, rejected, with URL and quote (`services/source_ledger.py`) | research run | research card | chat, report |
| free text in the name or note only, for example `carrier default` outage rates | code | partly | reliability |

Three faults follow from this:

- **Same word, different meaning.** "Assumed" in the equipment schedule means "a value the study does not know"; elsewhere it means a default in use. The compliance table shows a power factor typed by the user as `assumed` (`gridspine/static/campus_reactive.py:130`).
- **Same meaning, different words.** A typed value reads Stated, Set by you, your value, Entered, Customised, Declared, or entered here.
- **Assumed values that cannot be changed.** See the first PR.

## (b) The shared list

`record.PROVENANCES` keeps its five ids, so stored records stay valid, and gains four. The words live beside it and in one frontend file, with a parity test.

| Id | Words | Assumed while the user has not chosen it |
|---|---|---|
| `result` (new) | Result of <step> | no |
| `measured` | Measured | no |
| `user` | Entered by hand | no |
| `imported` | From a file | no |
| `code` (new) | Grid code; Standard | no; yes while a limit read from an uploaded code is not confirmed |
| `library` | Library; Datasheet | library yes; datasheet no, when it is named |
| `calculated` (new) | Calculated | when any input is |
| `research` (new) | Research; Industry figure | yes |
| `assumed` | Default, no source; Source not recorded | yes |

Where a row has two words, the record decides which one shows. "Default, no source" is a known app default; "Source not recorded" is an old or unknown record. The step's name is the one the study flow shows.

A second field, `standing`, holds what `AssumedChip` shows today: `assumed`, `kept` (Confirmed) or `given`.

- Existing rulings stand: library failure rates count and are marked assumed (REL-NET-DATA-1), and a limit from a profile whose own source is `assumed` stays assumed.
- **Keeping** a default makes it read "Library · confirmed", without a chip. It never turns an assumed limit into a code limit.

**Weakest source.** From strong to weak: measured; datasheet of the named product; code; entered or from a file, with a named document; the same without one; library; research; default without a source; source not recorded. `code` is a source for limits, not for equipment data. A calculated value stores its formula and its direct inputs. It is assumed when any of them is, and names them: "Calculated from peak load and an assumed power factor of 0.98". A stored "datasheet" without a reference reads "Source not recorded": the app itself writes that word for an edited number (`EDITED_SOURCE`, `services/campus_electrical_service.py:2347`). From PR 1a an edit writes `user`.

**Results of a step** do not turn everything after them into "assumed". A figure that uses a dispatch result says so and links to that step's own assumed values, with their count. Otherwise every figure in the app would carry the same chip and it would tell the user nothing.

**Mapping of the old words** (one function per vocabulary, all in one module; an unknown word reads as `assumed` with "source not recorded", never as a stronger source):

| Old | New |
|---|---|
| computed, project (derived) | `calculated` or `result`, as the producer states |
| declared, customised, client-supplied, entered, request | `user` |
| file, uploaded, network | `imported` |
| datasheet with a reference | `library`, given |
| datasheet without one | `assumed`, "Source not recorded" |
| extracted | `code`, assumed until confirmed |
| default, illustrative, placeholder, template | `library` or `research` when a source is named, else `assumed` |

## (c) The stored form

```
{ value, unit,
  source,                      an id from (b)
  source_word,                 where the id has two words
  standing,                    assumed | kept | given
  reference: { text, edition, clause, year, url },
  formula, inputs: [ids],      calculated values only
  choice,                      the id of the choice in force
  changed_at }
```

- **Where.** In the file that holds the value today: campus file, asset stamps, `dc_load`, finance inputs, connection settings. There is no central values file, because two homes for one value caused GridSpine coherence 03.
- **Old records** without the new keys stay valid and read "source not recorded".
- **Choices are computed, not stored.** Each is `{id, label, value, unit, source, reference}`. Only the choice made is stored. A choice that follows something (the grid code, a library entry) moves with it; a typed value does not move.
- **A typed value is never replaced silently** (CAMPUS-RATING-1). When the suggestion behind it changes, the row names both numbers.
- **One registry**, `services/value_sources.py`: per input its id, label, unit, flow section, reader, choices, writer, the steps that use it, and whether a larger value is laxer, stricter or neither.
- **Routes.** `GET /projects/{name}/study-chain/assumptions` gains the new keys per row. `GET` and `PUT /projects/{name}/inputs/{id}` read the choices and set one. The write takes the project lock, checks the revision it was read at, and refuses with the field's label.

## (d) One chip and one "Change" control

**Chip.** `AssumedChip` gains the source id. "Assumed" remains the only word shown as a coloured chip; every other source is plain text beside the value (rule (bk) in `review-ux.md`). A calculated value has no chip: its sentence says "assumed" and links to the input that has the chip. Cards that show "Stated" today keep it until PR 3. No chip on a value that is not known (rule (bx)). The data centre answers keep "Same as assumed".

**Change control**, the same component in Guided and Expert, opened in place on the value's own row. Figures below are for a connection of 100 MW:

```
Reactive power at the connection                     Change
±48 Mvar · Grid code, DCC Art. 15(1)(a)

  (•) Grid code requirement (suggested)  ±48 Mvar   DCC Art. 15(1)(a)
  ( ) Power factor in your agreement     [0.95]     ±32.9 Mvar
  ( ) Your own value                     [    ] Mvar
  Document or clause (optional)          [                 ]
  Save   Cancel
```

- The value of each choice is shown before it is chosen, and follows the number being typed. No more digits than the source; both ends when a range is not symmetric.
- A choice with no data is left out. If the user would expect it, one line says why, for example "No library value for this load type."
- Choosing the entry marked "(suggested)" is the way back to the suggested value. There is no separate button.
- "Document or clause (optional)" shows only for the agreement and the user's own value.
- In a table the control opens as a full-width row below. One is open at a time. Escape cancels, and focus returns to "Change".
- After saving: "Saved. The campus study is out of date. Run it again." The steps that use the value read out of date through the existing pins (`provenance_graph.pin_stale`). Nothing re-runs by itself.
- Without edit rights: "You can view this project but not change it."

## (e) What verdicts and exports say

One backend helper returns the assumed inputs behind a figure or verdict; every surface uses its sentence.

| Surface | Text |
|---|---|
| Verdict on an assumed limit | "Pass (assumed limit)", as SAGC-ASSUMED-1 and its gatekeeper conditions 10 to 16 rule. Built by the data centre answers session; this plan uses its helper |
| Verdict on a real limit with assumed inputs | "Pass, on 2 assumed values", counted as a pass (INPUT-ASSUMED-1, provisional) |
| Result cards | "Rests on 2 assumed values: load power factor, grid fault level", with a link to each value; at most five names, then "and N more" |
| Report | the study inputs table gets the shared words, the reference and "Calculated from"; limitations list assumed values that move the result |
| Workbook | the same table as a sheet, and an assumed count beside each verdict |
| Chat | the read tools return source, standing and reference; answers that quote such a figure name the assumed input. A change goes through a confirmation card with the same choices |
| Files that leave the project (PSS/E, PowerFactory, EMT) | the list of assumed values travels in the pack's notes |

A list that could not be read says "The list of assumed values could not be read." It never reads as "no assumed values".

## (f) The order

Each PR has tests, pictures in both modes, light and dark, and a release note, and stays under about 1,500 changed lines (PR-SIZE-1).

### PR 1: reactive power and power factor of the campus

What the code does today:

| Input | Today | Gap |
|---|---|---|
| Reactive range at the connection | grid code's `q_range_demand` × connection capacity, or a typed power factor | the typed one is labelled `assumed`; the setting lives in the browser until a run (`src/store/campusSettingsDraft.ts`), so leaving the page loses it and results do not read out of date; Guided has no input and runs with the last or default setting |
| Power factor of every load | 0.98, no source (`gridspine/producers/campus.py:102`) | changed only by editing the campus file as text; Guided cannot |
| Connection capacity behind both | campus file, else the highest import | shown only in the results line |

What PR 1 builds, in two stacked slices because the areas have different reviewers:

**1a, engine and backend (GK GridSpine)**
- The shared list, mapping module and registry, with these two inputs.
- The connection requirement becomes a project setting like the grid code (GRID-04): `campus_electrical/reactive_requirement.json`, then the last run, then the default. It is pinned in `_stale` and listed in `project_contents.py`. A run request that names another value is refused, as for the grid code.
- `requirement_from` also takes a value in Mvar. A typed power factor or Mvar is tagged `user`, no longer `assumed`; `connection.SOURCES` gains `user`.
- Where the profile's range is from the code, a wider typed value does not widen it: the smaller of the two is judged, and the row says which one governs. An `assumed` profile range is replaced by the typed value.
- A typed Mvar stays when the connection capacity changes; a typed power factor moves with it. The row says so and shows both numbers.
- Loads: the campus file's `pf` accepts source `user` and an optional `reference`. The Change control writes there. One action sets all loads that the user has not set one by one.
- `reactive_need` and sizing are otherwise unchanged. Projects that change nothing give the same numbers.

**1b, screens and exports (UX, GK for the report)**
- Reactive power: one closed line on the Connection card in Guided, under the grid code select; in Expert in "Grid code and PCC", in place of the text field.
- Load power factor: beside the load in both modes. When some loads have their own value: "Applies to 3 of 4 loads. 1 has its own value."
- Compliance table, equipment schedule, report, workbook and chat read the shared words.

Tests that must fail first:
1. A typed 0.95 on 100 MW gives ±32.87 Mvar tagged `user`; the default gives ±48 tagged `code`; the US and generic profiles stay `assumed`.
2. Changing the requirement after a run marks the campus results out of date; choosing the suggested entry makes them current again.
3. A typed load power factor survives re-solve, run, copy, export and import, including one typed equal to the default.
4. A 100 MW load at 0.98 reads 20.3 Mvar, "Calculated from peak load and an assumed power factor of 0.98"; the row has no chip and links to the power factor, which has it. At an entered 0.95 it reads 32.9 Mvar, and neither row says "assumed".
5. Guided and Expert start a run with the same requirement.
6. A damaged setting file is refused by name and never read as the default.
7. An unknown source word reads as assumed, "Source not recorded".

### Later PRs

| PR | Content |
|---|---|
| 2 | One default load power factor, 0.95 (LOAD-PF-1), on its own, with the before and after table for the nine templates |
| 2b | Rated power factors of gensets, batteries and converters (0.8 and 0.95, after #3074); each keeps its own value |
| 3 | The remaining frontend word maps replaced by the shared file; one typed-value word everywhere |
| 4 | Grid strength, X/R, transformer and cable data, earthing |
| 5 | Reliability: outage rates, repair times, common cause |
| 6 | Expansion and dispatch, then economics |
| 7 | Site and power quality, then control and dynamics |
| 8 | A check that fails when an engine input is added without a registry entry |

PRs 4 to 7 take their inputs from the engine check's tables and are reordered by its findings (B: source not shown; C: cannot be changed). On 22 December only E4 and E8 have a branch, and neither has filled its table yet: E4 says "Not done", E8 lists it as open. PR 1 does not depend on them.

### Open work this waits for

| Work | Why |
|---|---|
| #3074, #3075, #3061 | same campus producer, driver and compliance files |
| #3037, #3064 | same campus panel and API file |
| `claude/gridspine-coherence-02-03-campus-follows-solve` | its record of what the app wrote (`campus_drafted.json`) decides whether a value is typed; the load power factor must follow it, and source `user` must count as typed even when the number equals the draft's |
| Data centre answers, PR 2 | owns "Pass (assumed limit)" and its tone |
| Integrated design P0 | its `Source(kind, text)` uses the same five ids and `calculated`, so it fits; once `calculated` is in `PROVENANCES` its own addition goes |

## Questions for the reviewers

GK GridSpine has answered its four questions. Two later ones are open: the voltage-rise case at low load (LOAD-PF-1, point 1), and which alternative values belong to which check (INPUT-ASSUMED-1, point 3).

UX has answered its three questions; see the conditions below.

## Owner questions: decided provisionally

Decided on 22 December under the owner's night rule and relayed by the coordinator. The owner sees them at 02:00Z on 23 December and can change them. Until the coordinator confirms, nothing merges that shows INPUT-ASSUMED-1's words or changes LOAD-PF-1's default. GK GridSpine keeps the last word on the method.

### INPUT-ASSUMED-1: "Pass, on 2 assumed values", counted as a pass

1. The words stay with "Pass" on every screen, export and chat answer; totals read "8 passes, 5 on assumed values".
2. Count and name only the inputs behind that check.
3. If a listed alternative value flips the verdict, say so: "Pass, but fails at power factor 0.95".
4. An assumed limit still reads "Pass (assumed limit)", counted separately (SAGC-ASSUMED-1); a list of assumptions that can't be read never counts as zero.

On 3: a campus verdict at another power factor needs another load flow over the selected hours. The coordinator (RUNTIME-24H-1, ACCURACY-FIRST-1): the listed alternatives are calculated by default, one at a time; "not calculated" is only for what cannot be run or what the user left out. GK GridSpine decides which alternatives belong to which check.

### LOAD-PF-1: one default for a load, 0.95, marked assumed

It is the fallback, with a value per load that the user can change; never keyed to a template name.

1. Low load and on-site generation: 0.95 lagging can hide a voltage rise, so add a unity power factor case there, or say it is not checked.
2. Generating plants keep their own rated power factors.
3. The comparison's required 0.95 is a separate value from the load's own, else the load's Mvar cancel out.
4. Find every other 0.98.
5. Table for the nine templates with changed verdicts and sizes, not only Mvar, to the coordinator before the merge. Its own PR.

Load kinds are coordinated with generic engine (3), `claude/g2-load-kinds`.

Checked in the code (reading only):

- **Point 3.** `ASSUMED_PF` and `ASSUMED_PF_REQ` are already two constants (`services/compare/intent_inputs.py:53-54`). The comparison does not take the load's Mvar from `pf`: it uses the loads' own `q_set`, and `pf` only enters the transformer's losses (`services/solver/pcs_statcom.py:14-24`). The cancelling would start only if the default power factor were used to fill `q_set`. PR 2 must not do that without a separate required value.
- **Point 4.** 0.98 as a load power factor stands in:
  - `gridspine/producers/campus.py:102` (campus loads)
  - `gridspine/static/connection.py:80`, `static/capacity.py:81, 99`, `drivers/connection.py:45` (a new load at a grid bus)
  - `routers/gridspine.py:306`, `services/chat_tools.py:5374`, `harness/gridspine_readback.py:271`, `harness/catalogue.py:3050`
  - `project_templates/eh_site.py:993` (ledger row)
  - `src/pages/GridspinePanel.tsx:944, 1057`, `src/pages/hubDesign/cards/SiteCard.tsx:308`
- `capacity.py:98` gives a reason for its 0.98: "typical of a data centre with power-factor correction", without a citation. The ledger row calls 0.98 "optimistic for a motor-heavy site".

## Reviewers' conditions

### GK GridSpine (12), session_01G7qCujzn3gxLA6b6KvCYQb, on 1fe08f61: GO for PR 1a (word for word)

PLAN GO for PR 1a of SOURCE-FLAG-1 (spec @1fe08f61), from GK GridSpine (12), with the rulings and conditions below. I read the code for them; I ran nothing. PR 1b's words are UX's.

THE FOUR QUESTIONS
1. Typed power factor, source `user`: right, it is no longer "assumed". Without a named document its pass is not a plain pass: the row says "against a value you typed, no document named". With a named document it is a plain pass. The run gate stays closed without a document (condition A).
2. Results of a step: agreed, with the linked count. Two limits. A gate or verdict that waits on an assumed input today must still wait after this change; one test for each such gate. And a count that cannot be read says so, never "0 assumed".
3. Wider or narrower: both may be typed, but the line belongs on the WIDER one. This limit is what the site may exchange (`abs(q_final) <= q_limit_mvar`), so wider is laxer: fewer capacitors bought and more passes. Narrower is stricter and needs no warning. Where the grid code's own range has source `code` (DCC Art. 15(1)(a): "not wider than 48 percent"), a typed value cannot widen it: judge against the smaller of the two and say which one governs. Where the profile's range is itself `assumed`, the typed value replaces it. For a capability a generating unit must OFFER (`q_range_ibr`) the direction is the opposite. The registry therefore needs a field per input: "a larger value is laxer / stricter / neither".
4. Order of strength, changed: measured; datasheet of the named product; code; typed or from a file, with a named document; typed or from a file, without one; library; research; default without a source. A source that was not recorded counts as the weakest. `code` is a source for limits, not for equipment data.

CONDITIONS
A. List every reader of these source words, with a test per reader that an unknown word is refused or read as the weakest. Two I found:
   - `run_actions.contingency`: with `user` it falls to `source != "code"` and says "names no source for its band", which would be wrong. Give it its own sentence; it stays "not evaluated" without a document.
   - `campus_study._gc03_source`: a word it does not know becomes "datasheet", so `user` would read STRONGER than it is.
   `connection.SOURCES` and `campus.SOURCES` also refuse `user` today.
B. "datasheet" in a stored campus file does not prove a datasheet: `EDITED_SOURCE = "datasheet"` in `campus_electrical_service.py` is what the app itself writes for an edited value, as far as I read it. So an old "datasheet" without a reference reads "source not recorded", not "given". From now on an edit in the app writes `user`.
C. Mvar: finite and above 0, power factor above 0 and at most 1; each refused by its label. A power factor of exactly 1 gives 0 Mvar: allow it, and say that it means no exchange. If both are stored, refuse the file; never pick one.
D. A typed Mvar does not move with the connection capacity, a typed power factor does. Say so in the row, and show both numbers when the capacity changes afterwards.
E. "All loads that the user has not set": a load typed equal to the default counts as set. The load's power factor changes transformer sizing, compensation and voltage, so the run reads out of date after it.
F. Changing nothing: all nine templates byte-identical before and after, apart from the new keys.
G. Copy, export, import, snapshot and template creation carry the new setting file; a damaged one is refused by name.

OWNER QUESTION 2 (0.98 or 0.95 for loads): no objection to one value for the site, but that is its own PR with the nine templates before and after, never part of 1a.

Please copy this into the spec word for word. Send me the PR 1a head when it is open, and any change to 1a's scope before you build it.

### Readers of the source words (condition A)

Found by search on 0f35efbb. "Silent" means an unknown word is neither refused nor named.

| Reader | With a new word today |
|---|---|
| `gridspine/ingest/campus.py:224`, `schema/island.py:38`, `schema/connection.py:23`, `templates/grid_codes.py:203`, `templates/unit_params.py:55`, `templates/campus_assets.py:73` | refused |
| `gridspine/drivers/campus_study.py:2239` `_gc03_source` | read as "datasheet" |
| `gridspine/handoff/bundle.py:118, 210`, `services/gridspine_service.py:678` | silent: left out of the counts |
| `gridspine/ingest/aggregate.py:80`, `gridspine/drivers/year_study.py:103` | to check in PR 1a |
| `services/run_actions.py:1945-1957` | wrong sentence |
| every `source != "code"` test in `services/adequacy/grid_readiness.py`, `gridspine/drivers/campus_study.py`, `static/motor_start.py` | counts as assumed, which is safe; the words need checking |
| `services/adequacy/grid_limits.py:45`, `services/study_chain/record.py:216`, `data_request.py:37` | to check in PR 1a |
| `src/pages/islandWords.ts`, `ConnectionLimits.tsx`, `CampusElectricalPanel.tsx:962`, `harness/campus_cards.py:593` | PR 1b |

### Where the two reviews meet

- UX put the line on a value narrower than the code's; GK GridSpine rules that it belongs on the wider one, because wider is laxer. GK's rule stands for the engine; the words are UX's to confirm.
- GK's "against a value you typed, no document named" becomes "against a value entered by hand, no document named", after UX's word for typed values.

### UX (68), session_01G7qCujqkKtcD8jjoJiBoJm, on 1fe08f61: GO for PR 1 (word for word)

UX (68) on the value-sources plan @1fe08f61: GO for PR 1, with these conditions. I read the spec, not a screen.

**1. Words**
- Typed value: "Entered by hand", not "Typed by you". A colleague, or a reader of the report, is not the one who typed it. Use the same words on screen, in the report, workbook and chat. The older "Typed by you" and "Set by you" texts change in PR 3.
- Never "or" on screen. The record decides between "Grid code" and "Standard", "Library" and "Datasheet", "Research" and "Industry figure".
- "Default, no source" for a known app default; "Source not recorded" for an old or unknown record. These are two different facts.
- "Result of <step>" uses the step's name as the study flow shows it. "Measured", "From a file" and "Calculated" are fine.
- "Assumed" is the only chip on the new rows. No "Stated" or "Confirmed" chip there: a typed value reads "Entered by hand", a kept default "Library · confirmed". Cards that show "Stated" today keep it until PR 3.
- No chip on a calculated value. Its sentence carries the word: "Calculated from peak load and an assumed power factor of 0.98", with a link to that input, which has the chip. Please adjust test 4.

**2. The Change control: in place on the row, no drawer**
- In a table it opens as a full-width row below. One is open at a time. It has "Save" and "Cancel"; Escape cancels; focus returns to "Change".
- Its accessible name includes the value: "Change reactive power at the connection".
- Mark the suggested choice "(suggested)" and leave out "Back to the suggested value": choosing it is the same action.
- "Document or clause (optional)" shows only for the agreement and for your own value.
- No more digits than the source: ±48 Mvar, ±32.9 Mvar. If the code's range is not symmetric, show both ends.
- Narrower than the code: "Narrower than the grid code's range (±48 Mvar)."
- After saving, name the steps: "Saved. The campus study is out of date. Run it again."
- Without edit rights: "You can view this project but not change it."

**3. Place in Guided**
- Reactive power: on the Connection card, under the grid code select, as one closed line. No new card.
- Load power factor: beside the load, not on the Connection card. If some loads have their own value, say how many the change reaches: "Applies to 3 of 4 loads. 1 has its own value."

**Section (e)**
- "Rests on 2 assumed values: ..." is right. At most five names, then "and N more".
- If the list cannot be read: "The list of assumed values could not be read."
- Owner question 1: I support your recommendation.

**Pictures for PR 1b:** the row closed, open, and with your own value typed; Guided and Expert; one dark; at most 800 px wide.
