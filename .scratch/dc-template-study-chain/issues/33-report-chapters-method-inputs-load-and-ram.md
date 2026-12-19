<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 33 Report chapters: method, inputs, load and RAM

Status: done
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B + GK A (numbers)
Blocked by: 01, 05, 07, 16
Size: L
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

New chapters in `services/reports/chapters.py`, following the existing payload, table and disclosures pattern: method and stage pipeline, inputs and assumptions (from 05), high-resolution load and BESS requirements (07), time base and fidelity (10, 12), RAM (RBD, FMECA, SPOFs), and limitations (auto-listed from skipped or not-run stages and assumed rows). The PDF goes through `pdf.py`.

## Acceptance

- Each chapter states "not established" when its source is missing
- `number_audit.py` passes
- Parity with the UI figures

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/reports/chapters.py`, `assemble.py`, `default_template.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

GK B (101) plan GO for PR2, 2026-12-17: route extraction keeps bytes and guards (pinned by the route tests and a chapter-vs-route canonical parity test); both chapters display-only with the hash equal across probe states; only a current smoothing run prints numbers, an epoch change mid-read reads not established; BESS line worded as "not reported here yet", wired by a follow-up on #2829; unreadable sources tested through the real file; narrow warning-logged excepts.

GK A (57) plan GO for PR2, 2026-12-17: R1 numbers outside the hash print the run id and say they are not covered by the staleness check; R2 only DC 07's own `current` state prints, every other state names itself; R3 values print as stored (`repr`), never re-rounded; R4 the assumptions route stays byte-identical; R5 the DC 19 follow-up reads the stored table as-is (schema 1) and prints its `notes`, group `note`, `indicative` and `verdict_note`; R6 mutants table in the PR body.

GK A (59) plan GO for PR4, 2026-12-18 (conditions, verbatim from GK A (43) record):
G1 Freshness bracket: after the read, re-resolve the context and compare its identity (`is`) as well as network_revision. A swap replaces the object (GK A (58) ruling 2, #2847 T1b). Test a context swap at the same revision: it must read busy.
G2 Sidecar digests: writes to adequacy_common_cause.json and adequacy_maintenance.json don't move network_revision. Hash each file's bytes before and after `_fmeca_payload()`. A changed or appeared/vanished file reads busy and shows no figures. Test it with a write injected during the read.
G3 Except order: if FmecaRefusal subclasses ValueError, catch it first. Test that a FmecaRefusal reads "refused" with its message, not "unreadable". No `except Exception`.
G4 "unreadable" user text names what can't be read, never the Python class name. Logs may carry the class name.
G5 The identity line: run identity plus "not covered by the staleness check". Report text cites no GK or ruling reference.
G6 The maintenance note from #2853: print `maintenance_note` as stored if the key is present, under its own label, and never require it.
G7 Evidence hash: pin it byte-equal with a literal computed on master for a fixture without the chapter.
4th source (scenario_bundle_ram.json): not in PR4; follow-up.

PR4 (#2863), 2026-12-18: the RAM chapters are in (study_ram_rbd, study_ram_fmeca, study_ram_spofs; display-only, live read of the worksheet payload, bracketed by revision, context identity, sidecar digests, solver config and sweep record). Chapters now in the report: method, inputs, time base, load, RAM x3, limitations. Left in this issue (Status stays ready-for-agent):
- BESS requirement rows in the load chapter: wait for #2840 (DC 19 PR2) to merge; read schema 1 only, any other value named "unknown", never start a job or recompute, no persisted record reads "not established".
- The study-chain RAM stage record (`scenario_bundle_ram.json`: run_id, artefact_id, target availability, floor, check) as a stored-run source for the RAM chapters: not in PR4 (GK A (59)); follow-up.
- Maintenance note from #2853 prints as stored when the worksheet payload carries `maintenance_note`; nothing to do here once #2853 lands, beyond a check that its key name is `maintenance_note`.

PR5, 2026-12-19: the stored BESS requirement rows are in the load chapter (schema 1 only), the study-chain RAM stage record prints in the RBD chapter, and `maintenance_note` is confirmed and tested as stored. Chapters in the report: method, inputs, time base, load (with BESS), RAM x3 (RBD with the stage record), limitations. Status done.
