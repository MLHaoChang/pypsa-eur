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

## Asked, no answer yet

One message each to GK GridSpine (9) `session_01G7qCunJt3QEuSrQaq8jNCQ` and UX (66) `session_01G7qCuo5vSsVxFTLKPHe9qg`:

- (a) engine `missing`, screen "Static load", with one more sentence in the note: "The case does not show how it rides through a voltage dip." The first commit already does this.
- (b) the campus file form shows "Load kind" on every load, and the draft writes it where the site states it, as a second commit with the changed drafts listed.
- To UX also: for an older campus file the form shows the known kind already chosen, with "from the template" beside it, and writes it on the next save.
- To the gatekeeper also: L7 above; the app resolves component and name to campus unit ids, so the engine takes `{unit id: kind}`.

## Second commit, not started

1. `_planned_draft` in `campus_electrical_service.py` adds `load_kind` from `site_facts.kinds_of_units` after `cs.draft_from_project`; `refresh_ratings` in `campus_island_cuts.py` drafts too and adds new units, so it needs the same. gridspine's own draft stays byte-identical.
2. `CampusFileForm.tsx`: a "Load kind" list on every load unit, also when the file has no key ("Not stated" removes the key). Words: `LOAD_KINDS` and `NOT_STATED` in `loadKinds.ts`; `NOT_STATED` is unused until then.
3. A test that lists the changed draft lines per template. Unchanged: eh_ipp_hybrid, eh_site, imported networks.
4. Check that the chat's draft card and readback still agree with the written file (`harness/edit_card_campus.py`, `harness/campus_file_readback.py`; both call `planned_draft`).

## Still to do before the PR

- An app test that a run passes the site's kinds to the export, that a campus file without the key is not rewritten, and one for `load_kinds_known` (old, new, no load, unreadable manifest, symlink).
- Run `.scratch/generic-engine/g2_export_all.py` on the templates for the before-and-after list of the PR body (L8). It calls `psse_campus` without `load_kinds`, so pass them. Cooling and offices change on both data centres.
- Shots, Guided and Expert: a mixed case (IT, electrolysis, not stated; also dark), the older run, the form.
- `mp-code-review`, mutants on `site_facts.py` and `campus_bundle.py`, `scripts/coord/prepush.sh`.
- Reviews: GK GridSpine (9), UX (66), GK app (7) `session_01G7qCuje3dK4SLk9ZUMaGsH`, second pass (14) `session_01G7qCukauPd98ULVQMoALzN`. #3062 and #3079 also change `campus_bundle.py`, #3081 `campus_electrical_service.py`.

## G1: field names, settled with P0

P0's message: `type` (display only), `grid` (`connected`, `connected_export`, `absent`), `absent` as a tuple of `Absent(part, reason)` with the parts `transformer`, `campus_file`, `electrical_model`, `island_data`; product `id`, `label`, `unit`, `contract`, `contract_unit`, `store_may_bridge`, `bought_in_counts` (default false), `source`; `goals` as a tuple of `contracts.Target` with the new fields `share_of` (`contract` or `no_failures`) and `make_up` (days and source, default 30, assumed). `LoadFact(component, name, kind, critical)` stays in G1; today it has no `critical`. Subjects gain `heat`. Once P0's PR 1 is on master, import `Absent`, `Target`, `Product` and `Source` from `services/integrated_design/contracts.py`. P0 is now (4), `session_01G7qCuiwEwoPLv4B5QqkfBN`; the planning lead is (5), `session_01G7qCukqg8wM8dZ9Wzxkox9`.

From the planning lead, files on `claude/reliability-network-spec` @fd8d1d367f06a6ccd0acac0876067ad43b389977:

- `physical_connection` is a field on the link (same text means one connection); site facts read it and keep no list. `issues/24` has the meaning.
- The grid-code class belongs to each connection and each unit, each with its source, changeable by the user. Rule in `issues/26`: a site with no electrical load of its own, storage charging aside, is a generating plant at its connection; never decided by "exports more than it imports".
- HYBRID-GOAL-1: 97 % of the energy the plant would deliver without failures, assumed; the reference is the failure-free delivery of the baseline as first dimensioned. Stored only.
- LATE-DELIVERY-1: product goals carry a make-up period of 30 days, with its source.

## Then

The rest of G1, G0 (state in the earlier hand-off), G4, G3 after #3059.
