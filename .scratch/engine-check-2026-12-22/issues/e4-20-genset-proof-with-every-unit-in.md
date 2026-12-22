<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-20 — The genset row of the backup proof passes with every unit running, although N+1 is asked for

Status: ready-for-agent
Rank: B
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** The battery row is proved with its spare strings out. The genset row and the hybrid row keep every genset in. The table shows both verdicts side by side and does not say so.

**Reproduction.** `repro/e4c/e4c_backup_proof.py`, part B: the shipped data centre with five gensets that together make exactly the critical peak of 46.0 MW; its island settings ask for N+1.

| Fleet in the 4 h outage | Critical load short | Verdict |
|---|---|---|
| All five, as the app proves it | 0 MWh | **pass** |
| Largest one out, by dispatch | 18.1 MWh | fail |

Hybrid: the strings are sized for the load above the firm gensets (one out), then proved with all of them in, so the case they were bought for is never run.

**Who sees it.** The backup assessment card. The site-peak check does take the largest unit out.

**Line at fault.** `dc_backup.py` `_proof`: `in_service` reaches the strings only.

**Fix.** Take the k largest gensets out, k from the island settings (`site_peak.firm_genset_mw` has the rule), and say in the row what was out. This needs the owner's word, see `e4-part3.md`.

**Test.** The fleet above fails; with one more genset it passes.
