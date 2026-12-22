# H2 and ammonia walk 06: adding grid scope discards study

Status: needs-triage
Severity: major
Evidence: seen live in the app

## What was seen

Guided Results > Add Grid code & electrical design (offered beside the finished study) sets edited_since_study, drops the solve (LCOH 204, LP objective blank), and the grid study then says "The network was edited after the study ran". The study must run again before grid checks can.

## Where to look

Which field of the scope change moves the study basis was not isolated. Decide whether scope belongs in it; at least say so before the click.
