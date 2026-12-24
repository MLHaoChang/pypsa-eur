<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-54 The data centre's critical load in the reliability study leaves out its cooling

Status: ready-for-agent (session_01G7qCumu8HVeYLgwxhyGRNU)
Rank: A (a critical-load goal can read as reached that isn't); GK A2 found it, its size measured by the builder, 2026-12-24

The reliability study marks only the servers as critical (`it_bus`); of the 11.5 MW that would be cut first, 10.7 MW is cooling, without which the servers switch off within minutes. The template's electrical model already says "the critical load is the IT and the cooling it needs" (eh_templates.py, about line 2650).

One-year data centre, interruptions a year: servers alone 0.18-0.66 (cut last) or 1.28-1.82 (every shortfall); servers and cooling 1.23-3.05 or 1.23-2.83: "at most one" is missed either way. Staged: measuring.

**Do**
1. Every reader of the critical load in the reliability study: which use `it_bus` alone? Do the HOURS of the critical load have the same fault? Both data centre templates before and after.
2. Critical = the marked load and what it depends on, cooling and control included, as a property of the loads (GENERIC-1), one definition shared with the electrical model. Ride-through as an input if there is one.
3. Shedding: the question "Can the other load be switched off automatically before the critical load?" Yes / No / Not known (first value). Not known: both counts; "reached" only if both reach the goal. Yes lists the loads that go first and counts the failure of the shedding (1 % normal, 6 % bad end, assumed).
4. Revision and rule for older results.

**Answer to 1 (2026-12-24; both templates read, the one-year one run):** certified hours, goal search and issue 38 count every load, cooling included (37.06 h/yr): they stand. Leaving out the cooling: the interruptions and hours of the critical load beside them (no page yet; 18.8 against 37.06 h, cut last); **the grid-outage test shown today** (315,605 MWh reads as critical, the cooling's is in the other 91,165); by reading: grid-outage planning, the finance break-even of the island supply (mean 36 against about 47 MW), and `critical_state`'s mismatch note. `dc_backup` has it in.

**GK A2 (2026-12-24): plan GO with changes, rank A.** One more reader, shown today: the block diagram behind the failure-mode table asks the supply only for the servers: one-year data centre, without balance of plant, 45.8 h/yr down as shown, 62.2 with the cooling. The break-even divides by the servers' load alone.
