<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 The stated rated power factor does not set the campus MVA

Status: ready-for-agent
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/B/test_b2.py::test_pf`
Related: Same file as 12; do together with 03 or after

## What

The draft divides by a fixed 0.8 or 0.95; the island plan uses the stated value. At 0.95 a 10 MW genset is 12.5 MVA in one and 10.5 in the other.

## Fix and acceptance

Use the stated value in the draft; the fixed ones stay the assumed default.

- [x] Both engines give the same MVA; templates that state none are unchanged

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/campus.py:471, 860-862`

## Comments

Plan GO, GridSpine gatekeeper, 2026-12-22. Conditions, verbatim:

1. `refresh_ratings` (`campus_island_cuts.py:184`) must not leave a new MVA beside an old pf. The review says to do 19 with or after 03 for this reason, so naming it is not enough: today that file is at least consistent. The rating it writes uses the pf in the block that stays in the campus file (s_mva = new p_mw / that pf), or it waits for 03. Test: the file says 0.8, the island settings say 0.95, refresh, and MVA and pf still agree.
2. List every writer of `pf_rated` or `cos_phi_r` in the campus file (`control_strategy.py:654`, the island tuning, the campus file editor) and say for each whether s_mva follows. If one does not, fix it or name it as not covered.
3. Provenance: s_mva is tagged "assumed" today. Say what tag it gets when the pf is stated, and never show a stated tag where p or pf is assumed.
4. "Same MVA as the island plan" is tested against the island plan's own computed value, not against p/pf recomputed in the test. Use distinct values (0.95 genset, 0.80 battery, 0.9 preset, a Link source with efficiency below 1, a split unit with a share) and check that a unit with no stated value keeps the constant.
5. The PR body shows the engine figures that move for one project that states a pf: fault level at a named bus, inertia or RoCoF, and the RAW machine base.
6. An existing campus file keeps its old MVA until it is drafted again. Say so in the release note.

For all: each condition has a test that fails on master or when its guard is reverted, and the PR body names what is skipped.

Built, 2026-12-22. What writes `pf_rated` or `cos_phi_r` in the campus file, and whether the MVA follows:

| Writer | MVA follows |
|---|---|
| The draft (`draft_campus`, sidecar block, preset or default) | Yes, `rated_mva` |
| `refresh_ratings`, a unit already in the file | It writes no power factor. The MVA is the new MW over the one the campus file holds |
| `refresh_ratings`, a unit the solve newly built | Yes. The drafted unit goes in whole, with its block and the MVA rated from it |
| Control strategy apply (`control_strategy.py` `_new_block`) | Keeps the block's power factor, so nothing to follow. A unit without a block gets the 0.95 its MVA was drafted at. Not covered: a block typed by hand that names only a preset gets 0.95 beside an MVA rated at the preset's 0.9. The draft never writes such a block |
| GFM tuning apply (`campus_island_tuning.py`, `WRITTEN`) | Writes no power factor |
| The campus file editor and `campus_save_campus` | No. The file is saved as typed; a power factor changed by hand needs its `s_mva` changed too |
| Project bundle import, trial rollback | They copy the file whole |
| The island settings form, `patch_island`, preset select | They write `island_config.json` only. The campus file keeps its own pair until it is drafted again (issue 03) |

The MVA stays tagged "assumed" also where the power factor is stated, because the MW is the expansion's.
