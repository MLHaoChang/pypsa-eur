# All results: grid checks

Status: ready-for-agent
Blocked by: 53

Package C4 of `../plan.md`, step 5 of its order. Builder track: **Results**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check, GridSpine.

Build order (files, slices, tests): `../orders/56-all-results-grid-checks.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Loadings, voltages, fault levels, protection, harmonics, frequency, compliance per case.

## Done when

Every check says passed, failed or not checked with its reason.

## Functions (16, `../../one-template-2026-12-30/functions.tsv`)

- C36: Check power quality at the connection point and record it
- F19: See the grid readiness scorecard
- F20: See electrical investment: transformers, switchgear, cables, costs
- F21: See connection-point compliance per case
- F22: See reactive power, compensation and unit P-Q curve
- F23: See transformer loading and tap positions
- F24: See short-circuit levels against switchgear (IEC 60909)
- F25: See harmonic scan, filter design and current distortion
- F26: See voltage dips, motor starts and process restart
- F27: Check verdicts at other load power factors and see notes
- F29: See and download the equipment and switchgear rating schedule
- F30: List owner assets
- F67: Upload PowerFactory results and compare them
- G33: Voltages and reactive flows from AC power flow
- G43: Compare connection options by intent (run, pick a row)
- N12: Relay and earth-fault results of the island study
