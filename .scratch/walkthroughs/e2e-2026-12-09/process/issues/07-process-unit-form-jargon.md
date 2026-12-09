# Process walk 07: Process unit form: 'Efficiency 6,250 %', 'Port 2 efficiency -62.5', 'Start method dol', 'Ride-through curve 15:1, 30:0.2, 50:0.05'

Status: needs-triage
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Expert > Links > mill_1 (shot 21): the Properties form shows the grinding link's efficiency as '6,250 %' and 'Port 2 efficiency -62.5' (its throughput conversion, 62.5 t of ore per MWh), the start method as the code 'dol' (direct on line), and the ride-through curve as bare 'seconds:fraction' pairs, with no unit or help.

## Why it matters

The motor-start and ride-through inputs (grid-to-process 12, 18) are the point of the study, and the user cannot tell what to type or what 'dol' means. A percentage above 100 on a mill reads as an error.

## Suggested fix

For a process unit show the throughput conversion as 't per MWh' (or 'MWh per t'), spell out start methods ('Direct on line', 'Star-delta', 'Soft starter', 'Drive') in a select, and label the curve 'Voltage dip (%) : ride-through time (s)'. Touches the properties form; a design call on the units, so filed for the UX reviewer and owner.

Files: frontend/src/layout/properties/AssetFields.tsx, utils/processUnit.ts
