# Shared walk 03: The results workbook names the wrong run

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

A run started with the Run button is not recorded as a run. On the live app the workbook's About sheet credited a 03:50 solve to the 03:48:59 queue run, whose inputs differed (supply price 110, then 140). An investment-case run is also taken as "the run".

## Where

`routers/results.py` `_workbook_run` takes the latest completed run of any kind. Match the record's kind and fingerprint to the solve on the network, else say "not recorded"; decide whether the Run button should record a run (`start_foreground_run` is called only from the chat loop).

## Evidence

Seen live; the investment-case variant in-process by the code review.
