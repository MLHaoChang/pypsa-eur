# Equipment schedule disagrees with the Investment table of the same run

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

Same campus run. Investment buys site transformer 3 x TR 33/11 25 MVA, switchgear GRID 2, DC_MV 12, IT_BUS 5, total 6.80 M EUR. `equipment_schedule.xlsx` lists site transformer 1 x 50 MVA with no price and no 'declared above chosen' remark, switchgear 1, 10 and 3, and prices adding to 2.82 M EUR.

## Cause and suggested fix

`services/*equipment_schedule*` counts bays on the drafted network and lists the recommended rating, not the purchase. #3037 is open on the Electrical design readers: file only until it lands.

## Comments

- 2026-12-22 (builder): reproduced. A separate cause: no dispatch solve is involved. The schedule reads the sizing table and counts bays on the drafted campus; Investment lists the purchase.
- 2026-12-22 (GK A plan verdict, verbatim):

  > GK A (66), dc-expert 02/07/08 plan: GO for PR 1 on the engine and adequacy side (fallback, FMECA, COPT, workbook FMEA) with V1–V7. The new /results/capacity route and the three frontend pages are GK B's, so send them the same plan. PR 2 (07) waits for the coordinator's answer and gets its own plan check. Record this GO verbatim under ## Comments in the issue files (GK A (43)).
  >
  > Q1: yes, with V1. Q2: yes, use the study's cfg, under V2. Q3: a follow-up is fine, under V5.
  >
  > V1 (Q1, the named reason): the row names each unit left out, with the size the out-of-date study gave it (genset_new 36.67 MW). It shows wherever the COPT, FMECA or workbook headline shows, not only in a footnote list. Every consumer surfaces the same reason, from one helper, and none falls back silently (GK A (60) 5). Check owner decision PG13-STALE-1 (typed stale reason for out-of-date runs) and reuse its reason type if it fits.
  > V2 (Q2, one pair): the network and the cfg come from the same fallback() answer, never the study's network with the live cfg or the reverse. Test it with a live cfg that differs (ens_cap_permyriad) and assert the study path uses the study's value.
  > V3 (freshness bracket, GK A (58) 2, (59) 3): after the read, re-resolve and compare the held state's identity and revision, plus every _state input the payload reads (eh_study, the report, fmea_sweep). On a change, take the live path or refuse by name, never a mixed answer. Test it by swapping the held state between the read and the check through the real route (GK A (61) 1).
  > V4 (08, completeness): when fallback() answers but eh_study, the report or fmea_sweep is missing, refuse by name or disclose it. Never let study_fmea_args return {} and silently compute a fresh class A COPT. Test it with each one missing. Also add a test that the workbook FMEA rows equal /fmea_modes row for row, including class B.
  > V5 (Q3 and coverage): list every reader of get_network() under results and adequacy in the PR body, classified as moved to fallback in this PR, follow-up (POST /mc, ELCC candidates) or not run-derived, with file:line. File the follow-up as one issue citing this PR.
  > V6 (d): a common-cause or maintenance group naming a unit the study network lacks gets a named 422 that names the group and the unit (GK A (62) 2: check the text that reaches the user). Test it.
  > V7: a live LOPF still wins and stays byte-identical to master on a run without a study. Tests red first, as you listed. mutants.py on the touched engine functions, survivors argued (GK A (63) 1). One release-note fragment. SAGC-1.
- 2026-12-22, owner decision EQUIP-SCHED-1 (relayed by the coordinator): the equipment schedule lists what the study bought. Transformers, compensation, cables and switchgear take number, rating and price from the Investment table, with the calculated requirement kept as the reason. If the study ran without the investment step, it shows the calculated sizes and says so. Its own PR.
