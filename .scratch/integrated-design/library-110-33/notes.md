<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 27, first part: 110/33 kV transformers

- Plan, sources and the conditions of GK GridSpine (9 to 14): `.scratch/integrated-design/mill-start/next.md` on `claude/mill-start` (PR #3117).
- `make_pack_2026-12-22.py` built the library entries and the defaults pack.
- The campus study of all nine templates (solved on master 0f35efbb1) gives identical results with and without the seven units, because only the investment step reads the library's transformers.
- The investment step (`invest_nine.py`, on the saved study of each template, least-cost pick and joint optimisation) changes one template, the concentrator, which connects 110 kV to 33 kV. Its transformer need was "unresolved" (no library unit) and is now one TR_110_33_50 for 36.7 MVA with the margin. The template's own unit is 40 MVA. Investment 1,584,200 to 3,132,200 EUR, annual cost 142,592 to 281,927 EUR. The joint optimisation stopped with "no candidate in the library" and now gives the same choice. No check changes its status.
- The hybrid plant's study stops with "loads table has no rows for hour 2363", and its joint optimisation with "cable GRID_IMPORT: no candidate in the library", before and after. The second is this issue's second part.
- Second part, the 110 kV cable for the hybrid plant: waits for issue 24 on master.
