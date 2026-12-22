# After an edit, a battery the study built is missing from the Monte Carlo run and no line names it

Status: needs-triage
Severity: minor (the error makes the site look less reliable, never more)

Found by GK A (72) in the review of #3085.

After a study with no dispatch solve and then an edit, the readers follow the live network, where a unit the study built has no size. The "Left out" line (`study_solve.left_out`) names generators, links, lines and transformers. It skips storage units and stores, because the COPT and the FMECA never credit them. The Monte Carlo run does count storage: a 20 MW battery the study sized is a capacity-credit candidate before the edit and gone after it, while the line names only the genset.

After reopening a project whose only unsized part is a battery, no "sizes are no longer loaded" sentence shows either: `study_solve._not_loaded` reads the same list (`_SIZED`), which has no storage (GK A (73)).

What to do: give the Monte Carlo run its own list that adds storage units and stores to the units named, and keep the COPT's and the FMECA's as they are.

## Comments
