# The curtailment cost counts plants the solve does not charge

Status: needs-triage
Severity: major
Area: microgrid (found in the review of issue 11; read in the code, not run)

`services/compare/economics.py` ("Curtailment cost per carrier") prices `p_max_pu x p_nom_opt - p` in every period,
also before a plant is built and after it retires, and for a plant of fixed size. The solve's own penalty
(`services/solver/objective.py`) logs that it skips plants of fixed size. Only assets with `curtailment_cost > 0`
are concerned. Compare the booked cost with the objective before changing either.
