<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Every reliability result says that no load flow is run

Status: ready-for-human (built on claude/reliability-network-wording, in review)
Size: S
Review: GK A2, UX
Decision: RELIABILITY-NETWORK-1, step 1. UX (63) GO on 22 December with the words below.
GK A2 (6): GO on 22 December, with conditions at the end of `../handoff.md`; they cover more places than the list below.

## Full text, one shared builder in the backend

1. Always: "No load flow is run for the outages, so hours lost because a line, cable or transformer overloads, or a voltage leaves its limits, are not counted."
2. Only what the run included:
   - grid connection sampled (not a firm block, not islanded): "Outages of the grid connection are included."
   - every must-stay-on feeder counted, one: "Outages of the feeder to a must-stay-on load are included."
   - every one counted, two or more: "Outages of the feeders to must-stay-on loads are included."
   - some counted: "Outages of N of the M feeders to must-stay-on loads are included." A feeder that is only bounded, or has no outage data, is not counted.
3. Last: after sentence 2, "Outages of other lines, cables and transformers are not counted."; without it, "Outages of lines, cables and transformers are not counted."

A result stored before this PR shows sentence 1 only, with no hint to run again.

## Places

- Monte Carlo panel: own line above the amber warning, `text-[10px] text-muted`, no box, no icon, only with a result.
- COPT screening: visible muted line under the chips; sentences 1 and 3.
- Study certification block: muted line directly above the scope note.
- Guided: muted line directly under the verdict: "Internal cables and transformers are not checked for overload during outages." Full text in Details. Shown for Certified, Not certified and Not decided; hidden without a verdict; once per screen.
- Outage sweep, one line above the table: "Each outage is solved again with the power limits of the links, lines and transformers. No load flow is run, so voltages and reactive power are not checked."
- Report and chat: the same full text from the same builder.

## Check first

- [x] UX asks to confirm that only the import Link and the must-stay-on feeders are ever out. Read so far, not tested: the Monte Carlo panel's run samples units and trusted import Links; `critical_feeders.loop_note` says that this view leaves the feeders out, and only the certification adds them.
- [x] A contingency solve never runs the AC step when Load flow is on in the settings. If it can, UX rewords the sweep line.
- [x] Other views that say an outage is survived without a load flow (reliability diagram, FMECA, contingency dispatch, backup and island survival): the coordinator wants these to say so too. UX has not seen words for them.

## Tests and shots

- Parity of UI, report and chat texts. One case each: grid only, one feeder, two feeders, some feeders, neither, stored result. The frontend shows the backend's text and does not rebuild it.
- `.small.png` shots: Monte Carlo panel, screening, study block, sweep in Expert; Guided verdict with Details open. Light for all, dark for the Guided one.

## Files

Payloads: `services/adequacy/mc_loop_runner.py` (result dict), `copt_endpoint.py`, `eh_study.py` (certification payload), `sweep.py`; `study_report.py`. UI: `McPanel.tsx`, `adequacy.tsx` (`CoptChips`), `EhReferenceDesignPanel.tsx`, `hubDesign/`.
Overlap: #3085 and #3092 touch the same surfaces; whoever is second keeps the other's rows. The engine fixes let these lines go first.

## Checks, read in the code on 22 December

- Only import Links, and in the certification the must-stay-on feeders, are ever drawn out in the Monte Carlo runs. An applied common-mode event also takes its import Link down (study and front only).
- `run_contingency_sweep` keeps `run_ac_pf_after_lopf`, so with Load flow on the AC stage runs after each contingency and its result is ignored. Hence the sweep line without "no load flow is run".
- FMECA and the reliability diagram draw transformers and feeders as failing parts, so sentence 3 does not hold there.

## UX (63), 22 December, second answer

1. Sweep: "Each outage is solved again with the power limits of the links, lines and transformers. Voltages and reactive power are not checked." With stress scenario rows it starts "Each outage and stress scenario is solved again".
2. "Outages of 1 of the 2 grid connections are included." when only some are sampled.
3. Loops: full text, muted, above the amber warning, only with a result.
4. Front: full text, muted, once, under the notices, only with a sampled point.
5. ELCC and portfolio: covered by the Monte Carlo panel's one line.
6. FMEA rows, on screen (muted, once, above the table) and in the workbook (label and text in one wrapped cell under the table); each only when such rows exist: "Generator outage rows: " + full text; "Link outage rows: " + sweep line; with scenario rows "Link outage and stress scenario rows: " + the second form. Where the table shows only class letters: "Class A rows: ", "Class B rows: ", "Class B and C rows: ". No note for class D. Take the class from the row's data. Tell UX if screening figures appear in other classes.
7. Diagram: "Only outages of the parts shown in the reliability diagram are counted. No load flow is run, so hours lost because a line, cable or transformer overloads, or a voltage leaves its limits, are not counted." FMECA sheet of a workbook without the diagram: "… of the parts listed in this FMECA are counted. …". Check that the list and the diagram hold the same parts; tell UX if not.
8. Contingency dispatch: unchanged.
9. Stored certification: each sentence only if the stored data has that field. No grid connection field: no sentence about it. No feeder field at all: sentence 1 only. A missing field never reads as "not included". Tests: a stored report with both fields, and one from before the feeder check. Stored Monte Carlo, loop and front results: sentence 1 only.

Extra shots: one loop panel, the front, the FMEA table with both notes (Expert, light). Workbook notes as text in the PR body. Send UX the island survival view once checked.

## GK A2, 22 December: plan GO

- The sweep line is right. Name only the kinds the project has: no "lines" on a project without lines.
- LP target, reserve margin, frontier and contingency dispatch left out: agreed.
- Settle, with the line or a reason in the PR body: `dtc.py`, `redundancy.py`, `island_survival.py`; `rbd.py`, RAM and the availability figure beside the FMECA; every place that repeats the certificate or LOLE (grid-readiness scorecard, business-case report, compliance pack, campaign log). Grep the readers and list them.
- `mc_adequacy` equal bit for bit and `baseline_key` the same string as master's.
- "No fact" and "none counted" are different texts; test both.
- Test xlsx, report files and chat on their real routes with a result file written by master.
- Name session_01G7qCumPv8HxyLZpamr7vDj (`step_h` on `MCInputs`, `mc.py`, `eh_report.py`) and the open PRs on the same files in the PR body.

## Built, and what is different from the plan above

- One builder, `services/adequacy/network_note.py`. The text is added when a result is read and is never stored, also not in a run's evidence.
- A connection of 0 MW, or a part with a failure rate of 0, is not claimed as "included". While a loop can still build a connection of 0 MW, nothing is said about it.
- A stress scenario that did not solve is still named as a stress scenario.
- A sweep saved before this change does not name its limits: "Each outage is solved again. Voltages and reactive power are not checked."
- The summary of a report names the result beside each text, because the certificate and the Monte Carlo run can leave out different outages.
- Words UX has not seen: "Stress scenario rows: " for a table with only class C; the sweep text without limits.

Without a line, and why:

| Place | Reason |
|---|---|
| `dtc.py`, `redundancy.py`, `island_survival.py` | Each solves a fixed plan again with the power limits held, and draws no outages. They give no hours of shortfall. |
| `rbd.py`, availability and RAM beside the FMECA | The line for the diagram stands above the FMECA table and in its sheet. Guided shows neither. |
| Grid readiness row and its chapter, `eh_review`, "why this number", compare, Summary, the RAM summary bullet | They repeat a figure whose own screen has the line. A line in the readiness row would change the stored evidence of a report. |
| `study_chain/availability.py` | It turns an availability into hours; no run. |
| Business case, campaign log | They show no such figure. |
