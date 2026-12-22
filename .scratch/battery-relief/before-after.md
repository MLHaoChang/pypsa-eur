<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Battery rule: figures before and after (BATTERY-RELIEF-1, BATTERY-RELIEF-2)

Every study was run twice through the app: on the branch of #3111 without this change ("before") and with it ("after"). Hours of expected shortfall per year, with the 95 % range in brackets.

**None of the nine templates changes.** Every figure of every study compared is the same, to the last digit.

| Template | Certificate before = after | Verdict | How the batteries count now |
|---|---|---|---|
| Data centre | 44.4 (43.8 to 45.3) | goal missed | only batteries that carry the load for minutes: not counted |
| Data centre, staged | 47.7 (33.9 to 61.4) | goal missed | held: no control stated |
| Own site | 4.7 (3.5 to 6.0) | goal missed | held: no control stated |
| Hydrogen hub | 2.0 (1.0 to 3.1) | no goal | held: no control stated |
| Hydrogen hub, staged | 2.5 (1.6 to 3.4) | no goal | held: no control stated |
| Ammonia plant, staged | 0.4 (0.2 to 0.5) | no goal | held: no control stated |
| Microgrid | 87.6 | goal missed | the tie to the mainland has no capacity: batteries count in full |
| Microgrid, staged | 87.6 | goal missed | as above |
| Ore concentrator, staged | 1.4 (1.2 to 1.6) | goal met | held: no control stated |
| Hybrid power plant | not run: it has no load | | |

What else was compared, also without a change:

- The cost curve at two limits, on all eight templates of the table that ran, with sizes and costs. On the hydrogen and ammonia templates the curve gives no reliability figure, before and after, because its built plan has no unit with outage data to sample. On the others the figure is 0 hours at both limits, so the curve can't show a difference there.
- The loop on the limit for energy not served: the same plans, costs and verdicts.
- The loop on the reserve margin: the same on both data centres. The other templates refuse it, before and after, because an asset has no outage data to price.
- The capacity credit of up to two batteries or renewables and two generators per template.

## Where the figure does change

It changes where the load is close to what the connection and the site's units can carry, so that a battery had to cover for a failure.

| Site | Before | After, no control stated | After, with a control that fails in 10 % of its starts |
|---|---|---|---|
| 80 MW load, two connections of 60 MW (each out 1 % of the time), battery 25 MW and 100 MWh | 102.2 (99.8 to 104.6) | 173.7 (170.6 to 176.8) | 109.3 (106.9 to 111.8) |
| Capacity credit of that battery | 20.3 MW | 0 MW | 20.3 MW |
| Data centre template, battery of 20 MW and 80 MWh added | 43.88 | 43.88 | |
| Data centre template, 5 MW and 20 MWh added | 44.45 | 44.45 | |
| Data centre template, 5 MW genset and that battery added | 44.01 | 44.01 | |
| Data centre template, connection cut from 40 to 20 MW, battery of 20 MW and 80 MWh | 44.16 (43.80 to 44.59) | 45.41 (44.11 to 46.71) | 44.24 (43.80 to 44.69) |
| The same with the battery of 5 MW and 20 MWh | 45.95 (44.39 to 47.51) | 45.98 (44.41 to 47.55) | |

On the data centre 43.8 of the hours come from the one transformer that feeds the server hall. No battery on the grid side of it changes them.

## Two rulings that go beyond the owner's decision

1. **Planned maintenance.** A battery always counts for planned work. A unit in planned maintenance counts as planned, not as a failure, so the battery may cover for it without a stated control.
2. **The app can't tell which connection limits the site.** This happens when a connection has no outage data, is drawn as a transformer, or runs beside another line. The battery is then not counted after a failure, the range covers both cases, and a goal reads as met or missed only when both results agree.
