<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Where every engine input comes from, and how to change it

Status: needs-triage (plan, no code; waits for GK GridSpine and UX)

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
| `user` | Typed by you | no |
| `imported` | From a file | no |
| `code` (new) | Grid code, or Standard | no; yes while a limit read from an uploaded code is not confirmed |
| `library` | Library, or Datasheet | library yes; datasheet no |
| `calculated` (new) | Calculated | when any input is |
| `research` (new) | Research or industry figure | yes |
| `assumed` | Default without a source | yes |

A second field, `standing`, holds what `AssumedChip` shows today: `assumed`, `kept` (Confirmed) or `given`.

- Existing rulings stand: library failure rates count and are marked assumed (REL-NET-DATA-1), and a limit from a profile whose own source is `assumed` stays assumed.
- **Keeping** a default changes its label to Confirmed and its source stays visible. It never turns an assumed limit into a code limit.

**Weakest source.** From strong to weak: measured, typed, file, code, datasheet, library, research, default without a source. A calculated value stores its formula and its direct inputs. It is assumed when any of them is, and names them: "Calculated from peak load and an assumed power factor of 0.98". An input with no recorded source counts as the weakest.

**Results of a step** do not turn everything after them into "assumed". A figure that uses a dispatch result says so and links to that step's own assumed values, with their count. Otherwise every figure in the app would carry the same chip and it would tell the user nothing.

**Mapping of the old words** (one function per vocabulary, all in one module; an unknown word reads as `assumed` with "source not recorded", never as a stronger source):

| Old | New |
|---|---|
| computed, project (derived) | `calculated` or `result`, as the producer states |
| declared, customised, client-supplied, entered, request | `user` |
| file, uploaded, network | `imported` |
| datasheet | `library`, given |
| extracted | `code`, assumed until confirmed |
| default, illustrative, placeholder, template | `library` or `research` when a source is named, else `assumed` |

## (c) The stored form

```
{ value, unit,
  source,                      an id from (b)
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
- **One registry**, `services/value_sources.py`: per input its id, label, unit, flow section, reader, choices, writer, and the steps that use it.
- **Routes.** `GET /projects/{name}/study-chain/assumptions` gains the new keys per row. `GET` and `PUT /projects/{name}/inputs/{id}` read the choices and set one. The write takes the project lock, checks the revision it was read at, and refuses with the field's label.

## (d) One chip and one "Change" control

**Chip.** `AssumedChip` gains the source id. "Assumed" remains the only word shown as a coloured chip; every other source is plain text beside the value (rule (bk) in `review-ux.md`). No chip on a value that is not known (rule (bx)). The data centre answers keep "Same as assumed".

**Change control**, the same component in Guided and Expert, opened in place on the value's own row. Figures below are for a connection of 100 MW:

```
Reactive power at the connection                     Change
±48 Mvar · Grid code, DCC Art. 15(1)(a)

  (•) Grid code requirement        ±48.0 Mvar   EU network codes, DCC Art. 15(1)(a)
  ( ) Power factor in your agreement  [0.95]   ±32.9 Mvar
  ( ) Your own value               [      ] Mvar
  Document or clause (optional)    [                    ]
  Back to the suggested value                    Save
```

- The value of each choice is shown before it is chosen, and follows the number being typed.
- A choice with no data is left out. If the user would expect it, one line says why, for example "No library value for this load type."
- "Back to the suggested value" names the value it returns to, as `resetTarget` in `ConnectionLimits.tsx` does.
- After saving, the steps that use the value read "Out of date" through the existing pins (`provenance_graph.pin_stale`). Nothing re-runs by itself.
- Viewers without edit rights see the choices without Save, with the reason as text.

## (e) What verdicts and exports say

One backend helper returns the assumed inputs behind a figure or verdict; every surface uses its sentence.

| Surface | Text |
|---|---|
| Verdict on an assumed limit | "Pass (assumed limit)", as SAGC-ASSUMED-1 and its gatekeeper conditions 10 to 16 rule. Built by the data centre answers session; this plan uses its helper |
| Verdict on a real limit with assumed inputs | Owner question 1 |
| Result cards | "Rests on 2 assumed values: load power factor, grid fault level", with a link to each value |
| Report | the study inputs table gets the shared words, the reference and "Calculated from"; limitations list assumed values that move the result |
| Workbook | the same table as a sheet, and an assumed count beside each verdict |
| Chat | the read tools return source, standing and reference; answers that quote such a figure name the assumed input. A change goes through a confirmation card with the same choices |
| Files that leave the project (PSS/E, PowerFactory, EMT) | the list of assumed values travels in the pack's notes |

A list that could not be read says so. It never reads as "no assumed values".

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
- Loads: the campus file's `pf` accepts source `user` and an optional `reference`. The Change control writes there. One action sets all loads that the user has not set one by one.
- `reactive_need` and sizing are otherwise unchanged. Projects that change nothing give the same numbers.

**1b, screens and exports (UX, GK for the report)**
- Chip and Change control on the Connection card in Guided, and in "Grid code and PCC" in Expert in place of the text field.
- Compliance table, equipment schedule, report, workbook and chat read the shared words.

Tests that must fail first:
1. A typed 0.95 on 100 MW gives ±32.87 Mvar tagged `user`; the default gives ±48 tagged `code`; the US and generic profiles stay `assumed`.
2. Changing the requirement after a run marks the campus results out of date; "back to the suggested value" makes them current again.
3. A typed load power factor survives re-solve, run, copy, export and import, including one typed equal to the default.
4. A 100 MW load at 0.98 reads 20.3 Mvar, "Calculated from peak load and an assumed power factor of 0.98"; at a typed 0.95 it reads 32.9 Mvar and loses the chip.
5. Guided and Expert start a run with the same requirement.
6. A damaged setting file is refused by name and never read as the default.
7. An unknown source word reads as assumed.

### Later PRs

| PR | Content |
|---|---|
| 2 | Rated power factors of gensets, batteries and converters (0.8 and 0.95, after #3074), and the load power factor used by the power-quality check, intent comparison and data-centre layout |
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

**GK GridSpine**
1. A typed agreement power factor moves from `assumed` to `user`, so its pass becomes a plain pass. Is that right without a named document, or should it say "typed, no document named"?
2. Is it right that a step's result does not pass "assumed" on, and shows a linked count instead?
3. May a typed Mvar or power factor be wider or narrower than the code's range? Proposed: both allowed, with one line when it is narrower than the code's.
4. The order of strength in (b).

**UX**
1. The words in (b), and one word for a typed value: "Typed by you" as text, with "Stated" kept as the chip's state?
2. The Change control in place on the row, against a drawer.
3. The place in Guided: the Connection card, under the grid code select.

## Questions for the owner (sent through the coordinator)

**1. A check passes against a real limit, but some of its input values are assumed. What should it read?**
- (Recommended) "Pass", with "on 2 assumed values" beside it, and counted as a pass. Almost every early study has assumed inputs, so the result stays usable and the weakness is visible.
- "Pass (assumed values)", counted separately from plain passes. Stricter; most early studies would show few plain passes.
- "Not decided" until the values are confirmed. Safest; early studies would show almost no verdicts.

**2. The same load is assumed at power factor 0.98 in the campus study and 0.95 in the power-quality check and the comparison. Which default?** (Needed for PR 2, not for PR 1.)
- (Recommended) One value for the site, 0.95. For 100 MW that is 32.9 instead of 20.3 Mvar, so transformers and compensation can come out larger; existing campus results change when run again.
- One value for the site, 0.98. The campus stays as it is; the power-quality figures change.
- Keep both, each labelled. Nothing moves; the two studies keep disagreeing.

## Reviewers' conditions

None yet. They are added here word for word.
