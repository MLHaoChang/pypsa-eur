<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-02 — The Monte Carlo counts rounding as shortfall when capacity exactly meets the load

Status: done (#3111); merged 2026-12-23, checked against master 2026-12-30
Rank: A
Area: E4, Monte Carlo

**What is wrong.** The sampled capacity is added up in 32-bit numbers, which are good to about 0.00001 MW at 100 MW, and an hour counts as shortfall from 0.000001 MW. When the remaining units exactly cover the load, rounding alone makes the hour short.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e4/e4_01_to_04.py`, part 2. 300 draws, seed 1.

| Fleet, load | Engine LOLE | Same outage paths added in 64 bit | Enumeration |
|---|---|---|---|
| 4 x 33.3 MW, q 2 %, 99.9 MW | 671.0 h | 18.8 h | 20.5 h |
| 2 x 100.1 MW, q 1 %, 100.1 MW | 176.2 h | 0.4 h | 0.9 h |
| 1 x 100.1 MW, never fails, 100.1 MW | 8760 h | 0 h | 0 h |

EENS is right (the missing energy is about 0.01 MWh). Whether a fleet is hit depends on which way its sizes round: 4 x 37.4 MW at 112.2 MW is not.

**Who sees it.** The LOLE of every Monte Carlo reader: the study's certification, the Monte Carlo panel, capacity credit, the loops. "Exactly covers the load" is the usual case after a least-cost solve and for N+1 blocks at a flat IT load. The error reads as less reliable, so it can fail a good design and make a loop buy capacity.

**Line at fault.** `services/adequacy/mc.py:811` to `:862` (float32 accumulator), `:63` (`SHORTFALL_TOL = 1e-6`), `:1288`; the same pattern in `mc_zonal.py:414` to `:438`.

**Fix.** Add in float64, or raise the tolerance to the larger of 1e-6 MW and a few float32 steps at the fleet's size. The first keeps small real shortfalls; it doubles that array's memory. Integer fleets (RTS-79, RBTS anchors) must stay bit-identical.

**Test.** The table above against the enumeration, inside the 95 % range.
