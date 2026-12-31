# The COPT and the failure modes say nothing when no sized unit is left to screen

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code reading (app gatekeeper, 2026-12-22)

## What happens

After a study with no dispatch solve and then an edit, the risk tables read the live network and name the units the study sized ("Left out: ..."). When those were the only units with a size, `GET /results/copt` and `GET /results/fmea_modes` answer 204, which carries no line. That is when the reader most needs the reason.

## Suggested fix

Answer 200 with no rows and the `left_out` line, and give both panels an empty state that shows it. Check every client that reads 204 as "never run".
