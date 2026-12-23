# A later stage's purchase takes the start month of the whole case

Status: needs-triage
Severity: minor
Area: finance (found while building #3138; read in the code)

A stage carries a year, not a month, so the month-by-month first year of a German write-off uses the case's own month
of commercial operation for every later stage. Either the page says so, or a stage gets its own month.
