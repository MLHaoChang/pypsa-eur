# Results Summary says 'No control results yet' / 'No reliability result yet' although both exist

Status: needs-triage (rechecked 2026-12-22: after a study the Expert reliability row now shows energy not served but hides the failed certification, see e2e-2026-12-22/dc-expert/issues/01; the Control row was not rechecked after an island study)
Severity: major
Area: dc (walkthrough e2e-2026-12-09), step: Results → Summary (Expert)

## What happened

After running the island study (Grid study → Run cost-of-islanding study, HTTP 200) the Control tab shows the island report (UPS-bridged: cost of island capability €2.3 m/yr, inputs and control modes). The Summary tab, opened after the run, still reads 'Control: No control results yet: run the island study on the Island & ride-through tab.' The same Summary says 'Reliability: No reliability result yet' although the reliability study and the Stress & FMEA table (8 single points of failure listed) exist. A user trusting the Summary would re-run work that is done. Same family as DC-02.

## Suggested fix

Make the Summary rows read the same stores as the Control and Reliability tabs (sidecar island report, adequacy and FMEA results), or refresh them when a run finishes. Results readers are held by #2409; file only.

Shots: shots/59-control.small.png, shots/32-results.small.png
