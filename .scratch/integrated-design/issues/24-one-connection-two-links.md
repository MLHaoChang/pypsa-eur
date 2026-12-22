<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 Hybrid plant: one connection drawn as two, and no checks without a load

Status: in work on `claude/one-connection-checks`, two PRs, session_01G7qCunskTsBHj8PDsvG9BA; conditions 1 to 6 and 10 are built
Size: S
Review: GK GridSpine, second pass
Blocked by: - (tell package G about the field)
Found by GK GridSpine (7), 22 December 2026, master 05ac647bcb3a6a3323a5d8cd3b23f4e810d82055; it ran the case, I did not.

**D. One physical connection becomes two parallel cables,** GRID_IMPORT and GRID_EXPORT. Losing one then "passes" because the other carries the flow; in truth every one of them cuts the plant off.

- New field on the link, `physical_connection`: links with the same text are one connection. The hybrid plant's template sets it. `site_facts.py` reads the same field.
- The campus draft makes one cable or transformer of them, sized for the larger flow, not one half each.
- The outage simulation will read it too (issue 16); not here.
- Without the field nothing changes, byte-identical.

**B. A site without a load gets no strength and no outage check:** "loads table has no rows for hour ...". `_apply_loads` and `check_net_carries_hour` in `gridspine/static/loadflow.py`.

- An empty table is allowed only when the network has no load at all. Every other gap stays refused.

**D goes in before B or in the same PR.** B alone turns an error into a false pass.

**Tests:** the plant's connection out: cut off, never a pass. A network with a load and an empty table is still refused. A project saved before the change, without the field.

The PR carries the table of all nine templates, before and after.

## Conditions of GK GridSpine (7), GO for a builder

They hold over the text above.

1. All links with the same text join the same two electrical buses, in either direction. Else the draft refuses by name.
2. Size: add the ratings per direction, then take the larger direction.
3. The one cable or transformer leads back to every link it stands for; readers of prices, outages and the open connection need all of them. A single link keeps today's form, byte-identical.
4. **Old projects.** Two links that join the same two buses in opposite directions without the field: the outage check of each reads "not judged" and says how to state it. Never a pass. This holds for projects and campus files saved before the change; "without the field nothing changes" does not apply to them.
5. The flow at the connection, the open-connection rule and `_open_tie_rating` count the group once. A changed field makes the campus draft out of date.

Conditions 6 to 10 of GK GridSpine (9), 22 December:

6. While a pair is unstated, no result calculated with both halves in service, or with one half as the backup of the other, reads as a pass. In the outage study every case that would pass reads "not_judged" with the reason, unit outages and imported contingencies too. A fail stays a fail, and its note adds the same reason, because the split between two cables that may be one can cause it. The verdict stays fail or incomplete.
7. The sizing stage: the pair's group in `campus_sizing_trafo.csv` is not called adequate, and `transformer_loading` reads "unknown" with the reason instead of pass, both as is and with measures. An overload stays a fail with the note. The investment study and the MILP propose and price no transformer for that group; they name the reason. The other groups keep their own rows; a pass that rests on the split falls under 6. `campus_voltage` and `pcc_voltage` follow the same rule: pass becomes unknown. Added later, and it wins where the two differ:
   - `pcc_reactive`, `pcc_q_band` and `pcc_power_factor`: pass becomes unknown too.
   - `pcc_voltage` may stay judged where the grid source itself holds the connection point; behind a grid impedance (plant controller) the rule above applies.
   - `switchgear` may stay judged, with the sentence that not stated is the higher side.
   - A fail stays a fail in all of them, with the note. The run is not refused.
8. Strength: a "strong" or a pass from the short-circuit ratio is not given while a pair is unstated; intact and worst read not judged with the reason. The highest fault level, for switchgear duty, may stay as drawn, since two in parallel is the higher side; say so in the text.
9. List every reader of the new "unknown" and "not_judged" (at least run_actions.py CONTINGENCY_CHECKS, grid_readiness, campus_invest, campus_milp, control strategy, reports and exports), with a test that none of them counts it as a pass or drops the row.
10. One function decides whether a run has an unstated pair, and all stages ask it; no copy per stage. A project without such a pair stays byte-identical.

Tests for 6 to 8: load 140 MW, wind 60 MW, import link 90 MW, export link 100 MW, import 80 MW, at 110 kV and 20 kV: loss of the wind farm is never "pass" without the field, "fail" with the same text on both, and "pass" with two different texts. One test each for 7 and 8. The gatekeeper's run (stated as one / not stated): loss of the wind farm 136 % / 75 % at 110 kV and 120 % / 65 % at 20 kV; short-circuit ratio intact 8.5 / 12.7 at 20 kV; reactive power at the connection 36.2 / 32.6 Mvar, limit 38.4.

Allowed instead of 6 to 8: calculate both readings (as drawn, and the pair as one branch at the larger direction) and give a pass only when both pass.

May be split: PR 1 = the field, one cable, conditions 1 to 6 and part B; PR 2 = 7 to 9. PR 1's body then names what can still pass wrongly.

B and D otherwise in one PR. 23 does not need this issue and starts from master. 26 and the first part of 25 change the same rows of the outage check and `pcc_reactive` as conditions 6 and 7: whoever lands second merges and runs the nine templates again.

## State

Built on `claude/one-connection-checks`, not reviewed, no PR; `nine-sites/run.md` there says what is left, conditions 6 to 10 above all, with UX's changes. The campus file carries a list `pypsa_names` for a connection of several links; a single link keeps `pypsa_name` (condition 3). A fresh session goes on and rereads all five issues first.

If this work makes a bus without supply reachable before the switches builder's slice 2b, the fix goes in here: such a bus never passes the voltage check.
