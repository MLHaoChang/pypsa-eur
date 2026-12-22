# H2 and ammonia walk 14: matpower export wrong

Status: needs-triage
Severity: major
Evidence: seen live in the app (file opened)

## What was seen

eh_h2_hub .m file: the process load has Pd 0 (time series ignored), Pg is half of p_nom, the hydrogen bus is a 1 kV AC bus with a 25 MW load, built wind_new and solar_new have Pmax 0, links and storage are dropped, and there is no reference bus. The dialog says only "AC-only".

## Where to look

pypsa-gui/backend/routers/io.py:269-293, about 30 lines.

## Repro

`../repro/`: rev-export/drive.py
