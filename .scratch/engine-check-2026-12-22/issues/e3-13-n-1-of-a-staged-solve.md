<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# E3-13 The N-1 limits of a staged solve use the wrong grid or are left out

Status: built, wider tests running (2026-12-24); look-ahead over stages had the same fault and is refused too
Rank: A (a grid reads as N-1 secure that isn't); no template hit (no lines or transformers)
Found by: its builder, by running, 2026-12-24

40 MW load, two lines of 30 MW from 2030, a third from 2040: 30 MW is safe in 2030.
- All stages in one solve: 40 MW in 2030 (outage factors worked out once for the whole solve).
- Stage by stage with something to build: right (30, then 40).
- Stage by stage with nothing left to build: N-1 left out without a word (`myopic.py`, "no new extendable assets"), 40 MW.

**Decided (coordinator):** apply the limits also in stages with nothing to build; refuse N-1 with all stages in one solve when a line or transformer isn't in service in every stage, and say that stage by stage works. Limits per stage in one solve: later, with the AC flow per stage. A solve rule marks older results; all solve paths searched for other places where N-1 is dropped silently.
