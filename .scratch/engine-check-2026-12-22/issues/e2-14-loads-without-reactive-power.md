<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-14 The AC power flow takes loads without a reactive value as drawing none, and does not say so

Status: needs-info
Rank: B
Size: S

**What.** A load with no reactive power is solved at power factor 1. Nothing in the check before the run, in its log or on the Load Flow page says so. In all eleven shipped templates that have loads, no load has a value. The campus study takes the same loads at power factor 0.98 and tags that as assumed, so the two load flows of one project rest on different loads.

Two 110 kV buses, line 6 + j40 ohm, load 60 MW, engine equal to an own Newton solver in each row:

| Power factor | Reactive power | Voltage at the load | Loss |
|---|---|---|---|
| 1 (what a missing value gives) | 0 Mvar | 0.946 pu | 1.99 MW |
| 0.98 (the campus study's) | 12.2 Mvar | 0.899 pu | 2.30 MW |
| 0.95 | 19.7 Mvar | 0.867 pu | 2.64 MW |

With a lower limit of 0.90 pu, the first row passes and the second fails.

**Who sees it.** Results > Load Flow: voltages, reactive flows, apparent power and loading, losses.

**Line.** `pypsa-gui/backend/services/ac_pf_service.py` (reads `q_set` as it is), `validation_service.py:_check_stage2_ac_pf` (no check of it).

**For the owner.** What should a load without a reactive value be?

1. (Recommended) Power factor 0.98, as in the campus study, tagged "assumed" on the page and changeable for the project and for each load. Reason: one project then has one load. Existing AC results change and need a new run.
2. Keep power factor 1, and say on the page and before the run how many loads have no reactive value.
3. Refuse the AC power flow until a power factor is chosen.

**Test.** The table above; the tag on the page.
