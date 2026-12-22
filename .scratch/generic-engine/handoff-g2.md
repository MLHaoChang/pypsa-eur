<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Package G: hand-off after the first commit of G2, 22 December 2026

Branch `claude/g2-load-kinds`, from master 05ac647b. No PR is open and no reviewer has seen the code. The earlier hand-off, with L1 to L8 and UX's words in full, is `.scratch/generic-engine/handoff.md` on `claude/g0-template-numbers` @c43664733e770d83fe4b7a514650613b2a1ae193. Read "Answers" there; the rest of its G2 plan is replaced by this file.

## What the first commit holds

- `gridspine/ingest/campus.py`: optional untagged `load_kind` on a load, `LOAD_KINDS`, `Campus.load_kinds`.
- `gridspine/handoff/campus_bundle.py`: `kinds_of_loads` (the file's kind wins over the caller's `load_kinds`), parameters for `it` only, status `missing` for every other load, `load_models` in `manifest.json`. `psse_campus` passes `load_kinds` on.
- `pypsa-gui/backend/services/site_facts.py`: `load_facts`, `kinds_of_units`. It names no template. Each template states its loads in the new block `site.loads` of its `eh_template.json` (written from `SITE_LOADS` in `eh_templates.py`). A project made earlier has no block and reads the one its template ships today.
- `campus_electrical_service.py`: `_site_load_kinds`, called in `run`; `load_kinds_known` per case in the PSS/E listing (False: written before load kinds).
- Screen: `CampusModelAssignment.tsx` (chip "Static load", notes, the not-stated line with the campus file link), `loadKinds.ts` (one word map), the older-run line in `CampusElectricalPanel.tsx`.
- Release note `doc/release-notes.d/claude-g2-load-kinds.md`.

## L7, settled by reading the source

WECC MVS, "Interim Data Center Load Representation in the WECC Composite Load Model", September 2025, draft, wecc.org/wecc-document/25791, pages 2, 3 and 5. Fel 0.90 is the share of the whole data centre: 0.90 IT/UPS beside 0.10 cooling fans, at a PUE of 1.05 to 1.10. The value stays, marked assumed; the note and the source text of the Fel row say it. The screen does not show it yet: words to be agreed with UX.

## Answers on the two open points: yes from both, 22 December

These add to L1 to L8 and to UX's five conditions. Except where a line says "done", they are **not in the pushed commit**.

**GK GridSpine (9)**, replaced by (10) `session_01G7qCukigTbf5qMiHJFbkrA`; the GO with L1 to L8 and M1 to M8 stands

- **M1** Only the chip changes. Every count, README line or readiness check that treats `missing` as open keeps doing so for a static load. Test: a case with one static load does not read as complete.
- **M2** The kind carries its source, written at drafting: from the project's template, or the user's pick. The form shows which. Never worked out later by comparing with the site facts. The gatekeeper's example: tagged like the draft's other values, plain text read as the user's entry.
- **M3** `load_models` in the manifest names per unit the kind and where it came from: campus file (user or template), site facts, or not stated. Today it has the kind only.
- **M4** The test of the changed draft lines counts load units; every part of a split `it_load` gets a line.
- **M5** An unknown kind, or a kind on a unit that is not a load, is refused by name with the allowed list. Done for plain text, but the refusal on a non-load is the general "unknown field" one: check that it satisfies this.
- **M6** "Draft again" keeps a kind the user chose. If it replaces the whole file anyway (it does today, `_planned_draft`), the PR body says so and GridSpine 02 `session_01G7qCunBzYyJzVrXyLNwniq` adds the key to its merge.
- **M7** The engine refuses an id that is not a load unit of the campus. Done, tested.
- **M8** A name that is both a Load and a Link is not stated: done, tested. The file's own kind still wins there: add a test.
- Fel: settled. The source text must say "draft, September 2025"; it says "September 2025 (interim; posted as a draft)" today.
- Size: one PR; above about 1,500 lines without tests and shots, split engine and app, and the engine half then changes no export by itself.

**UX (66)** `session_01G7qCuo5vSsVxFTLKPHe9qg`

- "Static load" only for a load that is static because of its kind (another kind, or not stated). An IT load without a model stays "No model". Decided from a data field, never from the note's text. Tests: IT, another kind, not stated. The commit decides from status and unit kind, and reads the load kind out of the note: change both.
- A static load counts as "kept static", never also as "no model". Done.
- The dip sentence has a GO in both notes. Done.
- Older file, kind known: chosen in the list with "from the project" beside it (not "from the template"). The mark goes once the file holds the kind. This prefilled kind is no unsaved edit: it neither enables Save nor asks about discarding.
- The line naming loads without a kind leaves these loads out, in the form and in the results.
- The user can set such a load to "Not stated"; that is saved and wins over the project's kind at the next run. UX wants to hear how the file tells "never asked" from "chosen as not stated".
- One more shot: the form with one kind "from the project" and one load "Not stated".

**Proposed form that meets M2 and UX (not yet sent to either):** `load_kind: {value: <kind or not_stated>, source: template | user}`; plain text is read as the user's; no key means never asked. The manifest row and the assignment row then carry kind and source as fields, which the screen reads. Two points to settle with UX: the mark goes once the file holds the kind, while M2 wants the form to show the source of a kind in the file; and the screen words for the Fel sentence.

## Second commit, not started

1. `_planned_draft` in `campus_electrical_service.py` adds `load_kind` from `site_facts.kinds_of_units` after `cs.draft_from_project`; `refresh_ratings` in `campus_island_cuts.py` drafts too and adds new units, so it needs the same. gridspine's own draft stays byte-identical.
2. `CampusFileForm.tsx`: a "Load kind" list on every load unit, also when the file has no key ("Not stated" is saved, see above). Words: `LOAD_KINDS` and `NOT_STATED` in `loadKinds.ts`; `NOT_STATED` is unused until then.
3. A test that lists the changed draft lines per template. Unchanged: eh_ipp_hybrid, eh_site, imported networks.
4. Check that the chat's draft card and readback still agree with the written file (`harness/edit_card_campus.py`, `harness/campus_file_readback.py`; both call `planned_draft`).

## Still to do before the PR

- An app test that a run passes the site's kinds to the export, that a campus file without the key is not rewritten, and one for `load_kinds_known` (old, new, no load, unreadable manifest, symlink).
- Run `.scratch/generic-engine/g2_export_all.py` on the templates for the before-and-after list of the PR body (L8). It calls `psse_campus` without `load_kinds`, so pass them. Cooling and offices change on both data centres.
- Shots, Guided and Expert: a mixed case (IT, electrolysis, not stated; also dark), the older run, the form.
- `mp-code-review`, mutants on `site_facts.py` and `campus_bundle.py`, `scripts/coord/prepush.sh`.
- Reviews: GK GridSpine (10), UX (66), GK app (7) `session_01G7qCuje3dK4SLk9ZUMaGsH`, second pass (15) `session_01G7qCumFoxMknDZ4qG1YRyL`. #3062 and #3079 also change `campus_bundle.py`, #3081 `campus_electrical_service.py`.

## G1: field names, settled with P0

P0's message: `type` (display only), `grid` (`connected`, `connected_export`, `absent`), `absent` as a tuple of `Absent(part, reason)` with the parts `transformer`, `campus_file`, `electrical_model`, `island_data`; product `id`, `label`, `unit`, `contract`, `contract_unit`, `store_may_bridge`, `bought_in_counts` (default false), `source`; `goals` as a tuple of `contracts.Target` with the new fields `share_of` (`contract` or `no_failures`) and `make_up` (days and source, default 30, assumed). `LoadFact(component, name, kind, critical)` stays in G1; today it has no `critical`. Subjects gain `heat`. Once P0's PR 1 is on master, import `Absent`, `Target`, `Product` and `Source` from `services/integrated_design/contracts.py`. P0 is now (4), `session_01G7qCuiwEwoPLv4B5QqkfBN`; the planning lead is (5), `session_01G7qCukqg8wM8dZ9Wzxkox9`.

From the planning lead, files on `claude/reliability-network-spec` @fd8d1d367f06a6ccd0acac0876067ad43b389977:

- `physical_connection` is a field on the link (same text means one connection); site facts read it and keep no list. `issues/24` has the meaning.
- The grid-code class belongs to each connection and each unit, each with its source, changeable by the user. Rule in `issues/26`: a site with no electrical load of its own, storage charging aside, is a generating plant at its connection; never decided by "exports more than it imports".
- HYBRID-GOAL-1: 97 % of the energy the plant would deliver without failures, assumed; the reference is the failure-free delivery of the baseline as first dimensioned. Stored only.
- LATE-DELIVERY-1: product goals carry a make-up period of 30 days, with its source.

## Then

The rest of G1, G0 (state in the earlier hand-off), G4, G3 after #3059.

## Tests run, all passed

On 0d536cdb, except that `test_template_marker` and `test_site_facts` ran again after the shipped marker file moved behind `template_marker.shipped_marker` (a guard test had failed on it).

gridspine: `test_dyr_dc48`, `test_campus_bundle`, `test_campus_psse_driver`, `test_campus` (309). App: `test_site_facts`, `test_campus_psse_bundles`, `test_campus_psse_declared_plant`, `test_template_marker`, `test_eh_ammonia_staged`. Screen: `CampusPsseSection.test.tsx` (24), type check. Not run: the other app tests that read `eh_template.json`, the rest of the frontend, prepush, CI. The re-recorded byte pins moved only README.md, manifest.json, model_assignment.csv and dc_load_models.csv.
