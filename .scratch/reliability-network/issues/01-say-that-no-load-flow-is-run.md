<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Every reliability result says that no load flow is run

Status: ready-for-agent
Size: S
Review: GK A2, UX
Decision: RELIABILITY-NETWORK-1, step 1. UX (63) GO on 22 December with the words below. Not started.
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

- [ ] UX asks to confirm that only the import Link and the must-stay-on feeders are ever out. Read so far, not tested: the Monte Carlo panel's run samples units and trusted import Links; `critical_feeders.loop_note` says that this view leaves the feeders out, and only the certification adds them.
- [ ] A contingency solve never runs the AC step when Load flow is on in the settings. If it can, UX rewords the sweep line.
- [ ] Other views that say an outage is survived without a load flow (reliability diagram, FMECA, contingency dispatch, backup and island survival): the coordinator wants these to say so too. UX has not seen words for them.

## Tests and shots

- Parity of UI, report and chat texts. One case each: grid only, one feeder, two feeders, some feeders, neither, stored result. The frontend shows the backend's text and does not rebuild it.
- `.small.png` shots: Monte Carlo panel, screening, study block, sweep in Expert; Guided verdict with Details open. Light for all, dark for the Guided one.

## Files

Payloads: `services/adequacy/mc_loop_runner.py` (result dict), `copt_endpoint.py`, `eh_study.py` (certification payload), `sweep.py`; `study_report.py`. UI: `McPanel.tsx`, `adequacy.tsx` (`CoptChips`), `EhReferenceDesignPanel.tsx`, `hubDesign/`.
Overlap: #3085 and #3092 touch the same surfaces; whoever is second keeps the other's rows. The engine fixes let these lines go first.
