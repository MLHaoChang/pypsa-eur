# Hand-off: where engine inputs come from (SOURCE-FLAG-1)

30 December. Line numbers are those of master 973958563d; search for the name if they moved.
Both pieces rest until 4 January, 17:00 UTC. Read `spec.md` in this folder for the plan and the reviewers' conditions word for word.

**Merged:** #3281, #3282, #3297, #3303, #3323, #3354, #3395, #3494, #3551, #3555. No PR is open.
**Not started or half built:** the small PR (part 1) and PR 1a (part 2), then the later PRs in the spec.

## 1. The small PR

One new branch from master. Nothing of it is built. It touches gridspine, so send GK GridSpine a short plan first and wait for the answer.

### Behaviour

| # | Point | Where | Asked by |
|---|---|---|---|
| 1 | An infinite size of a Link between two AC buses, or an infinite entered `s_nom` of a Line the solve sized, stops the draft with nothing named when the element is not in the campus file. Name it for any such element, as `reactive_demand` already is. My own addition: check a Transformer that the campus file holds without a project name too. | `gridspine/producers/campus.py:932` `infinite_values` (it only looks at `named`, the elements in the file); the entered size is read at `:1305` | second pass (17), #3494 |
| 2 | The draft's line "units X and Y are both called ..." also comes for a generator and a load of one name. There it says too much: each unit gets its own hourly power, and only the study without the grid refuses the pair. Say that only that study needs two names. | `gridspine/producers/campus.py:1383` to `:1403` (the `skipped` lines of the draft); expected text in `tests/gridspine/test_load_mvar.py:415` | second pass (17), #3551 |
| 3 | `load_table` accepts a text or an object as `shared_names` and reads its letters or keys as names. Check for a list, as for `links`. | `pypsa-gui/backend/services/results/stored_flow.py:233` | GK app, #3551 |
| 4 | Without gridspine, the fallback `is_assumed` reads an unknown word as not assumed. Make it `return source not in ("measured", "datasheet", "result", "project", "user")`. | `pypsa-gui/backend/services/campus_island_report.py:34` | GK app, #3297 |
| 5 | A refused draft is not remembered, so each poll of the page reads the network again and logs a warning with its trace. | `pypsa-gui/backend/services/campus_electrical_service.py:3538` `_read_site_values` (`lru_cache` keeps no exception), `:3561` | second pass, #3297 |
| 6 | For an infinite size that the solve chose, "Correct it in the project" points to a value nobody entered. UX's words: "Set a maximum size and run the optimisation again." | `pypsa-gui/frontend/src/pages/CampusElectricalPanel.tsx:954` `INFINITE`, `:960`; the backend has to say that the size is the solve's | UX, #3494 |
| 7 | When the infinite values can't be read, the page says nothing. UX's words, as one muted line: "The app can't check now whether the project has infinite values." | `campus_electrical_service.py:3623` `_site_infinite_or_none` returns `[]` on an error; same page component | UX, #3494 |
| 8 | Optional: the answer holds every name in full (460 kB for 10,000 loads) while the page shows five. Five shortened names and a count would do. | as point 7 | Security, #3494 |

### Tests that are missing

| Test | Where the code is | Asked by |
|---|---|---|
| A cable that ends at the connection bus loses its current when that bus has an infinite voltage | `endless` in `_read_site_values`, `campus_electrical_service.py:3542`; put it beside `test_nothing_divided_by_an_infinite_value_is_compared` in `pypsa-gui/backend/tests/test_campus_value_marks.py:214` | second pass (17), #3494 |
| The field on the load leaves a shared number out | `without_card`, `pypsa-gui/backend/services/load_reactive.py:214` | second pass (17), #3551 |
| A shared name without a typed number is not named in the message | `campus_pf_of`, `gridspine/ingest/load_pf.py:139` | second pass (17), #3551 |
| Units of one name of which only some carry a share are not one load | column `one`, `gridspine/ingest/load_pf.py:135` | second pass (17), #3551 |
| `clip(lower=0.0)` in `left_out_mvar`, for a load that feeds in | `gridspine/ingest/load_pf.py:330` | second pass, #3281 |
| `Q_TOL` for a value just at the limit | `_exchange`, `gridspine/static/campus_load_pf.py:237` | second pass, #3281 |
| A battery drafted as a share reads `calculated` | `gridspine/producers/campus.py:627` | second pass, #3297 |

The second test asked for on #3297 (torsional modes tagged `calculated`) exists already: `tests/gridspine/test_value_marks.py:69`. I found the seven above by reading and searching, so check quickly that nobody added one since.

UX also remarked that an older run's header says "older than the inputs" though nobody changed an input. `useOnlyRulesChanged.ts` on master now has its own sentence for that case. Check whether it covers the remark before building anything.

## 2. PR 1a: the connection's reactive requirement

### What exists

Branch `claude/value-sources-1a`, head `45cb79dd6a` (pushed, 22 December; no PR). Two commits of code, `13e942917f` and `45cb79dd6a`, on top of an old copy of the spec.

- `pypsa-gui/backend/services/value_sources.py`, new: the shared words, the order of strength, `calculated`, `is_assumed`, `text`, `from_word`. With `tests/test_value_sources.py`.
- `services/study_chain/record.py`: `PROVENANCES` gains `result`, `code`, `calculated`, `research`.
- `gridspine/static/campus_reactive.py`: `requirement_from` takes `q_mvar` and `document`, tags an entered value `user`, and never lets it widen a range the code gives.
- Tests of the above in `tests/gridspine/` and a release note.

`git merge-tree` finds no text conflict with master 973958563d. Nothing was run on the merged state. The branch is over a week behind, so merge master in (`--no-ff`) and run the tests first.

### What is missing

1. **The setting file** `campus_electrical/reactive_requirement.json`: stored value, then last run, then default. Copy the shape of `services/grid_code_setting.py`, with its pin at `campus_electrical_service.py:1755`. List it in `project_contents.py`. A run request that names another value is refused. A damaged file, or one with both a power factor and an Mvar value, is refused by name.
2. **Passing it on.** `gridspine/drivers/campus_study.py:1404` `_requirement` passes only `pf`; it needs `q_mvar` and `document` too. The service passes `s["pf"]` at `campus_electrical_service.py:738, 3886, 3930, 4358` and checks it at `:2825`.
3. **Readers of the word `user`** (GK's condition A; must be in the same PR):
   - `services/run_actions.py:1988`: `source != "code"` would say "names no source for its band". Give `user` its own sentence. It keeps waiting without a document.
   - `gridspine/schema/connection.py:25` `SOURCES` refuses `user`.
   - `_gc03_source` (`campus_study.py:3227`) is settled on master: `user` reads as assumed there, with a test.
   - The rest of the table "Readers of the source words" in the spec is unchecked. Each needs a test that an unknown word is refused or read as the weakest.
4. **`datasheet` in `OWN`**, `gridspine/static/campus_load_pf.py:53` (GK, seventh message). The app writes `user` for an edited value since #3297 (`EDITED_SOURCE`, `campus_electrical_service.py:3149`), so this is due. A "datasheet" without a reference still must not count.
5. **"Draft again"** has to keep an entered `pf`, or name what it drops before it writes.
6. **One action** that sets the power factor of all loads the user has not set. A load typed equal to the default counts as set.
7. **The registry** with these two inputs, and per input whether a larger value is laxer, stricter or neither.
8. **Proof:** all nine templates byte-identical when nothing is changed, apart from new keys; the seven tests listed in the spec; copy, export, import, snapshot and template creation carry the file.

### Traps

- **Two modules now hold source words.** #3297 put `gridspine/schema/sources.py` on master after the branch was made: seven words and its own `is_assumed`, for the campus file. `value_sources.py` has its own `is_assumed` and `from_word` knows neither `project`, `result` nor `calculated`: all three read "Source not recorded". Map the campus words onto the list before anything uses it, with a test over all of `sources.SOURCES`. "Result", "project" and an unknown word must each keep their meaning.
- **Parts of the spec are overtaken.** Its text still calls LOAD-PF-1 open and lists 1c, 2 and 2-14 as later PRs: they are merged. The table "What the code does today" is from 22 December. The default load power factor is now 0.98 for IT and 0.95 for others, and a load has its own "Power factor" field. The branch holds an older spec; keep the one on `claude/value-sources`.
- **The code's range wins.** A typed value replaces the profile's range only when that range is exactly `assumed`. For `code`, `extracted` and unknown words the smaller one governs, and the row says which.
- **GK corrected UX on one line:** the warning belongs on a value wider than the grid code's range, not on a narrower one.
- **Changed engine lines** that name a template or data centre word need `python -m smoke.template_names --write` from `pypsa-gui/backend`, with the reason in the PR. New functions may have to be listed in `test_switches_refusals.py`, `test_netcdf_lock_paths.py` and `test_ac_pf_no_stages.py`.
- **Slow tests.** The campus service and value mark files take about 30 minutes. Split file lists over several runs, and check that no list is empty: pytest then runs everything.
- **An OK does not carry over hand work.** Changes to the engine or to readers of uploaded files need GK GridSpine, GK app, UX, second pass and Security. Ask all five at once.

### Who to tell when PR 1a is on master

- The integrated design session: `calculated` is in `PROVENANCES`, so its own copy can go.
- The session of the integrated design pages: `value_sources.WORDS` is there.
- GridSpine 02+03, only if GK changed a mark.

### After PR 1a

1b (screens and exports), 6a, 2a, 2b, 3, 4 to 7a and 8, as in the spec. Also open: issues 01 and 02 in this folder.
