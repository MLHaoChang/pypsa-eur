<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Frequency cuts found for an earlier site are marked as old (E8-35)

Status: GO with the conditions at the end (GridSpine gatekeeper, 28 December, on bf4d0002ce)

A frequency cut is a minimum of inertia, headroom or droop gain that the campus run asks of the site's solve at one hour. Applied cuts are fixed numbers. When the site changes, they stay in force and nothing says so. Measured: load from 20 to 16 MW, battery stays at 382.9 MW and 47,642 EUR; a fresh start gives 262.5 MW and 35,602 EUR.

## What differs from the December plan

The December plan (`campus-joint-choice/plan-frequency-cuts.md`) left old cuts out of the solve. The coordinator's later rule is: mark them as old, offer a new search, take nothing back silently. So **old cuts stay in force and every result that rests on them says so**. With that, the two lists of inputs (a difference means "not used" / "used with a note") become one: any difference means "used with a note". E8-34 and E8-39 are not part of this PR.

## Change

1. **What the cuts were found for.** The loop writes `found_for` into `island_cuts.json`, made of four digests:

   | Part | Source | Covers |
   |---|---|---|
   | network | the input fingerprint that the solve records in `network.nc` (`assistant_solve_input_fingerprint`), read from the solve that the campus run stands on | snapshots, weightings, periods, load, availability and outage series, connection limit, units, typed sizes, prices, solver settings |
   | island | `island_config.json` | control modes, inertia, droop, scenarios, critical loads, UPS |
   | campus | the campus file without `p_mw`, `s_mva`, `e_mwh`, the fields the loop refreshes | nominal frequency, typed frequency data |
   | rule | the version of the frequency rules | a corrected rule |

   Solved sizes are in none of them, so the loop does not outdate its own cuts. The fingerprint's older recipes still match (`matching_input_fingerprint`, FP-OLD-1).

2. **Four states**, from one function: no cuts, found for this site, found for an earlier site, origin unknown (a file without `found_for`, or a digest that cannot be read). No repair of older projects (OLD-PROJECTS-1).

3. **The solve records what it rested on.** Beside its fingerprint, `network.nc` gets the number of cuts in force and their state at that solve. A cost result reads this record, so a copy, a scenario or an export keeps it. A solve without the record, in a project with cuts, reads "origin unknown".

4. **The label** stands on the cuts page, the Results page, the results workbook, the report, the investment case, comparisons and the assistant's answers about results. One sentence from the backend, used by all.

5. **A new search starts without the old cuts** (conditions f and g). When the state is "earlier site" or "unknown", the button reads as a new search and says beforehand that the old cuts are taken back.
   - The loop first solves and runs the campus without them. This round is not counted as a trial.
   - If that solve does not complete, the cuts file is put back byte for byte.
   - If the solve completes and the campus run fails, the saved design was made without cuts. The file then stays without them, and the message says so.
   - If the design passes without cuts, the loop ends there.

6. **An out-of-date campus run is refused at the start** (condition e), when the loop would apply its proposals directly. The new search of point 5 needs no such check, since it makes its own run.

## Not in this PR

- E8-34 (a failed trial leaves its cuts) and E8-39 (the result depends on the start).
- Taking old cuts out of an ordinary solve.
- GridSpine 02 will let the campus file follow each solve, units included. It must keep the campus digest free of what it writes itself; I do that there.

## Tests

- The finder's table: 16 MW after 20 MW reads "earlier site" on the cuts page and on each result; a new search gives the figures of a fresh start.
- The loop's own result reads "this site", also after a second plain solve.
- Load, snapshots, a droop value, the rule version and a price each make the cuts old. A project name and a map position do not.
- A file without `found_for` reads "origin unknown", and its bytes stay.
- First round fails to solve: cuts file as before. First round solves and the campus run fails: file without cuts, and the message.
- Each place of point 4 shows the sentence, and none does without cuts.

## The gatekeeper's answers and conditions (28 December)

Old cuts in force with a label: accepted, except for condition 1. One state for all differences: accepted, and the sentence names which part changed (project inputs, island settings, campus file, frequency rule).

1. **Time axis.** A cut names its hour by position. Record the snapshots and periods as a part of their own. If they differ, the cut stays in the file but the solve does not apply it; it goes through `not_applied` with its reason, and every result says how many were not applied. Tests: 1 h to 3 h; an axis shorter than the cut's hour.
2. **The fingerprint must not contain the cuts.** #3153 adds `solver.island.fingerprint_part` with the applied cuts and `island_config.json`. Take the digest without the island part, whichever lands first. Test: apply, solve, still "this site". The fingerprint of #3153 must follow the cuts that were used.
3. **Units the loop adds.** `refresh_ratings` adds units to the campus file; a trial that builds one must still read "this site". Leave the three sizes out only for units the refresh writes (those with a `pypsa_name`).
4. **Rule:** every rule the frequency summary records, not `RUNNING_RULE` alone (#3261 adds `EVENT_RULE`).
5. **When recorded:** from the inputs of the campus run that proposed the cuts. One `found_for` per file only while all parts are the same; the loop checks that before it adds cuts.
6. **No cause claimed.** An infeasible solve with old cuts in force names them as a possible cause.
7. **Sweeps and variants.** The PR lists every run that solves with the project's cuts for a changed site, and what each shows. A comparison of a case with cuts for this site and one with old cuts says so.
8. **New search.** Put the file back only if it is still the loop's own text, also after a cancel, a time limit or a crash. A first round that passes ends with its own campus run's verdict. The button's sentence says that the site is solved again.
9. **The label** says "may be larger than needed", never that the design is wrong. Count and state come from the solve's own record. "Origin unknown" is never shown as "this site".

## As built, after the merge with #3153 and #3465

- The site's `project` part is the input fingerprint without the island part (`workflow_tools.digest_set_less_island`). The solve's own fingerprint holds the cuts it used: none of another time axis, none set aside during a new search.
- The engine's rules are those of `static.frequency` and of `static.every_hour` (`HOURS_RULE`).
- A run on the sizes of the last capacity run keeps the record of the run that chose them; a run on nameplate sizes has none, as the user typed them.
- A campus with switches gets no offer of a new search, which would be refused.
