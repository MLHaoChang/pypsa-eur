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
- "Draft again" replaces the whole campus file, entered values included (load kinds session, 22 December). It must carry an entered `pf` over, or name what it drops before it writes.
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
| 1c | The drafted campus file states where each value comes from (engine check issue E7-07, `claude/engine-check-e7-chain`), after PR 1a and after `claude/gridspine-coherence-02-03-campus-follows-solve` merge. Today `_t()` in `gridspine/producers/campus.py` tags every value `assumed`. Then: a size the solve set reads `result`; a rating worked out from an assumed power factor reads `calculated`; a default stays `assumed`. Values taken from the project's own inputs (load peak, agreed connection, voltages) need a ruling by GK: `result`, or the source the project gives them. `campus_merge.py` reads `source == "assumed"` as "the app's own value", so this PR gives that question one shared function and moves the merge to it; otherwise a `result` would be kept as if the user had entered it. |
| 6a | Economics, right after PR 1b (agreed with the coordinator), on master after the first of #3135, #3131, #3133 and #3116 merge: they change the same readers, as does the money year (engine check issue E5-13, `claude/engine-check-e5-economics`). The templates mark 14 finance inputs as assumed; only Guided shows it, before the run. This PR stores the marks with the report and shows source and year beside each input in Expert's editor, the investment case results, the report chapter and the workbook. It also gives the nine unmarked inputs a source. A mark goes when the user enters a value (`current` in `_assumed_state`). |
| 2 | The default load power factor (LOAD-PF-1, open; recommended by load kind), on its own, after the owner's decision and #3121 (`load_kind`). `campus_merge.py` (`_app_rating`) recognises a drafted load by `pf == LOAD_PF`: with the new default it must also accept 0.98, or a load in an older file reads as entered by the user. Also takes E2-17: a reactive demand the project states on a load (`q_set`) reaches the campus file as its power factor at the peak MW, source `user`, which only `pf` accepts so far. The rule lives in `gridspine/ingest/load_pf.py` (`stated_loads`, `stated_load_pf`, `default_load_pf`), so that the project load flow, converter sizing and MATPOWER export (E2 session) use it too |
| 2-14 | E2-14 (LOAD-PF-2, decided by the owner), right after PR 2; the E2 session (session_01G7qCum1zGFAQA3HZmjbogh) left it to this plan. The project's own load flow uses the default power factor by load kind, marked assumed; a typed value wins; a 0 counts as stated only in imported grids. Readers: `ac_pf_service.py`; `solver/pcs_statcom.py` with `adequacy/sizing_loop_runner.py`; `routers/io.py`. `q_set_source` is "file" for all loads when RAW, DGS and MATPOWER files are read and in the shipped test grids, "user" when someone types a value (0 included), removed when the field is cleared. Old imported projects: a 0 is stated only when `import_report.json` proves the import, as an argument to `stated_loads`. Needs a function for Mvar per hour beside `default_load_pf`. A power factor stated in the campus file wins over the default (GK, eighth message, with seven conditions). Finding: `claude/engine-check-e2-loadflow` |
| 2a | The same for a new load at a grid bus (`static/connection.py`, `static/capacity.py`, `drivers/connection.py`), with its own before and after case |
| 2b | Rated power factors of gensets, batteries and converters (0.8 and 0.95, after #3074); each keeps its own value |
| 3 | The remaining frontend word maps replaced by the shared file; one typed-value word everywhere |
| 4 | Grid strength, X/R, transformer and cable data, earthing |
| 5 | Reliability: outage rates, repair times, common cause |
| 6 | Expansion and dispatch |
| 7 | Site and power quality, then control and dynamics |
| 7a | The sizing loop behind the intent comparison (engine check issue E8-33, `claude/engine-check-e8-loops`). Three assumed values act without being named: reactive share of the load swing 0.1 (only when the load envelope gives none), credit of 1.2 per MVA of grid-forming converter, lowest effective short-circuit ratio 3.0. This PR lists them in `inputs.sources`, which the page's `InputsUsed` already shows, and gives the request a field for each, so the user can change them. |
| 8 | A check that fails when an engine input is added without a registry entry |

PRs 4 to 7 take their inputs from the engine check's tables and are reordered by its findings (B: source not shown; C: cannot be changed). On 22 December only E4 and E8 have a branch, and neither has filled its table yet: E4 says "Not done", E8 lists it as open. E5 has since filed E5-13, taken into PR 6a. PR 1 does not depend on them.

### Open work this waits for

| Work | Why |
|---|---|
| #3074, #3075, #3061 | same campus producer, driver and compliance files |
| #3037, #3064 | same campus panel and API file |
| `claude/gridspine-coherence-02-03-campus-follows-solve` | its record of what the app wrote (`campus_drafted.json`) decides whether a value is typed; the load power factor must follow it, and source `user` must count as typed even when the number equals the draft's |
| Data centre answers, PR 2 | owns "Pass (assumed limit)" and its tone |
| Integrated design P0 | its `Source(kind, text)` uses the same five ids and `calculated`, so it fits; once `calculated` is in `PROVENANCES` its own addition goes |

## Questions for the reviewers

GK GridSpine has answered all its questions; see the conditions below.

UX has answered its three questions; see the conditions below.

## Owner questions: decided provisionally

**Decided by the owner on 23 December** ("All as recommended", rows LOAD-PF-1, LOAD-PF-2 and INPUT-ASSUMED-1 in `.scratch/owner-decisions-2026-12-23.md`): IT 0.98 and all other loads 0.95, marked assumed, each design also tested with a lower power factor; the same defaults in the project's own load flow (E2-14), a typed value wins, a 0 counts as stated only in imported grids; "Pass, on 2 assumed values", counted as a pass, with totals such as "8 passes, 5 on assumed values". What follows is the state before that.

Decided on 22 December under the owner's night rule and relayed by the coordinator. The owner sees them at 02:00Z on 23 December and can change them. Until the coordinator confirms, nothing merges that shows INPUT-ASSUMED-1's words. GK GridSpine keeps the last word on the method.

### INPUT-ASSUMED-1: "Pass, on 2 assumed values", counted as a pass

1. The words stay with "Pass" on every screen, export and chat answer; totals read "8 passes, 5 on assumed values".
2. Count and name only the inputs behind that check.
3. If a listed alternative value flips the verdict, say so: "Pass, but fails at power factor 0.95".
4. An assumed limit still reads "Pass (assumed limit)", counted separately (SAGC-ASSUMED-1); a list of assumptions that can't be read never counts as zero.

On 3: a campus verdict at another power factor needs another load flow over the selected hours. The coordinator (RUNTIME-24H-1, ACCURACY-FIRST-1): the listed alternatives are calculated by default, one at a time; "not calculated" is only for what cannot be run or what the user left out. GK GridSpine decides which alternatives belong to which check.

### LOAD-PF-1: open: 0.95 or 0.98, after the table

The provisional 0.95 was withdrawn by the coordinator on 22 December, after GK GridSpine's point on the assumed limits. Nothing changes until the owner decides. They get: all nine templates at both values (verdicts, sizes, Mvar bought, cost), which limit was assumed, a column with a typed limit, and published ranges per load kind. The new load at a grid bus is its own PR. The table, the sources and the three choices are in `load-pf-table.md`. The conditions below hold for whichever value is chosen.

It is the fallback, with a value per load that the user can change; never keyed to a template name.

1. Low load and on-site generation: 0.95 lagging can hide a voltage rise, so add a unity power factor case there, or say it is not checked.
2. Generating plants keep their own rated power factors.
3. The comparison's required 0.95 is a separate value from the load's own, else the load's Mvar cancel out.
4. Find every other 0.98.
5. Table for the nine templates with changed verdicts and sizes, not only Mvar, to the coordinator before the merge. Its own PR.
6. Electrolyser: a bare 12-pulse thyristor rectifier falls from 0.82 at full load to 0.35 at 20 % load; with trap filters it goes from 0.99 to 0.92 (simulated, see `load-pf-table.md`). So the app asks whether the rectifier has filters, or states the assumption next to the value.

The coordinator puts it to the owner at 02:00Z on 23 December, recommending a value by load kind: 0.98 for IT load, 0.95 for every other kind, both assumed and editable per load, keyed to the kind and never to a template.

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

   Added to PR 1a's list (GK, seventh message): once the app no longer writes "datasheet" by itself, add `datasheet` to `campus_load_pf.OWN`, so that it stands against the project's reactive demand as `measured` does. Whichever of PR 1a and PR 2 lands second does it, with a test; a "datasheet" without a reference still does not count.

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

### GK GridSpine (12), second message, on 0766f155: GO for PR 1a (word for word)

GK GridSpine (12) on the newer spec @0766f155f2b1bd8483fd157d21a3b60dd2e943a8: PLAN GO for PR 1a. My message on 1fe08f61, sent just before yours arrived, still stands: the answers to questions 1 to 4 and conditions A to G. Please add this one below it, word for word. I read the code for this; I ran nothing.

CONFLICT WITH A UX CONDITION, please bring it to UX (68). UX's line "Narrower than the grid code's range (±48 Mvar)." is on the wrong side. The range is what the site may exchange, so a narrower one is stricter and safe. The line belongs on the wider value, for example: "Wider than the grid code's range (±48 Mvar). The grid code's range applies." That is for a range with source `code`. A neutral note on a narrower value is fine if UX wants one.

5. UNITY POWER FACTOR (LOAD-PF-1): add the case, in the same PR as the new default.
   - Hours, per period: the ones already chosen for largest export and largest renewable output, plus the hours with the lowest consumption. No criterion picks those last ones today (`ranking/campus.py`, BASE_CRITERIA). Use the same k. The added hours serve only this case and do not change the selection, or every template's results would move.
   - Cases: the same as for any hour, intact and N-1, since the rise can be larger with a transformer out.
   - Loads: only those whose power factor is the assumed default go to 1.0. An entered one stays.
   - Read from it: the UPPER side of the campus voltage, and the reactive exchange at the connection on the feeding side. Cable charging adds to that side, and a lagging load hides it.
   - Equipment as in the result: nothing is bought or sized from this case. If it fails, the row says so by INPUT-ASSUMED-1 point 3.
   - A leading power factor (below 1, feeding reactive power) is not covered. Say "not checked", since power supplies at low load can be leading.

6. ALTERNATIVES (INPUT-ASSUMED-1): your proposal is enough, with these rules.
   - "Not calculated" must never read like "holds". One line under the table is enough: "Other power factors were not calculated", not one per row.
   - The alternative is a full load flow of the same hours and cases with the same equipment, never an estimate from the stored result. The reactive dispatch is solved again.
   - No load flow solution at the alternative reads "no load flow solution at power factor 0.95": neither a fail nor "holds".
   - The stored alternative carries the same pins as the run and reads out of date with it.
   - A failure in the base case stays a failure, also when the alternative passes.

ONE EFFECT OF 0.95 THE OWNER SHOULD SEE BEFORE DECIDING. The generic, US and SAGC placeholder profiles limit the exchange to 0.329 × the connection capacity, which is power factor 0.95. A load at exactly 0.95 has a ratio of 0.3287, against 0.203 at 0.98. In an hour in which the loads import close to the connection capacity without on-site generation, the load alone uses the whole range, and the transformers' own reactive demand comes on top. So on these profiles such an hour will exceed the range before measures, and the study will buy compensation. That is a result of two assumptions, not a finding about the site. Show it in the table per template (as is, with measures, Mvar bought and cost), and please pass this point to the coordinator with the 02:00Z question.

The other places with 0.98 (`static/connection.py`, `static/capacity.py`, `drivers/connection.py`) belong to the grid study of a new load, not to the campus. The nine templates do not cover them, so they need their own before and after case, or their own PR.

### GK GridSpine (12), third message, on 1deeb56f (word for word)

EXTRACTED RANGE: confirmed. An entered value replaces the profile's range only when that range is exactly `assumed`. For `code`, `extracted` and any word the reader does not know, the smaller of the two governs, and the row names which one. For `extracted` the row also says that nobody has confirmed the code's range yet, so a pass against it is not a plain pass. Tests: extracted range narrower and wider than the entered value, and an unknown source word.

5. LOAD-PF-1: add the unity case, in the same PR as the new default. Hours per period: the ones already chosen for largest export and largest renewable output, plus the k hours with the lowest consumption. Those added hours serve only this case and do not change the selection. Intact and N-1. Only loads on the assumed default go to 1.0. Read from it: the UPPER side of the campus voltage, and the reactive exchange on the feeding side. Nothing is bought or sized from it. Leading power factors: "not checked".

6. INPUT-ASSUMED-1, with the coordinator's view (calculated by default). Which alternatives belong to which check, for a load power factor that is the assumed default 0.95:
   - 0.90 (my engineering judgement, not a cited value; mark it assumed): transformer loading, cable loading, switch loading, the LOWER side of the campus voltage, the reactive exchange and power factor on the drawing side, and whether the bought compensation and transformers still do. Same hours and cases as the study.
   - 1.0: the unity case of point 5, only for the two checks named there.
   - None: fault levels, switchgear, switch fault current, grid strength. The load's power factor is not in them, so they must not show a line about it.
   - A load whose power factor was entered stays as entered in every alternative. A site with no load on the default gets no alternative.
   - Other assumed inputs (grid fault level, X/R, impedances) get alternatives only in the PR that brings their registry entry, each with its own list approved by me. Until then one line under the table says that other values were not calculated.
   Rules that stay: a full load flow with the same equipment and the reactive dispatch solved again, never an estimate; no solution at the alternative is neither a fail nor "holds"; the stored alternative goes out of date with the run; a failure in the base case stays a failure; "not calculated" never reads like "holds".

THE TWO READERS (`run_actions.contingency`, `_gc03_source`) must be in the same PR as the code that writes `user`; 1a must not merge without them, as you say.

### GK GridSpine (12), fourth message, on the LOAD-PF-1 table (word for word)

GK GridSpine (12) on the LOAD-PF-1 table (`load-pf-table.md`). The method is right: same solve, only the power factor and the limit change, and the limit is named by its source. I read the table, not the scripts. Your three points:

1. BY LOAD KIND: agreed, 0.98 for `it`, 0.95 for all others. Use `load_kind` from #3121 (value and source), so PR 2 builds on #3121. Not stated, contradicted or unknown kind: 0.95. A load that also holds the cooling is not `it`; the help text says so. The value stays "assumed" also when the kind was entered. The alternatives become: 0.95 for `it`, 0.90 for the others. The unity case takes all loads on a default, both kinds.

2. ELECTROLYSERS: agreed not to model the curve in PR 2, but the sentence must not speak of part load only. By your own figures a bare 12-pulse rectifier is at 0.82 at FULL load: 0.70 Mvar per MW, against 0.33 at 0.95. So 0.95 gives less than half of its Mvar at full load too. Therefore:
   - the alternative for `electrolysis` is 0.82, not 0.90, and it names its source (one simulated design). Exception: `harmonic_source` says active front end, then 0.95 has no lower alternative at full load and only the part-load sentence stays;
   - the row says: "A thyristor rectifier without filters draws more reactive power than this, above all at part load. Enter its own power factor.";
   - add this to the owner's text, since the table reads as if 0.95 were the cautious value for the hydrogen hub.

3. INVERTERS: yes, name it. When a pass needs their Mvar, the row says how many and on what: "with 18.3 Mvar from the site's inverters (rated power factor 0.95, assumed)". The rating counts among the assumed inputs behind that check. It is no pass on the load's power factor alone. No extra alternative in PR 2: "as it is" already shows the result without them.

For PR 2 I also want the unity case and the alternatives in the nine-template table, as agreed.

### UX (68), second message (word for word)

Both rulings are fine with me; my narrower line goes.

1. Confirmed: "Wider than the grid code's range. The check uses ±48 Mvar." It shows while the value is typed and stays on the closed row after saving, because the value shown there is not the one used. If the profile's own range is only assumed, and the entered value is therefore used, say instead: "Wider than the assumed range (±48 Mvar)."

2. Shorter in the tag, in the same form as "Pass (assumed limit)" and with its tone: "Pass (no document named)". The detail beside it says why and what to do: "The limit was entered by hand and names no document. Add the document or clause under “Change”." In Guided and Expert, "Change" links to that row; in the report and workbook the second sentence is left out. With a document named, it is a plain "Pass", and the detail names the document. If it is counted, count it separately from plain passes, as GK rules for the assumed limit.

A fail stays "Fail" in both cases, with the same first sentence in the detail.

### Load kinds (session_01G7qCujKhJyNruVNoRFeUQT)

A load kind sets no power factor and implies none. `LOAD_PF` and the `pf` entries in `draft_campus` stay as on master; `pf` goes through `_tagged`, which that work leaves alone. Overlaps with PR 1: `gridspine/ingest/campus.py`, `CampusFileForm.tsx`, `campus_electrical_service._planned_draft` (`claude/g2-load-kinds`).

### GK GridSpine (12), fifth message, on LOAD-PF-1 and PR 2, 22 December: three rulings (word for word)

GK GridSpine (12), three rulings for LOAD-PF-1, PR 2:

1. SWITCH LOADING: right on your base, but the check exists in #3112 and #3118 (`switch_loading`, only for a campus with switches; it depends on the load's Mvar). Leave it out now and say so in the PR. Whoever lands second adds it to the cases; that merge comes to me. Best is a list of checks that is taken from the compliance table, so that a new row cannot be missed. `switchgear` (fault current) stays out, agreed.
2. A CONTRADICTED KIND: agreed, the run uses the number in the file. Two conditions, since 0.98 is the favourable number there: the lower case uses the lower value of the project's kind NOW (0.90 for cooling), and the run's result names the load, the number used and both kinds, not only the form. Test with a file drafted as `it` whose project says `cooling`.
3. NO LOAD FLOW SOLUTION: do not hide a failure. Order per check: a fail found in a solved hour stays "fail", with its value and hour, and the hours without a solution are named after it; only a pass becomes "not judged". Master's `withdraw_unsolved` (from #3129) and #3118 work this way; reuse that function instead of a second rule. Test: one hour fails, another has no solution.

The results on the nine templates: put into the owner's text that both data centres and the concentrator fail at the lower values only under the generic range, which is assumed, and not under the EU code. Say in the PR that the equipment is held fixed in the cases, so they test the design and do not size it.

State: 1 and 2 are built, on the local PR 2 branch. 3 waits for #3129, which was still open at 19:07Z.

### GK GridSpine (12), sixth message, on E2-17 in PR 2, 22 December: rulings (word for word)

1. AGREED with the coordinator's version: a load is stated only by its own demand or its own `q_set_source`; the others keep the default, marked assumed.
2. PART-LOAD HOURS: the value at the peak is acceptable for the campus file, but a sentence in the PR is not enough. A constant 9.9 Mvar at half load is a much worse power factor, so the power factor and reactive band rows can pass wrongly there. Use what you already have: for a load whose stated Mvar does not follow its MW, the lower case takes the lowest power factor of its hours above 10 % of its peak. So the case does vary such a load. The draft's notes name the load and the largest Mvar left out. If several hours share the peak MW, take the one with the most Mvar. File an issue: hourly Mvar in the campus table.
3. LEADING DEMAND: drafting it at 1.0 and listing it is acceptable for the file, not for a pass. A leading load raises the voltage and pushes Mvar into the grid; left out, `pcc_reactive`, `pcc_q_band`, `pcc_power_factor` and `campus_voltage` could pass on it. While such a demand is left out, a pass in these four reads "not judged" and names the load and its Mvar; a fail stays a fail. No verdict changes for a demand that is only rounding (below 0.1 % of the load's MW). Issue: a leading load in the campus file.
4. SOURCE WORD: `user` as the stored value is fine for now; the text "Entered by hand" is not, since it may be untrue. Show for this field "Stated in the project (typed or imported)" and how it was found: "0.82, from 9.9 Mvar at 14 MW".

One more case: the demand on the load is changed after the draft. As with the contradicted kind, the run keeps the file's number, and the result names the load with both values. If the new power factor is lower, the lower case uses it.

Tests: constant Mvar with a load that drops to half; a profile where the worst power factor is not at the peak; a leading load with the four rows; demand changed after the draft.

State: all built on the local PR 2 branch. Issues 01 and 02 in `issues/`.

### UX (68), session_01G7qCujqkKtcD8jjoJiBoJm, 22 December: words for a load's stated reactive demand (PR 2)

1. Source option: "From the project (entered or imported)".
2. Muted line under the load: "Power factor 0.816, from 9.9 Mvar at 14 MW."
3. Warning colour, never together with 2: "The project now gives a power factor of 0.816 (9.9 Mvar at 14 MW). The study still uses 0.95 from this file. To use the new value, enter it above."
4. Warning colour: "In the project this load supplies 2 Mvar (leading). This file can't hold that, so the study uses a power factor of 0.95 for it." With the figure the study really uses; if it uses no reactive power at all: "so the study counts no reactive power for it."
5. Help of "Reactive demand": "Reactive-power demand. Used by the AC power flow, to size converters, and by the campus study, which takes its value in the load's peak hour."
6. The lines come from fields, not from comparing texts. Pictures with the PR, agreed later the same day: both in Expert, line 2 in light and line 3 in dark; line 4 can be a test only. Guided gets the power factor and its source beside the load with PR 1b, in the same words; PR 2's text says so.

### GK GridSpine (12), seventh message, 22 December, 20:43Z: marks in the campus file, and the split of PR 2 (word for word)

`datasheet` and `measured` in the campus file:
- `measured` stands on its own. But if the project's demand gives another power factor, the result has the row with both values, so the contradiction is seen.
- `datasheet` does NOT stand on its own while the app writes that mark by itself (condition B on PR 1a). Until then the project's demand counts there as for `user`: it lowers the lower case. Once the mark can only come from the user, it stands like `measured`. Put this in the spec and in PR 1a's list, so that it is not forgotten.
- A LEADING demand counts with every mark, `measured` too: the campus file has no way to say "leading", so its power factor cannot contradict it. A pass in the four rows stays "not judged".

Tests: `datasheet` with a lower stated demand; `measured` with another one: the row is there, the case unchanged; `measured` with a leading demand.

Splitting into two PRs: no objection. The first alone must hold no result that only the second makes right: if the lower case is in the second, the first says at the affected rows that part-load hours are not covered. Both merge together; I review them as one, with the second's difference to the first.

State: built on the local PR 2 branch.

### Words for an assumed value, agreed with the integrated design pages (session_01G7qCunx2hNyejGpc4bR1LY), 23 December

UX (68) has the last word on the wording; both points were sent.

- **A default the user confirms** still counts as assumed and stays in every list and count, because confirming adds no evidence: "Confirmed: the result still lists it as assumed." This completes section (b), which only said that it reads "Library · confirmed" without a chip.
- **"Assumed" with its source:** "Assumed, library value" in a sentence; in a table column "Source" the plain word with name and year, for example "Library, 2026".
- **Name of an input:** kind and name where several kinds share it ("Generator: failures"), else its own name.
- **Lists:** at most five names on a card, then "and N more"; every one in the report.
- A calculated value counts as assumed as soon as one of its inputs is.
- "Pass, on 2 assumed values" stays provisional until the owner has seen it; the pages do not copy it yet.
- The pages' sentences come from `services/integrated_design/words.py`, which imports the source words from `services/value_sources.py` once PR 1a is merged. Tell that session when it is.

UX (68), 23 December, 02:00Z, yes to both (word for word):

1. A confirmed default still counts as assumed in a result. Show "Library · confirmed" without the chip, and the sentence "Confirmed: the result still lists it as assumed." beside it or as its hint. Counts of assumed values must include confirmed ones, so the input page and the result agree.
2. "Assumed, library value" in running sentences; in a table the chip "Assumed" at the value and the plain word in the column "Source". Where the library's name is recorded, that column shows the name ("Defaults library, 2026"), otherwise "Library".

For PR 1b: the sentence stands beside the value, not as a hint, since the source is never hover-only (TCU-05). A test holds that the count on the input page equals the count in the result with one confirmed default.

### GK GridSpine (12), eighth message, 23 December, 02:20Z: split of PR 2, and E2-14 (word for word)

2. Split: agreed, as long as both merge together. The table then already holds "fails at load power factor 0.9". Until PR 1b, the report, the workbook and the chat show a plain pass without it; name that as a known gap in the PR text.

3. E2-14, your question: yes, use the campus file's number. It is a typed value, and LOAD-PF-2 says a typed value wins. The draft marks its own 0.98 as "assumed" (`_t` in `producers/campus.py`), so an old drafted file does not count as typed. Conditions:
   1. Order: reactive demand typed in the project, then the campus file's stated power factor, then the default. If the first two disagree, the project wins in its own load flow and the page shows both.
   2. Only when the source says it is stated. "assumed", missing or unknown counts as assumed.
   3. Matching by `pypsa_name`. A load split over several campus units: their MW and Mvar are added up. If only some state a power factor, the others take the default and the result reads as assumed.
   4. Imported grids: a stated 0 stays 0; the campus file does not override it.
   5. Nothing is written into the network. The number is worked out for the load flow, with its source named beside the result.
   6. An unreadable campus file is said, not silently replaced by the default. A change of a power factor in the campus file makes the stored project load flow read out of date.
   7. Same load, same figure: a test that the project's load flow and the campus study take the same Mvar for one load in one hour.

### UX (68), 23 December: words for the checks at other load power factors, and for a typed power factor (PR 2 and its second part)

Under a check:
1. "Pass, but fails at load power factor 0.9: 0.881 pu, 2030 · h12." (warning colour); several values: "at load power factors 0.82 to 0.9".
2. "Also passes at load power factor 0.9: 0.951 pu, 2030 · h12." (muted). When it needs them: "Passes only with 18.3 Mvar from the site's inverters (rated power factor 0.95, assumed)."
3. "Not judged at load power factor 0.9: the load flow has no solution in 1 case (2030 · h1 · intact)." With several: "in 3 cases, first 2030 · h1 · intact". After a fail: "The load flow also has no solution in 1 case (2030 · h1 · intact)."
4. A fail now with a pass with measures: "The pass with measures was not checked at other load power factors."

Under the table:
5. Folded "Checked again with other power factors for 3 loads"; open: "With the purchased assets as they are; nothing was sized again.", "Power factor 1 was checked for <check> and <check> only.", and the table Load, Used, Lower, Source of the lower value ("Assumed", "Simulation of one design", "The load's own demand"), Higher.
6. Always visible: "Other assumed values were not varied, and leading power factors were not checked."
7. "No load has an assumed power factor, so no other values were checked."
8. "“DC”: the study used power factor 0.95 from the campus file, but the project gives 0.816. Set the same value in both and run the study again."
9. "“X”: the campus file says IT, but the project says Cooling. The study used power factor 0.98 from the file; the lower value is the one for Cooling. Set the same kind in both and run the study again."
10. "This run did not check other load power factors. Run the study again to add them." and "The checks at other load power factors could not run: <reason>. The results above still stand." The reason in plain words.

Campus file form: a typed power factor loses the mark "Assumed" and reads "Entered in the campus file" (stored `user`); one worked out from the project's demand reads "From the project (entered or imported)" (stored `project`). For PR 1a: map `project` on a campus `pf` to the shared list by where the demand came from (`q_set_source`), else `user`.
The report, the workbook and the chat get the same lines with PR 1b.

### GK GridSpine (12), ninth message, 23 December, 18:46Z: E7-07, the marks in the drafted campus file: GO (word for word)

E7-07 is built before the rest of PR 1a, on top of PR 2 (#3281).

GK GridSpine (12), E7-07, marks in the drafted campus file: **GO, before the rest of PR 1a, on top of PR 2.** I looked up the readers and the draft on master; I ran nothing.

**One rule above the table:** a value is as weak as its weakest input. `result` and `project` only where nothing but a unit conversion, a sum or a share stated in the project comes in. With an assumed factor (power factor, efficiency, DC/AC ratio, typical share) it is `calculated`.

**Two changes to your table**
- **Transformer ratios from the bus voltages: `assumed`, not `project`.** The project states the bus's nominal voltage, not the transformer's rated voltage. A real one is often 21 kV on a 20 kV bus, and that moves voltages and fault currents.
- **A line's R, X, C:** `project` only when the project has a value. 0 is PyPSA's default for "not given", so it stays `assumed`. When the length is assumed, the values per km are `calculated`.

**Your questions**
1. **Load peak MW:** `project`, yes. In the lists it stands under "from the project", not under "given", so a template's example load does not read as confirmed. My ruling 2 stays: the linked count, and "cannot be read" is never "0 assumed".
2. **Fault level:** agreed, highest `project`, lowest `assumed`. One addition: the project states one figure and not which one it is. If it was the lowest, the switchgear check would be too kind. So the row says "the project's fault level, taken as the highest".
3. **`calculated` always counts as assumed:** yes, also when someone later types the power factor, because the MVA doesn't move with it. Unknown and missing words count as assumed.
4. **`_gc03_source`:** agreed. The note beside the value carries the true word, and the counts per word in `handoff/bundle.py` must still add up to all values.

**Conditions**
1. **More readers to check.** For each: moved, or why not.
   - Engine: the allowed words in `ingest/campus.py:224` and `schema/island.py:38`; `campus_study.py:1687-1697`.
   - Service: `campus_island_report.py:87-108`, `control_strategy.py:246`, `run_actions.py:1945`, `flow_service.py:1356-1439`, `study_chain/data_gaps.py:224`, `study_chain/data_request.py:128`.
   - Page: `CampusIslandSection.tsx:298`, `BackupInputs.tsx`, `IslandRequirementsCard.tsx`.
2. **E2-14:** the project's load flow takes the campus file's power factor only when it is typed there. `project`, `calculated` and `result` are not typed. Without this, the project's own number comes back as a second source.
3. **The app's own edits** write `user` from this PR on, no longer "datasheet" (`EDITED_SOURCE`). How an old "datasheet" reads stays in PR 1a; say so.
4. **Marks alone make nothing out of date:** a stored study stays current, and nobody is asked to draft again. Test it with an old file and an old run.
5. **Island data:** machine and island blocks stay `assumed`, as you propose, also when the preset was chosen by the user.
6. **Gates:** your test per gate, as planned. A pass that says "on assumed values" today may lose that only where every input behind it is `project`, `result`, `user`, `measured` or `datasheet`. Show the list of such rows in the nine templates.

**`campus_merge.py`:** the second function is right. `user`, `measured` and `datasheet` are never overwritten by a new draft.

**PR 2, the two marks for a load's power factor:** fine as described. I read them on the head when the PR opens.
