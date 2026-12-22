<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Package G: hand-off with G2 built, 22 December 2026

Branch `claude/g2-load-kinds`, master 0f35efbb merged in (one conflict in `campus_bundle.py`, resolved by hand). No PR is open. L1 to L8 and the state of G0 are in `.scratch/generic-engine/handoff.md` on `claude/g0-template-numbers` @c43664733e770d83fe4b7a514650613b2a1ae193.

## What is built

- **Campus file**, load units only: `load_kind: {value, source}`. `value` is one of eight kinds or `not_stated`; `source` is `template` or `user`. Plain text is read as the user's. No key: nobody was asked. `not_stated` from a template, an unknown value or source, an extra key, and the key on another unit are refused by name (`gridspine/ingest/campus.py`, `_load_kind`).
- **Hand-off** (`campus_bundle.kinds_of_loads`): the user's kind wins; the site fills a load without a key; a template's kind that the site now contradicts is not used, and neither is the site's. Only `it` gets parameters.
- **Manifest** `load_models`: `{load_kind, kind_source: user | template | site_facts | null, model}`, and `contradicts: {campus_file, site_facts}` in that one case.
- **App** (`campus_electrical_service.py`): `state_load_kinds` writes the site's kinds into drafts, also in `refresh_ratings`; `site_load_kinds` in the state (by element name, cached per network version); the listing gives each load row `load_kind`, `kind_source`, `contradicts`, and `not_recorded` for an older case.
- **Screen**: "Load kind" list on every load, "from the project", "the project now says Cooling", "Keep IT"; the result notes and the two lines under the list.

## Reviewers' answers

- **GK GridSpine (12)** `session_01G7qCujzn3gxLA6b6KvCYQb`: GO for the file form and the manifest, with four conditions: (1) contradicted template kind not used, a test each; (2) no reader of `source` in the campus file takes "template" for a user's entry or a cited source, list the readers, the file survives a save from the form; (3) an older case says "not recorded", never "not stated"; (4) the three ways to have no kind stay apart up to the screen. All four are built and tested. The list of readers for the PR body: `ingest/campus._tagged` (the value list `params`, which has no load kind), `campus_island_cuts.refresh_ratings` (named rating fields), `campus_island_tuning` (named control fields), the form's `Tagged` (load kind now has its own field), the chat's save card (shows the changed text). I found these by grep; check the list.
- **UX (68)** `session_01G7qCujqkKtcD8jjoJiBoJm`: GO on all words, all built. "Same amber as the line of case A": the line of case A was grey, so both lines are now `text-warn`. Tell UX.
- Neither has seen the code.

## Before and after, per template (exported with `g2_export_all.py` on this branch)

Before (master 05ac647b): every load below was in `dc_load_models.csv`.

| Template | Now with IT parameters | Now static |
|---|---|---|
| eh_datacenter, eh_datacenter_staged | it_load | cooling, offices |
| eh_microgrid, eh_microgrid_staged | none | residential, hospital_load |
| eh_h2_hub | none | electrolyser, process_load |
| eh_h2_hub_staged | none | electrolyser, electrolyser_new_2035, process_load |
| eh_ammonia_staged | none | electrolyser, electrolyser_new_2030, electrolyser_new_2035, haber_bosch, process_load |
| eh_concentrator_staged (first period) | none | crusher, mill_1 to mill_3, flotation, flotation_2035, site_services |

eh_ipp_hybrid has no load. Its export was refused: the reloaded network counts as not solved (objective about 0). Not looked into. eh_site was not exported; `test_site_facts` shows both its loads as not stated.

## Tests

Passed on the state of the last-but-one commit or later: `test_dyr_dc48` (209, the last one after a fix of its own), `test_site_facts`, `test_campus_load_kinds` (all, in parts), the frontend files CampusFileForm, CampusPsseSection and CampusElectricalPanel, `tsc`.

**Not confirmed:**
- The manifest pins in `test_campus_bundle`, `test_campus_psse_driver` and `test_campus_psse_declared_plant` were re-recorded from the test output (only `manifest.json` moved) and not run again since.
- `test_campus_psse_bundles` was cut at 110 s after 9 passes and changed since. The three backend test files were reformatted by ruff after their last run. CampusElectricalPanel's tests did not run after the last word changes.
- `prepush.sh` was stopped early. Its ruff step fails on `.scratch/generic-engine/g2_export_all.py` (28 errors): clean the script or drop it.

## Next

1. Run the tests above, then the whole `prepush.sh`.
2. Shots (small copies only), Guided and Expert: the mixed case (IT, electrolysis, not stated; also dark), the older run, the three cases A, B and C together, the form with one kind "from the project" and one "Not stated", the form with the warning and "Keep IT"; one of the last two groups dark. Model: `frontend/scripts/dc10a-sheet-shots.mjs`, which mocks the state and the `/psse` listing. In a worktree, link `frontend/node_modules` to an installed copy.
3. `mp-code-review`; mutants on `site_facts.py`, `campus_bundle.py`, `ingest/campus.py` and the service, in a separate worktree, since they change the source while they run.
4. The PR: one, as the diff is about 550 lines without tests, scratch and template data. Its body has the table above, the readers of `source`, and that "Draft again" still replaces the whole file, the user's kind included. GridSpine 02 `session_01G7qCuj9ozngtj74JpwBhQU` adds `load_kind` to its merge: keep it when its source is `user`, else take the draft's. It has not been told yet.
5. Second pass (16) `session_01G7qCumiRrvodJQyEsPM9MB`. #3081 also changes `campus_electrical_service.py`.

## G1: field names, settled with P0

P0's message: `type` (display only), `grid` (`connected`, `connected_export`, `absent`), `absent` as a tuple of `Absent(part, reason)` with the parts `transformer`, `campus_file`, `electrical_model`, `island_data`; product `id`, `label`, `unit`, `contract`, `contract_unit`, `store_may_bridge`, `bought_in_counts` (default false), `source`; `goals` as a tuple of `contracts.Target` with the new fields `share_of` (`contract` or `no_failures`) and `make_up` (days and source, default 30, assumed). `LoadFact(component, name, kind, critical)` stays in G1; today it has no `critical`. Subjects gain `heat`. Once P0's PR 1 is on master, import `Absent`, `Target`, `Product` and `Source` from `services/integrated_design/contracts.py`. The fields are fixed: `session_01G7qCuk7z95TmMCjNFNnQgm` wrote on 22 December that GK A2 (14) confirms them on #3098, head 0bd2bdb02480284a6841c154b2b148724315f319 (I have not compared them with the names above). Two checks follow there, with no field change.

From the planning lead, files on `claude/reliability-network-spec` @fd8d1d367f06a6ccd0acac0876067ad43b389977:

- `physical_connection` is a field on the link (same text means one connection); site facts read it and keep no list. `issues/24` has the meaning.
- The grid-code class belongs to each connection and each unit, each with its source, changeable by the user. Rule in `issues/26`: a site with no electrical load of its own, storage charging aside, is a generating plant at its connection; never decided by "exports more than it imports". A class calculated from data is never written into a draft as the user's choice.
- HYBRID-GOAL-1: 97 % of the energy the plant would deliver without failures, assumed; the reference is the failure-free delivery of the baseline as first dimensioned. Stored only.
- LATE-DELIVERY-1: product goals carry a make-up period of 30 days, with its source.

## Then

The rest of G1, G0 (state in the earlier hand-off), G4, G3 after #3059.
