# Some screens of an energy-hub study don't say that a solve rule made it out of date

Status: needs-triage

An energy-hub study solves the network. When an update corrects how the app solves, a solve rule (`services/solver/solve_rules.py`) marks the stored result. The study's report reads the rules (`eh_report.report_freshness`), and so does the planning stage of the study chain.

These readers ask only `study_state.corrected_since`, which knows the revisions of the reliability calculation and no solve rules:

- the trade-off front (`routers/eh_front.py`, `services/adequacy/front_words.py`)
- the stored study on the results page (`routers/results.py`)
- the grid-readiness checks (`services/adequacy/grid_readiness.py`)
- the run gates (`services/run_gates.py`)
- the provenance graph (`services/provenance_graph/eh_study.py`, `runs.py`)

So the report can say "out of date" while the front beside it shows the same study's figures without a word. This holds for every solve rule, not for one in particular.

**To check first:** which of these also ask the report's freshness by another way. That was not traced for each.

**Possible fix:** let `corrected_since` compare the rules in the report's `input_stamp` with those that reach the network today, with a cause text of its own.
