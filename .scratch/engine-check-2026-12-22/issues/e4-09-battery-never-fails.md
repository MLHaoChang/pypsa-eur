<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-09 — A battery never fails in the Monte Carlo: its outages are turned into a slightly smaller battery

Status: needs-triage
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** The outage rate shrinks the battery's power and energy (2 % by default). An outage therefore never happens. With 2 % spare the effect disappears; without spare, every use is short.

**Reproduction.** `repro/e4/e4_09_storage_outage.py`: 10 MW for 6 h every night from one battery, rate 2 %, repair 24 h.

| Battery | Engine LOLE | Battery that fails and is repaired | By hand, 2 % x 2,190 h |
|---|---|---|---|
| 10 MW / 60 MWh | **2,190 h** (438 MWh) | 45.7 ± 3.2 h | 43.8 h |
| 10.3 MW / 62 MWh | **0 h** | 45.7 ± 3.2 h | 43.8 h |
| 20 MW / 120 MWh | **0 h** | 44.2 ± 3.1 h | 43.8 h |

**Who sees it.** Every reader of the Monte Carlo on a project with a battery: 2 % is the built-in rate for carrier `battery`. The run's warning lists what is optimistic and does not name this; the panel says "two-state sampling of unit outages with storage carried through the hours". The code comment names the shrinking.

**Line at fault.** `mc.py` `block_store_arrays` (`_avail`); `mc_zonal.py` uses the same.

**Fix.** Owner's choice, see the area file. Recommended: sample each storage as its own two-state chain, with its own random stream after the units' so existing draws do not move; energy is held while it is out.

**Test.** The table above, inside the 95 % range.
