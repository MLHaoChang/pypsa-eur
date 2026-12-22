<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-19 (D): the second pickup block starts from an output that is slightly too high

Status: needs-triage

**What is wrong.** After a block the genset's output is read at the moment the frequency has settled within its band, while the governor is still swinging. The next block starts from that value instead of the load actually picked up.

**Numbers.** 20 MW genset, first block 10 MW: the second block starts from 10.07 MW. With a second block of 10 MW the genset is then 0.07 MW short for good, and the frequency falls without end: the app reports a trip below 47.5 Hz. From exactly 10 MW it stays at 47.92 Hz (`harness/e8_exact_e4.py 20 47.5`).

The verdict is "fail" either way in this case, because 47.92 Hz is outside the 1 Hz band. Only the stated reason is wrong. It matters when the blocks add up to the genset's full rating; at 20.2 MW the effect is gone.

**Line at fault.** `gridspine/static/frequency.py` `_e4_pickup`: `p0=u.p0 + float(tr.dp[u.name][j])`.

**Fix.** Start each block from the genset's droop share of the blocks picked up so far. Test: two blocks of 10 MW on 20 MW give no trip below 47.5 Hz.
