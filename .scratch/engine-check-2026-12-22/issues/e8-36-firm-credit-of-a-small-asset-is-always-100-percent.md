<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-36 (A): the firm credit of an asset of 0.5 MW or less reads 100 %, or 0 %

Status: ready-for-human

Built together with E4-44 on `claude/elcc-small-assets`. The share is 0.1 %, not 0.5 %, so no large asset gets a coarser credit than before.

**What is wrong.** The firm credit (ELCC) search halves its bracket until it is 0.5 MW wide, and returns the upper end. For an asset of 0.5 MW or less it stops before the first step and returns the full nameplate, marked "ok". Only a credit of exactly zero is found. Just above 0.5 MW the answer is still coarse: 75 % for 69.5 % at 1.5 MW and at 5 MW. The page shows no tolerance.

**Numbers** (`harness/e8_elcc_sweep.py`). Four equal units, the first out 30 % of the time, the others 10 %. Everything scales with the unit, so the credit must be the same in every row:

| Unit | App | Exact |
|---|---|---|
| 50 MW | 69.5 % | 69.5 % |
| 5 MW | 75.0 % | 69.5 % |
| 1.5 MW | 75.0 % | 69.5 % |
| **0.5 MW** | **100 %** | 69.5 % |
| **0.1 MW** | **100 %** | 69.5 % |

Confirmed for the 0.1 MW unit in three ways:

- Every outage state enumerated, no sampling: 69.5 %.
- The app's own Monte Carlo at fixed firm blocks, no search: 8.828 h with the unit. Without it, 11.588 h at a 69 % block and 8.152 h at 70 %.
- The app's search with a tolerance of 0.0001 MW: 69.3 %.

For large assets the search is right: 24 random fleets with units of 15 to 60 MW, worst difference 3.3 % of the nameplate, mean 1.1 %, sampling included.

**Line at fault.** `services/adequacy/elcc.py` `default_tol_mw`: `max(0.5, 0.001 x nameplate)`. The portfolio credit uses the same default (read, not run).

**Reach.** Shown in the Monte Carlo panel. I found no loop or purchase that reads it.

**Fix.** Make the tolerance a share of the nameplate only, for example 0.5 %, which takes 8 steps at any size. Test: the table above.
