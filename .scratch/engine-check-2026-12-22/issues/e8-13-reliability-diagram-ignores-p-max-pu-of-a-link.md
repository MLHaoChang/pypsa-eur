<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-13 (A): the reliability diagram ignores `p_max_pu` of a link, so a closed import still counts

Status: needs-triage

**What is wrong.** `services/adequacy/rbd.py` `template_rbd` counts a link at its solved size. A static `p_max_pu` is folded into a generator's capacity, but not into a link's. An import that is closed (`p_max_pu` 0) or limited keeps its full size in the critical-load availability. A connection schedule in MW is read (E8-12); `p_max_pu` is not.

**Numbers.** Critical-load availability of the data centre template:

| import link | availability |
|---|---|
| as shipped, 40 MW | 0.994487 |
| closed, `p_max_pu` 0 | 0.994487 |
| removed | 0.879775 |

The shipped microgrid templates give the same figure with and without their closed tie.

**Possible fix.** Take the least hour of size times `p_max_pu` in `_PeriodView`, where the schedule is taken. Which `p_max_pu` series mean firm capacity and which already hold outages is a question for the gatekeeper.

Found by the gatekeeper while ruling on E8-12, 22 December 2026.
