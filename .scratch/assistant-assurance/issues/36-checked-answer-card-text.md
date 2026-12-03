<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Checked-answer card text: rounded numbers, percent IRRs, no raw ids

Status: ready-for-agent
Model: claude-opus-5-5
Review: UX + GK B
Blocked by: none
Size: M
Type: task
From: UX (32)'s OK on #2077 @1a45519a, not blocking.

Problem: the checked answer's server text (harness/assurance.py ~l.718 and the profiles' notes) prints values with repr and joins notes raw, in /1 and /2: float noise ("1.6800000000000002 h", "4.132231404958667 USD", over-precise "10.0000%"); IRRs print as fractions, not percent; raw "analytic_convolution" in COPT notes; "; "-chained clauses; the paste-tip banner sits in the chat shots.

Scope: round for display and show IRRs as a percent without changing the checked value or its hash contract (a display layer, or a new profile version under AA-V1-CHANGE-1 if the text is part of it); words for raw ids; split chained clauses; shots without the paste-tip banner.

## Comments

- Plan GO, GK B (81), with conditions: G1 a record stored by master's code replays and re-verifies unchanged (fixture captured from master); G2 only measured quantities are rounded, never ids, years, periods, profile versions or snapshot counts; G3 a rounded value never reads equal to, or on the wrong side of, a limit (0.99996 and 1.00004 against 1, both ways); G4 None and non-finite print "not available", negative IRR "-3.2 %"; G5 block values and facts stay exact; G6 list every reader of a changed string; run tests/assurance_acceptance and test_pilot_evaluation at the trial merge; G7 fixed separators, one test under another locale; G8 mutants on answer_numbers.py and the switched call sites.
- Plan GO, UX (39), with conditions: (1) money in the app's money() notation ("€ 1.2 m", "-€ 4.6 m"); (2) IRR as "13.07 %", no "a year"; (3) no "; " chains, nested brackets, raw ids or engine keys in the card text, pinned by a test over the built strings; (4) shots of investment-case/3 and copt-screening/2 in light, one in dark. Scope of (3) proposed to UX: the shared scope/fact lines plus the investment and COPT profiles here; the other profiles' notes and disclosures as a follow-up.
