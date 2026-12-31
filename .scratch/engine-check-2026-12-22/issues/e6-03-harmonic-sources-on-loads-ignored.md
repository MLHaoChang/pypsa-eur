<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-03 — Harmonic sources entered on loads and generators are dropped, and the check passes

Status: done (#3198); merged 2026-12-25, checked against master 2026-12-30
Rank: A
Area: E6

## What is wrong

`harmonic_units` reads Links only. Loads and Generators have the same harmonic source and spectrum fields, and the PowerFactory import fills them on loads. A source entered there is left out with no message, and if any Link has a source the rows still read "pass".

## Reproduction

`repro/e6/e6_01_03_card.py` (run from `pypsa-gui/backend` with `PYTHONPATH` = that folder and the repo root).

Data-centre template, 250 MVA at the PoC, plus a 1 MVA linear pump. By hand: h·S/S_sc per order, summation law, demand current 40 MVA. In %.

| Case | Row | Engine | By hand | Limit |
|---|---|---|---|---|
| 40 MVA six-pulse IT load | voltage THD | 0.0 pass | 35.9 | 3 |
| | current TDD | 0.0 pass | 33.8 | 2.5 |
| plus 20 MVA six-pulse generator | voltage THD | 0.0 pass | 43.2 | 3 |
| | current TDD | 0.0 pass | 42.2 | 2.5 |

Second route: `harmonic_units` returns the pump alone.

## Who sees it

Readiness card (two rows), campus harmonic and current screens, resonance scan, filter design, schedule.

## Line at fault

`gridspine/drivers/campus_study.py` 1103-1121 (`harmonic_units`).

## Fix

Read Loads, Generators and StorageUnits too. Until then, name each source left out and read `unknown`.

## Test

The template with a six-pulse IT load must not read pass. It fails today, so it stays out of the suite.

## Gatekeeper ruling (GK GridSpine (12), 2026-12-22)

GO WITH CONDITIONS.
QUESTION 1: A. Every load on an electrical bus without data blocks a pass; "linear" is the way to say that it emits none, and the result shows it as declared, not as known. #3121 brings load kinds of the site (`site_facts`). Use a kind for the wording at most ("IT load: usually emits harmonics"), never to let a load pass.
QUESTION 2
- Generators: name the synchronous ones (grid, gas, diesel, hydro, steam) and let every other carrier block, an unknown one included. A list of converter carriers would let a new carrier through.
- BATTERIES BLOCK TOO. Naming one without blocking is a false pass: a battery drawn as a Link blocks today, and the same battery must read the same as a StorageUnit. The user needs a way to answer it, so add the two fields and the rated MVA to StorageUnit in this PR. If that makes it too large, the battery still blocks and the fields come in your next PR, named in the text the user sees.
CONDITIONS
1. "Not built" is one rule: a unit at or below `P_TOL_MW` (1e-6 MW) emits nothing and is not listed. E6-09 (session_01G7qCuin8GtGXhoRscd86Hg) uses the same limit; share it.
2. Rated MVA of a load without one: "no input", as you say. If you derive it from peak MW and power factor instead, take the power factor from the function in `ingest/load_pf.py` (LOAD-PF PR 2) and mark the figure assumed.
3. The `generation` flag stays on the strict side: one flagged unit puts the whole connection point on the strictest limit row, as `current_tdd` does. Test a site with a load and a generator; the note names the generator.
4. A fail with some data missing stays a fail; a pass with data missing is "unknown". Test both, in the readiness card and in the campus tables.
5. Stored campus runs made under the old rule must read out of date, not "pass". Use a rule text in the run's record, as #3142 does with `FAULT_RULE`. Test with a run that has none.
6. The filter design with sources missing must say that it covers the known ones only; its size and price are not final then.
7. List every reader of `harmonic_units` and of its columns in the PR, with the study-chain quality check (`pq_check`, `pq_view`) and the DGS import, which fills these fields on Loads and Generators. Test an import followed by a screen.
8. Component and name together identify a unit in every table, the CSVs and the filter's record included.

## As built

`gridspine/ingest/harmonic_sources.py` lists the sources: loads, generators, storage units and Links that
convert to or from an AC bus. Beyond the ruling, sent to the gatekeeper with this PR:

- converting Links (electrolyser, fuel cell, DC converter) without inputs block too;
- a storage unit, and a converting Link that feeds the AC side, count as generation equipment;
- a unit declared linear needs no rated MVA; where the load current is summed from ratings, it is then unknown;
- a switched-off element is not listed; an extendable one before a solve counts as built;
- a filter designed with a source missing reads "unknown", so it is never chosen or priced.

Known limit: a load behind a converter that states its own source is counted with it, which overstates.

## Later rulings of GK GridSpine, 2026-12-22

- Links: every port counts, an empty carrier is AC, an AC-AC Link is listed only when its carrier names a converter. A synchronous carrier exempts only a Link that feeds the AC side.
- Generation flag: a battery that can feed the site and a Link that feeds the AC side count; a UPS does not, recognised by the island data's `kind: "ups"`; a battery that cannot discharge does not. Any built generation other than the grid sets the strict row and is named, gensets included. A genset that by a stated site fact never runs in parallel with the grid would not count; the app has no such fact yet, so every built genset counts.
- IEEE 519's note limits the generation equipment's own current. Applying its row to the whole connection point is our stricter reading: the row says so, shows the result on the ordinary row, and a filter bought only for this reading carries the words. The 2022 edition's 10 % rule is not built (from summaries, not checked).
- A built Store on an AC bus blocks a pass, says what to do, and counts as generation.
- A filter design with a source missing is never chosen, priced or exported. A set that fails for the known sources alone is rejected, since a missing source only adds current. One held by a resonance alone stays unknown.
- A load whose power is no number reads unknown.
