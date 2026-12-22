<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-11 — Four kinds of equipment never reach the investment case, and nothing says so

Status: needs-triage
Rank: B
Area: E6

## What is wrong

Each line the study buys does reach the investment case once: for all nine templates the sum agrees with the hand sum. But some equipment never becomes a line, and no list names it.

| Equipment | Schedule | Campus investment | Named as missing? |
|---|---|---|---|
| Transformer of a normally open connection (microgrid, 25 MVA, 33/11 kV) | no row | no row | no |
| Switchgear at a voltage the library lacks (220 kV PoC: both hydrogen hubs, ammonia) | row, "Not priced" | no row, not in "unresolved" | no |
| New cable that is not overloaded | priced | no row | no |
| Harmonic filter | priced, 18,920 EUR/Mvar | no such kind | no |

## Reproduction

Runs: `repro/e6/e6_p2_runs.py <out>` first (one campus study per template), with `PYTHONPATH` = `pypsa-gui/backend` and the repo root. Then `repro/e6/e6_09_10_11_schedule.py <out>`.

- **Transformer.** The library's 25 MVA unit costs 1,135,400 EUR; the microgrid's whole schedule shows 553,173 EUR. The page calls itself "every electrical asset".
- **Cable.** Hospital feeder at 5 km, not marked as existing: 286,500 EUR in the schedule, 0 in the investment. At the template's assumed 0.01 km it is 573 EUR.
- **Filter.** The 10 Mvar set of E6-06 is 189,200 EUR in the schedule and 0 in the investment case.

Second route: `campus_invest.py` makes a cable a need only above 100 % loading, and switchgear only when the library has the voltage; `IC_KIND` has no filter.

Related and known: the schedule's transformers differ from the bought ones (coherence 17 and the note on its row in the README); the missing 110/33 kV transformer of the concentrator, which IS named, is open PR 3127.

## Who sees it

Equipment schedule, campus investment, investment case (cost too low).

## Line at fault

`gridspine/static/campus_flow.py` 124 (`held_groups`); `gridspine/static/campus_invest.py` (needs for cables and buses); `pypsa-gui/backend/services/campus_electrical_service.py` 1630 (`IC_KIND`).

## Fix

List every asset of the single-line model. The open connection's transformer gets a row "not sized: the connection is normally open". A bus or cable without a purchase gets a row with its reason, in the investment too. A new cable is bought like a new transformer. The chosen filter becomes an owner asset, or the investment case names it as left out.

## Test

Every transformer, cable and bus of the campus file has a row in both tables. It fails today, so it stays out of the suite.
