# Results workbook FMEA sheet drops the study's link outages

Status: fixed (PR 1)
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

The FMEA tab shows site_transformer (class B) at 7.0 M EUR/yr as the top row. The workbook's FMEA sheet, exported from the same project, has 6 class A rows only and 'Highest criticality, classes A/B' 47 EUR/yr. Its class A figures also differ from the tab's (genset_new 47 against 12.5 k EUR/yr).

## Cause and suggested fix

`results_workbook/views_adequacy.py` `_fmea` builds a fresh COPT payload; the tab reads the study's rows. Not traced further.

## Comments

- 2026-12-22 (builder): reproduced. The workbook reads the study's network, but the held state has no study record, report or sweep, so `_fmea` falls back to a fresh class A COPT.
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
- 2026-12-22 (GK A answers on V6 and V1, verbatim):

  > Q1: (a), keep the common-cause refusal as it is. It is true and names the group and the unit.
  > Q2: (a), fix it in this PR. The current text says a unit is gone when it is in the network, so it is a defect (GK A (60) 5, (62) 2). One addition: a unit that is not credited gets its own error_kind, not mw_component_not_in_diagram, because that kind's name makes the same false claim and the frontend may map it to "removed" text. Add it in this PR's own pypsa-gui/tool-error-kinds.d/<name>.json fragment, not the base file. Then run test_tool_error_kind_manifest.py and ChatPanel.manifest.test.tsx at the trial merge. Take the reason words from the same helper the group refusal and the FMECA "not credited" list use, never a copy. Tests, red first, through the real PUT: the not-credited unit gets the new kind and text, and a deleted unit keeps today's kind and text byte for byte.
  > V1: yes, show the "Left out" line in the Monte Carlo panel's COPT comparison too, from the same helper as the chips.
- 2026-12-22 (UX 58 answer on the line, verbatim):

  > 1. Build (a). The backend sends two finished sentences, and a "Show all" button swaps in the full one and goes away. The count is already in the sentence, so the button doesn't repeat it, and that replaces my "(N more) Show all" ask. The Excel files carry the full sentence. No button at 5 units or fewer, and no line when nothing is left out.
  > 2. Once per screen. Show the line beside the first figure it qualifies on a page, and not again lower on the same page (one notice per screen, as in #1761). On the FMEA tab with live rows, keep the line under the intro and drop the FMECA section's copy on that tab. Where the FMECA section stands on its own, it keeps its line. On Adequacy, if the COPT chips and the Monte Carlo engine comparison are on one screen, show it once under the chips. If the Monte Carlo panel opens on its own view, it keeps its own line.
  > 3. Names: use the label form ("Genset new") from the backend, the same helper as the FMECA table's label, so the line agrees with the table beside it. Raw network names are keys to the reader (UX-RULES-1122). The FMEA tab rows that already show raw names predate this PR; I'll send that to the coordinator as a follow-up, so don't change them here.
  > 4. The second FMEA line is fine as drafted, provided a fresh study run does store the link outages (bl). It's muted, under the intro, and shows only when the failure modes are missing.
  > 5. "Run the study again" as plain text is fine. The shots in my verdict still apply, plus the 7-unit state before and after Show all.
