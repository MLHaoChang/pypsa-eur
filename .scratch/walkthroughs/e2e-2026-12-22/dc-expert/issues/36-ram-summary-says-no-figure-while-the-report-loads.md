# The Stress & FMEA summary says the study has no shortfall figure while its report loads

Status: needs-triage
Severity: minor

Found by the app gatekeeper in the review of #3085.

`RamSummary` says "The last study has no expected shortfall figure." whenever the study has results and `lole` is null. That is also so while the review and the report are loading, and when reading them failed. Before #3085 it said "has not run" in those cases, which was no better.

What to do: let `useHubReview` and `useHubReport` say whether they are loading or failed, and show the sentence only when both answered without a figure.

## Comments
