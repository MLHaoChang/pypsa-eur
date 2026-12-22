<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 33 The campus draft draws a normally open tie as a closed branch

Status: ready-for-agent
Size: S
Review: GK A + UX (the lines)
Source: ruling T7 of GK A2 (5) on issue 02, 2026-12-22
Evidence: CONFIRMED by GK A2 (5) with small networks on 216f8fca, for a coupler between two busbars
Related: 02

## What

`draft_campus` draws every Link between two buses, also one that never conducts (`campus._never_conducts`). The campus file cannot state an open branch, so the load flow and the fault levels count it as closed: an open coupler between two busbars with their own transformers closes a ring.

Issue 02 settles this for a campus file that follows a new solve: a new tie of this kind is left out and named (`campus_merge`, notes `left_open` and `counted_closed`). A fresh draft still draws it.

## Fix and acceptance

- The draft leaves such a tie out and lists it with what it leaves out, in the words of `campus_follow._tie`.
- Exception: a tie at the connection point when the draft states `pcc.tie_normally_open`.
- A bus that only an open tie reaches: say what happens to it and to what is on it.
- Files drafted before keep the branch; the run names it (`counted_closed`, issue 02). After this fix the merge must not call it deleted or remove it silently.
- Test: the draft of a hub with an open coupler, and `follow_solve` on that draft, name the same tie and write nothing.

## Files

`gridspine/producers/campus.py` (`draft_campus`), `gridspine/producers/campus_merge.py`, `tests/gridspine/test_campus_draft*.py`.

## Comments
