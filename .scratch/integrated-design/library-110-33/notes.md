<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 27, first part: 110/33 kV transformers

- Plan, sources and the conditions of GK GridSpine (9 to 14): `.scratch/integrated-design/mill-start/next.md` on `claude/mill-start` (PR #3117).
- `make_pack_2026-12-22.py` built the library entries and the defaults pack.
- The campus study of all nine templates (solved on master 0f35efbb1) gives identical results with and without the seven units: no template has a 110/33 kV pair that the study can use today. The hybrid plant's study stops earlier, with "loads table has no rows for hour 2363", before and after.
- Second part, the 110 kV cable for the hybrid plant: waits for issue 24 on master.
