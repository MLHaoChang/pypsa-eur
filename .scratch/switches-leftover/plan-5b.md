<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan 5b: harmonics, filter and sub-synchronous screens for a campus with switches

Status: needs-triage (plan for GK GridSpine; no code yet)
Read against master 01dbd662b0 by session_01G7qCuk8xvhhwBkrQwSDUeG. No file of #3256, #3272 or #3336 except the `CLOSED_PARTS` line and the switch test tables.

## Slices (each about 800 lines or fewer without tests)
**5b-1** impedance scan, filter design, emission. **5b-2** sub-synchronous scan and the unit interaction factor. The island part of `ssti_uif.islands` keeps its `refuse_built` until 5d.

## What is wrong for switches today (found by reading, not yet by test)

| Place | Today | With 5b |
|---|---|---|
| `harmonic_scan.poc_component`, `subsync_scan.z_poc` | own search over cables and transformers; a closed switch is no connection | buses joined by closed switches (`static/switches.joined`) share one row of the matrix: exact, no small impedance. One helper for both modules |
| `harmonic_scan.z_poc` | a shunt, filter or grid on a bus the PoC does not reach is left out silently | named in a note: "<names> at bus <b> have no connection to the PoC in this switch position and are not in the scan" |
| `filter_range` (:234) | a bus without a path gives NaN and its injection drops out silently | named in the same words; nothing else changes, since a unit without supply injects nothing |
| filter candidates (`campus_study._trafo_z`) | finds the PoC transformer by bus number, so with a closed coupler no filter is tried | by joined node; a candidate bus without a path is refused by name, never scanned as "no change" |
| emission `harmonics_campus` | reads no bus: a unit on a board without supply still emits | stays counted (the summation law only rises, and another position may connect it), with a note naming the unit and its bus |
| `subsync_scan.judge`, `ssti_uif.judge` | a NaN margin reads "clear" | "not evaluated", with the reason. If this moves a template figure, it comes to the coordinator as old and new first |
| `ssti_uif.campus_uif` | fault level NaN at a dead bus raises; a machine on a dead board still counts in the plant sum | row "not evaluated: no supply in this switch position"; the plant sum takes only machines with supply and names the others |
| `campus_study` far-side rows (:2616) | "clear" for a bus with no series crossing | unchanged where the bus has supply; "not evaluated" where it has none |

## Switch positions (the ruling I need)

A resonance and a unit interaction factor depend on the position: a closed coupler halves the transformer path and brings a generator nearer to a converter. A verdict from the normal position alone is not a proven pass for a campus that is built to change position.

- **(a, recommended)** scan the normal position and every position the interlocks allow with one operation (`allowed_positions(max_operations=1)`, called once per study, never per hour), each with every capacitor state and grid case. Rows get the column `position` (only when the campus has switches); the envelope and the verdict are the worst over the positions and name the one that decides. A limit on positions x capacitor states (from measured time, in the PR); above it the verdict reads "not judged: n of m switch positions are not scanned". Positions with two or more operations: named as not scanned, and then no verdict better than "check".
- **(b)** normal position only; the verdict can never read better than "check", with the sentence "judged in the normal switch position only". Smaller, but every campus with switches then reads "check".
- **(c)** normal position only and a plain pass with a ledger line. I advise against it: it is a pass that is not proven.

The unit interaction factor follows the same ruling; it uses `campus_fault_levels` per position, which already reads switches.

## Opening the studies

`SWITCH_READERS` gets `harmonic_scan`, `harmonics_campus`, the filter drivers and (5b-2) `ssti_screens_campus`; `refuse_built` leaves `campus_cases` and `campus_uif`; "harmonics" (5b-1) and "sub-synchronous screens" (5b-2) leave `CLOSED_PARTS`, so the sentence at the top of the results names fewer studies. A result stored as "Not calculated" reads out of date and is run again. `series_caps.series_branches` keeps refusing a closed switch directly across a series capacitor.

## Tests (written first, each seen failing)

- Two boards, each with a transformer, coupler closed: the impedance at every order equals the same net drawn with one bus (to 1e-9). Coupler open: equals the net without the second board, and the capacitor bank on it is named.
- A resonance that only the closed coupler brings within the clearance: the verdict fails and names the position (a); with the coupler never allowed closed by an interlock it does not.
- Transfer switch: both contacts never joined; the two sources never in one scan.
- Filter: a candidate at the compensation bus behind a closed coupler is tried; one on a dead bus is refused by name.
- Emission: unit on a dead board counted and named.
- UIF by hand: one generator and one converter on two boards, coupler open and closed, against the formula; dead board: "not evaluated", never 0 or "clear". NaN margin in both judges.
- Limits just under and just over. The tables in `test_switches_campus.py`, `test_switches_refusals.py`, `test_switches_study.py`, `test_campus_switches_run.py`. Mutants on the changed modules.

## Figures of the templates

Without switches none may move (S10): sha256 of the scan, envelope, resonance, filter, emission and screen files of the nine campus templates before and after, in the PR. The two NaN rules above are the only lines that could touch a campus without switches; the table shows whether they do.

## Left out
Positions with two or more operations; island sub-synchronous rows (5d); PSS/E and EMT files of the filter (5e).

## Comments

### GO of GK GridSpine, 31 December, on 236622aec8 (read as a plan, no code run)

Positions: (a), changed in two points. The positions come from `positions_with_one_out`, not `allowed_positions`: with two feeders and a coupler, two of three closed, the coupler closes only while a transformer is out, and that element is out in the scan too. One operation is the fallback, not the rule, as in `campus_sc.fault_positions`: up to the limit every position is scanned and a plain pass is possible; above it the normal one and those with one operation, the rest named, verdict "not judged: n of m". One helper for both studies.

Conditions:

1. A flag or fail in a scanned position stands, however many are left out. Order: fail or flag, not judged, check, clear or pass; also in `campus_uif`'s overall verdict, where a "not evaluated" row would read as clear today.
2. The limit counts scans (positions x capacitor states x grid cases), never seconds.
3. `plant_mva_by_bus` sums converters per bus: with a closed coupler `S_plant` is the sum over the joined buses. Test by hand: two converters that clear alone and flag together.
4. A filter is judged over all positions: it solves the resonance only when every scanned position passes with it; where its board has no path to the PoC it has no effect. Its range is the worst over the positions, and its row names the position.
5. A position in which nothing of the site is connected to the PoC is named and neither fails nor holds back the verdict. Only that case: otherwise a part without a path is named and the rest judged.
6. Emission: a unit without supply in the normal position counts when some allowed position supplies it and not when none does; both named. If the limit is exceeded only because units count that no single position connects together, the row says so and stays a fail.
7. A capacitor bank without a path in a position is no state there; state labels stay unique per position.
8. The column `position`: every reader of the scan, envelope, resonance, filter and UIF tables (report, workbook, chat, packs, scorecard, page) either groups by it or takes the governing row. The packs keep refusing until 5e.
9. A NaN margin or factor is "not evaluated" with its reason in both judges, also without switches; `None` stays "check". `band_clear`, `resonance_free`, `band_limits` and the scorecard must not take "not evaluated" as clear; a test for each.
10. If the NaN rule changes a stored verdict, that result reads out of date, and only that one. The deciding modules are in the rules digest.
11. Joined buses: a transformer or cable with both ends on one joined node is left out and named. Phase shift and base voltage come from the element, not from the node's first bus.
12. `series_caps.series_branches` refuses a closed switch across a capacitor per scanned position; that position reads "not judged", the study does not stop.
13. The island part keeps its refusal; the UIF result says the island rows are not calculated, and the overall verdict does not read clear for the island.
14. Without switches: the table of hashes over the nine templates; old and new figures to the gatekeeper too if the NaN rule moves one.
