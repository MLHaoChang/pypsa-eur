<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 Four panels do not say that the flow behind them is out of date

Status: ready-for-agent
Size: S
Review: GK B + UX
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/E/test_e3.py`, `test_e4.py`, `test_e7.py` (the SCUC case uses a placeholder record)
Related: ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/15

## What

After a value edit the energization timeline and cooling plant say `fresh`, because they compare table shape only. `/results/scuc` ("Cover the loss of a unit") sends no out-of-date header. After a grid-code change the investment case applies the campus equipment with `stale` False.

## Fix and acceptance

Use the flow's own verdict in the first three, and include `_grid_code_changed` in the fourth.

- [ ] Each reader says out of date after the edit, and not after an unrelated one

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/dc_energization_timeline.py:182`, `dc_cooling_plant.py:715`, `routers/scuc.py:33`, `services/campus_electrical_service.py:1910`

## Comments

### Gatekeeper, 2026-12-22: plan 09 + 16 is GO with conditions

MARK, do not refuse the build of a pack.

1. Missing files never read `present`. `ce._stale` returns False when the run manifest, the campus file or `network.nc` is missing, so "raises -> unavailable" does not cover it. Use the test `grid_readiness._campus_after_run` already makes (all three files exist, else unreadable), shared and not copied: a missing file reads `unavailable`, for GC-07 and GC-08.
2. A run with no readable `campus_profile_used.json` makes `_grid_code_changed` return False. In the pack that is unknown, not current: treat it as `out_of_date`, as `control_strategy.py:426` does, with its own sentence ("could not be compared with the project's grid code"), not "changed". The caption says which cause applies.
3. GC-07 (a) uses the same predicate as GC-08, grid code included. When (a) and (b) both hold, the tables stay withheld.
4. Section text in `pack.py`. With a source out of date, "Results and judgment" is not a plain `ok` with no note, and neither the note nor the callout says "not in yet" for a judgment that is withheld because it no longer matches its pack. Assert on the rendered .docx text and on the manifest.
5. The pack's `tables/*.csv` have no caption, so a marked table loses its mark when the CSV is used alone. Put an out-of-date line first in a stale source's CSV (precedent: `OUT_OF_DATE_EXPORT_LINE` in `resultsOutOfDate.ts`). A fresh pack's CSV, .docx text and manifest stay the same as master's, pinned by literals computed on master.
6. Timeline and cooling plant: `uncompared` must not stay `fresh`. The flow has its own word for it, and the standing ruling from #1170 says a check that compared nothing never reads fresh. Add a third `run_state` (for example `not_compared`), the two TypeScript types, and a short line on both screens. Test it with a network that has dispatch but no recorded solve.
7. The shared helper takes the context explicitly, reads `read_runs(ctx)` and runs inside the same lock or `ctx_read` as the figures it labels.
8. SCUC. The card does not read the header itself. It uses `useResultsOutOfDate`, fed by `noteResultsResponse`, where a 200 with the header sets `served = true` for the whole project. If the stale run kept no copy of its inputs, the other readers answer 204 and withhold, and your 200 would then make the Results band and the CSV export line say the last run's figures are shown. Prevent that, for example by following `routers/firm_power.py` (`_results_run()`, else `_not_solved()`) if the card still shows its out-of-date words, or by another route you choose. Test both cases: a stale run with a kept copy and one without. For `uncompared`, send `X-Results-State: unknown`.
9. Investment case. Test through the real route: a case computed fresh, then the grid code changed, then GET reads out of date and a new run leaves the equipment out with `campus_study_stale`. Cover both the least-cost and the joint-optimisation source. Update the `owner_assets_response` docstring, which says `stale` is False for the joint optimisation. In `financeModel.ts` the sentence names the grid code.
10. "Unrelated edit" is a named edit per reader: a commercial term for 3 and 4, and for 1, 2 and 5 a project file that none of the pins read. Undoing the edit reads fresh again for 3 and 4.
11. Killing tests: each condition above has a test that fails when its guard is reverted. The two assertions you change in `test_campus_judgment.py` (lines 384 and 521) assert `out_of_date` exactly, not "not pending".
12. List every consumer of `sources.read` and `feeds[].state` in the PR body: `pack.py`, `tracker._view`, the chat tool `grid_compliance_get` (passes the row through) and `GridComplianceSection.tsx`; the type in `api/gridCompliance.ts` needs the new value.

Name in the PR body as not covered, unless fixed: `campus_judgment.get_judgment`'s `run_stale` uses `_stale` only; `equipment_schedule.py:899` and `grid_risk_production.py:806` also use `_stale` without the grid code; a run from before `campus_profile_used.json` existed still gives its equipment to the investment case with no notice.

If GridSpine 01 merges first, re-run the readers' tests on the merged tree.
