# The backup proof cannot test a genset fed from a fuel bus

Status: needs-triage

Found by GK A2 in the review of E4-20.

A genset can be a Generator, or a Link from a fuel bus (`services/solver/island.py`, `_genset_out`). `dc_backup` sizes, prices and takes out Generators only. With a Link genset the proof reads "not shown" and names it. Before E4-20 it passed: the Link ran through the outage, also in the row for batteries alone, which passed with 1 % of the strings' energy.

Wanted: `genset_units` counts both, with a Link's electrical MW (`p_nom` times efficiency); `apply_backup` removes both in battery mode; the spare units, the fleet's cost and its fuel curve read both. Then the refusal goes.
