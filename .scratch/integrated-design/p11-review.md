<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Review of the P11 plan, planning lead, 22 December 2026

Read: `site-types.md` on `claude/integrated-site-types` @6582d3c9d3ced50d9503b795546f657adcc91609, then the changes up to @c698e3f010481985f11d682a8dd4c3b18fa7895b. I ran the hydrogen case again with two faults corrected, `spec.md`.

**Verdicts:** GK A2 (8) GO WITH CONDITIONS Q1 to Q9, now in issue 16. GK GridSpine (7) GO for the grid checks with T1 to T8, now in issue 09. Second pass NOT OK with eight asks; the coordinator has the text, two of them are in issue 16. The slice order is taken over in `packages.md`. No code before P1 and P2.

To change in the plan:

1. **Done:** the owner's answer (PRODUCT-GOAL-1) is in.
2. **Hybrid plant, 97 %:** its sources count time, not energy. Say so beside the value and mark it assumed. Decided since: HYBRID-GOAL-1; the reference is fixed on the baseline (`issues/16`, T4).
3. **Microgrid:** the 87.6 h/yr come from an unsourced feeder value that is being replaced. Read from the new figure whether a second feeder is needed.
4. **First test of the engine:** on a site with electricity only, the same draws give the same short hours as `mc.py`. Write it before anything else.
5. **Money years:** the hybrid plant's finance is refused after the grid study (library 2025, plant 2030). It blocks T2; issue 06 carries it.
6. **Library:** no cable fits the hybrid plant's connection and no transformer the concentrator's. Issue 06 carries both.
