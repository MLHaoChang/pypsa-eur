# Compare counts curtailment only for plants with an hourly profile

Status: needs-triage
Severity: minor
Area: Compare (found in the review of #3137; read in the code)

A plant whose availability is one fixed number (`p_max_pu` without a time series) has no curtailment in Compare's
totals, while the carrier table and the levers give it one. Use the rule of #3137's `_generator_curtailment` there too.
