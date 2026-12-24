# The hub's cut rows count a genset's units that do not run

Status: needs-triage

Off the grid the frequency check counts only the genset units that run in the hour (`gridspine/static/frequency.py`, `RUNNING_RULE`). The hub's cut rows (`services/solver/island.py`, `_cut_row` on the rows of `_cut_coefficients`) count the whole rating. So a droop-gain cut can be met by enlarging a genset whose new units stay off in that hour, and the check fails as before.

Today the cuts loop only says so and stops (`services/campus_island_cuts.py`, `_idle_growth`). To fix: at an hour with the tie open, let a genset's share in the cut row be the units its dispatch needs, which makes the row depend on the dispatch.
