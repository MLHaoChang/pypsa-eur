<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 34 Rare outages drawn as groups with exact probabilities

Status: ready-for-agent after its two smaller PRs; builder session_01G7qCujivZVhezLxTxntsGc (failure data)
Size: M
Review: GK A2 (plan first), P0 (6) for the interface
Blocked by: #3111; the builder's small PR "outages drawn too rarely raise the upper end"; the grid connection's PR

**Goal:** One general function in `services/adequacy/mc.py` that the certificate on master and the integrated design both use. Built once, own small PR from master.

**Why:** the grid connection fails once in 27.6 years for 509 h (OUTAGE-DATA-4). At 500 draws about a quarter of the studies contain no such outage; at 100,000 plain draws the data centre with one generator still reads 2.5 (2.0 to 3.0) h/yr against 3.

## Conditions

1. Weeks with and without the rare outages are drawn as separate groups, each weighted by its exact probability (issue 01, condition 5). Any unit, chosen by its data and never by name; several at once (two transformers and the connection), whether alone or together.
2. An outage already under way when a week starts is in the group by the same exact share. Hours, energy and, where counted, the number of outages (issue 01, condition 10).
3. The range of the weighted result: the gamma interval for weighted sums (Fay and Feuer 1997), issue 01, condition 5.
4. Without a rare unit the result is the same as before, bit for bit.
5. When it is on master, the upper-end surcharge of the small PR no longer applies to units drawn this way; never both.
6. P0's second PR uses it instead of the exact share built at e8eef065.

## Tests, each with a mutant that fails it

- A generator behind a rare feeder gives u x q (0.10 h/yr, where the cut at 0 gave 0.42 on average over 300 seeds); a battery behind it against the exact chain; two feeders.
- 300 seeds: the true value lies above the range in about 2.5 % and below it in about 2.5 %.
- Data centre, second transformer, one generator: agrees with the raised-rate check, 2.7 (2.6 to 2.8) h/yr, `../repro/example_grid_connection.py`.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre, single and staged | connection and transformer |
| Microgrid, single and staged | hospital feeder |
| Hydrogen hub, single and staged; ammonia; concentrator | connection |
| Hybrid plant | both connection links; no certificate today |
