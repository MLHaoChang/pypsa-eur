<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 34 The same switchgear has two quantities and two prices

Status: ready-for-agent
Size: S
Review: GK GridSpine, UX
Found by UX, 22 December 2026, in the pictures of issue 24's second PR. Older than that PR.

One run shows, for the switchgear of bus GRID (type SG_110_31p5):

| Place | Bays | Price |
|---|---|---|
| Investment | 3 | €1.03 M |
| Equipment schedule | 2 | €687 k |

**Cause.** `gridspine/static/campus_invest.py` `_bays` also counts the grid connection at the connection point's bus and the compensation at a bus. `_bays` in `pypsa-gui/backend/services/equipment_schedule.py` counts only transformers, cables and units.

**Answer of GK GridSpine, 22 December 2026:** 3 is right, the count of `campus_invest._bays`. The grid connection's incoming bay and the bay of a compensation unit belong to the campus switchgear: each is one more breaker on the same bus. The library's compensation prices say "the bay is priced as switchgear", so a count without that bay loses its price.

**To do.** The equipment schedule uses `campus_invest._bays`, on the campus file after the investment, so that bought compensation counts. Two tests:

- a bus with the grid connection and compensation has the same number and price in both places;
- a schedule without compensation still counts the grid connection's bay.
