<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Assumed SAGC limits, data-request answers, the data-centre create form

Status: ready-for-agent
Review: gatekeeper + UX 2; Security only if an upload route changes or a pack or route starts reading a new file
Owner decisions: SAGC-ASSUMED-1, DATA-ANSWER-1, DC-FORM-1 (22 December 2026; recorded in `docs/agents/owner-decisions.md` on PR #3044)

## The decisions

- SAGC-ASSUMED-1: data-centre studies may use the shipped "SAGC (limits assumed)" profile. Every result on an assumed limit says so: on screen in Guided and Expert, in the report and Excel, in the packs that leave the project and in the assistant's answers. A pass on an assumed limit is never shown as a plain pass.
- DATA-ANSWER-1: when an uploaded data-request answer is not in the model, its row says "not in the model yet", and the user decides when to rebuild. Nothing rebuilds by itself. The mark goes away once the model holds the value.
- DC-FORM-1: the form for a new data-centre project asks only template and location.

## Plan

Two PRs, tests first. No product code is written yet.

**PR 1: DATA-ANSWER-1 and DC-FORM-1** (branch `claude/dc-answers-form`)

1. New `services/study_chain/in_model.py`; `data_gaps._ledger_rows` adds `in_model` (true, false or null). `routers/study_chain.py::assumptions_payload` reads the network values inside its epoch loop and passes them to `project_rows`.
2. Show the mark in `AssumptionsBehindResult.tsx` (Guided `WhatWeAssumed`, Expert `AssumptionsTable`) and in the report (`reports/chapters.py::study_inputs_table`, `study_ram_basis` table).
3. `racks` joins `PATCH_KEYS` in `services/dc_load_update.py` and gets an editor on `DcLoadCard.tsx`; `layout` joins `FIELDS` in `services/dc_assumed.py`.
4. Take racks and campus layout off `DcLoadForm.tsx`. The create API still accepts both.

**PR 2: SAGC-ASSUMED-1**, after #3037 and #3078 merge (#3061 and #3064 also touch its files)

1. `services/run_actions.py::choose` and `unchanged` accept `sagc_assumed`; the rule text in `run_profiles.py` (`dc.gridcode.published`) follows.
2. "Pass (assumed limit)" on every surface, from one backend and one frontend helper. Known places: `GridReadinessScorecard.tsx` (`VerdictChip`, `AfterLine`), `CampusElectricalPanel.tsx` (PCC compliance), `AfterRunChecks.tsx`, `reports/chapters.py::grid_readiness_table`, `results_workbook/views_grid.py::_grid_code`, `harness/grid_readiness_calculations.py`, `services/grid_compliance/pack.py` (scope sentence). The PSS/E, EMT and PowerFactory packs are not checked yet.

## Findings for PR 1

- Rows to mark are those with a `status` (an answer), including one answered as `assumed`: the upload replaces the ledger value there too.
- Ledger fields that match the network column in the same unit on both shipped data-centre templates: `Bus.eh_sk_mva` MVA, `Link.efficiency` p.u., and on `Generator` `p_nom_mod` and `p_nom_max` MW, `fuel_price` "EUR/MWh fuel", `start_up_cost` "EUR per start", `p_min_pu` p.u., `ramp_limit_up` and `ramp_limit_start_up` "p.u. per snapshot", `mttr_hours` h, `outage_rate_value` "p.u. (FOR)", `inv_stack_lifetime` years.
- Fields that share a name with a column but not its meaning, so null: `fuel_curve_no_load`, `fuel_curve_slope`, `inv_stack_overnight` (a share against EUR/MW), fuel-cell `marginal_cost` in "EUR/MWh fuel" (the model divides it by efficiency), fuel-cell `efficiency` (text), `committable` (text).
- The ledger rounds some values to four decimals (0.9167 against 0.916667), so the tolerance has to allow that. A relative 5e-5 was the idea; not tested.
- A field with an hourly series in the network (`links_t`, `generators_t`) should give null, since the static column is then not what the model uses. Not built or tested.
- `target_lole_h` is read by `reliability_goal.effective_goal`, not from the ledger. `connection_ramp` is read through the study basis (`poc_ramp`) and `oscillation` through `grid_limits`; a user's own limit or a stored basis wins over the ledger, so compare with what the reader returns.
- `dc_assumed._legacy` needs a `layout` entry. `data_gaps._DC_FIELD_LABELS` needs "Campus layout". The layout changes the electrical studies but not the energy model, so its `moves_result` should be null rather than true.
- A `racks` list of the wrong length is refused by a model-level validator, so the error names `dc_load`, not `dc_load.racks`. Condition 6 needs the field named.
- `growth_placeholders._dc_load_of` puts back the whole earlier `dc_load` spec on undo, except the backup setting. By reading, a rack edit made after an undoable edit would be lost on undo; `layout` has the same behaviour today. Not reproduced.
- `DcLayoutSummary` ("Edit in Expert ›") sits below the card in `SectionView.tsx`, in Guided only. The `it_load` Properties drawer shows the card and the layout editor together, so the link is redundant there.
- Tests that cover the old form: `DcLoadForm.racks.test.tsx`, `DcLoadForm.layout.test.tsx`, `NewProjectWizard.templates.test.tsx` (lines 71-74), `test_dc_rack_breakdown.py::test_racks_cannot_change_after_creation`.

## Comments

### UX 2 on the plan (session_01G7qCukUNVLCJDPQrFiN2HZ): GO for PR 1

- "Not in the model yet" and "Not compared with the model": plain muted text or a keyed chip, on the row's own line, beside the edit link. Each clears when its condition ends.
- "Campus layout: one block (lumped campus)" with the Assumed chip: GO. Keep "(lumped campus)" only if the Expert editor uses "lumped" as its own label (it does: `LAYOUT_SOURCE.template`).
- Racks: "none entered" with no chip. A chip never sits on a value that is not known (rule bx).
- Layout editing: no second editor. Keep "Edit in Expert ›", on the layout row itself, on the Data centre card in Guided and Expert, with the Back pill named after the card.
- Shots, crops of the changed block at most 800 px: the slimmer form, the section 4 card, and the two rows before and after a value is set, in Guided and Expert. UX expected the card to show the template's rack numbers; the template has none, so say so with the shots.
- PR 2: keep the words "Pass (assumed limit)", in a new muted tone (neither green nor amber), added to the chip key on each surface, from one shared constant with a parity test.

### Gatekeeper on the plan: GO for PR 1 and PR 2, with these conditions (word for word)

Given by session_01G7qCumxooAXxJEpuVavFsu; the gatekeeper is now session_01G7qCuijwJRK9YxDZoVdeBo, which confirmed that they stand.

ANSWERS
A. Yes: a separate `limit_assumed`. When limit and input are both assumed, the words name the limit.
B. Yes: an assumed limit in any profile.
C. Yes: null, "Not compared with the model".

PR 1 (DATA-ANSWER-1, DC-FORM-1)
1. `in_model` is false only after a real comparison: a readable value, the same field and a known unit conversion. An unknown unit, text, NaN, or a model field derived from the answer (for example an annualised cost against an overnight cost) gives null, never false or true.
2. A row that names several entities ("a, b, c") is true only when all of them hold the value. A missing entity is false. Test both.
3. Read the network values inside the route's existing epoch loop, so a write during the read still gives 409 `network_busy`. Another project's open network is never compared: null.
4. The rows that count as in the model because the app reads the ledger directly are an explicit list. Each entry has a test that changing the ledger value changes what its reader returns.
5. The mark is never stored: the ledger bytes and `ledger_fingerprint` stay the same after a read. Test it.
6. `racks` changes no network series (`dc_load_profile._ROW_NOTES`), so it follows the `layout` rule: marker only, no undo step, no revision bump. Your plan says one undo step; drop that. null removes it. A list that does not match the phases is refused by field.
7. Adding `layout` to `dc_assumed.FIELDS` breaks `_legacy`: it reads `same[f]` for every field, and its KeyError is not caught, so a project with no stored list would fail on read. Add the entry, label and section, and test a project with no list, one with an old list, and a new one. An old stored list stays as it is, with no chip.
8. `test_dc_rack_breakdown.py` asserts that `racks` is not in PATCH_KEYS. Changing that is right; name it in the PR body.
9. Racks can be edited in the project in the same PR that takes them off the form.

PR 2 (SAGC-ASSUMED-1), after #3037 and #3078
10. The gates keep their rule. `run_gates._scored_problem` (D3) and `run_actions` (CT-5b) say that a block rule never passes on an assumed limit; it reads not evaluated, with its reason. The owner allowed the use and asked for the label, not a pass. So `choose` may accept the profile, and a run on it can end with block rules not evaluated. Pin that with a test. If you think that makes the feature useless, send it to the coordinator as an owner question; do not loosen it.
11. A pass on an assumed limit is not counted with the plain passes. Verdict values stay, but every count and sentence built from them separates the two: `summary`, `readiness_count` (before the run, after the run and `headline`), the Excel counts and the assistant's answers. Test one case with both kinds.
12. `choose` and `unchanged` accept `sagc_assumed` only when the stored project setting names it. The single-published-profile branch and the campus card's pick never reach it. An unreadable setting still refuses. Test each branch, and that another shipped profile is refused.
13. `rows_digest` is compared with stored run steps. Runs already stored must keep their digest: add the new flag only where it is true, with a pin test.
14. A stored row with `assumed` true and no `limit_assumed` reads "Pass (assumed)", never plain "Pass".
15. The surfaces are found by a sweep, listed in the PR body: every reader that shows or counts a pass, the PSS/E, EMT and PowerFactory packs included, each with a test or the reason it shows no verdict.
16. The transformer loading row is tagged `assumed` but its limit is the unit's own rating. It does not get the assumed-limit words (#1172, CT-5a).

UX needs to agree the words for PR 2. Send PR 2 to security only if a pack or route starts reading a new file.
