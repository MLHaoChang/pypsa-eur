# Equipment schedule disagrees with the Investment table of the same run

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

Same campus run. Investment buys site transformer 3 x TR 33/11 25 MVA, switchgear GRID 2, DC_MV 12, IT_BUS 5, total 6.80 M EUR. `equipment_schedule.xlsx` lists site transformer 1 x 50 MVA with no price and no 'declared above chosen' remark, switchgear 1, 10 and 3, and prices adding to 2.82 M EUR.

## Cause and suggested fix

`services/*equipment_schedule*` counts bays on the drafted network and lists the recommended rating, not the purchase. #3037 is open on the Electrical design readers: file only until it lands.
