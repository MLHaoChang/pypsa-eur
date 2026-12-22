# Raw ids and field names appear in user tables

Status: needs-triage (rechecked 2026-12-22: still there; the island tables show bess_new, gfm_droop, Island-rocof-block, not_determinable_hours)
Severity: polish
Area: dc (walkthrough e2e-2026-12-09), step: Stress & FMEA, Island

## What happened

FMEA 'What fails' lists site_transformer, grid_supply, genset_new; Island 'Assumed fields' lists droop_pct, i_max_pu, k_gfm_min, pf_rated, H_s, T_g_s, xd_sat. The first is read by Guided users (Improve → See the risk table).

## Suggested fix

Show the component's display name in the FMEA column (the Improve card already uses 'Site transformer', 'IT bus'). Results readers are held by #2409 for part of it; file.

Shots: shots/56-fmea.small.png
