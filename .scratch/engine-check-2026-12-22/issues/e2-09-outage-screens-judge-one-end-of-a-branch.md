<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-09 The outage screens look at one end of each branch, and pass an overloaded transformer

Status: fixed by #3140 (merged)
Rank: A
Size: S

**What.** The planning screen, the single-outage screen, the connection check and the capacity search read the current at the "from" or high-voltage end only. The other end can carry more. With a tap on the high-voltage side the difference is the tap itself, because the low-voltage winding is not on the tap.

The campus of `tests/gridspine/test_campus.py`, load 36 MW at power factor 0.98, one of two 40 MVA transformers out:

| Tap | Campus transformer table | Planning screen | Its verdict |
|---|---|---|---|
| 0 | 96.94 % | 96.94 % | pass |
| +5 % | **102.41 %** | **97.63 %** | pass |
| +10 % | 108.15 % | 99.11 % (the cable; the transformer at 98.41 %) | pass right after the outage, then a fail, for low voltage |

One run therefore gives two loadings for one transformer in one case. The right one is the larger: 102.41 %. An own Newton power flow gives 97.63 % on the high-voltage and 102.41 % on the low-voltage winding.

On the 39-bus case without taps moved, at 0.62 of the load, with `BUS_23-BUS_24` out: line `BUS_16-BUS_21` reads 99.63 % and passes; its other end carries 100.07 % (own Newton solver).

The capacity search has the same gap. Two 40 MVA 110/20 kV transformers, tap +5 %, 10 MW already there: it finds room for 29.4 MW, with 99.4 % on the high-voltage winding and 104.2 % on the low-voltage one when a transformer is out. At tap 0 it finds the same 29.4 MW, rightly. The room is about 2 MW less at +5 %.

**Who sees it.** The planning result of a campus with on-load tap changers; the grid study's outage table and its worst case; the connection check and the capacity found, which come out too high by up to the tap.

The ledger of the single-outage screen says "from side", so the choice is stated, but the verdict does not say that an end was left out.

**Line.** `gridspine/static/contingency.py:115` (`branch_loading_pct`, takes `i_from_ka` and `i_hv_ka`), used by `planning_criteria.py` (`_solve`, `emergency_loading_pct`), `capacity.py:181` and `connection.py:132`.

**Fix.** Judge the larger of both ends: `i_ka` for lines; for a transformer the larger of high-voltage and low-voltage current, each against the rated current of its own winding. This is what pandapower's `loading_percent` and the campus table do. Change the two ledgers. The DC prune (`lodf.py`) has the same current at both ends and stays.

**Test.** The +5 % row above gives 102.41 % and "fail" in the planning screen, equal to the campus table.
