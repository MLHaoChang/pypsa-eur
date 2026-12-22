<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 36 Converters that control voltage in the planning study

Status: needs-triage
Size: M
Review: GK GridSpine
Source: plan of issue 30, question 3
Evidence: READ-ONLY
Related: 30
Blocked by: 30

## What

In the load flow, a wind, solar or battery converter exchanges a fixed reactive power, 0 unless a value is stated. A real one often controls the voltage at its bus within its reactive limits. No project states the control mode today.

A power factor of 1.0 is cautious for low voltage and not for high voltage, so the study can miss a voltage that is too high.

## Fix and acceptance

- [ ] The control mode and the reactive limits are stated per converter, each with its source; without them the fixed power factor stays, with its note
- [ ] A converter in voltage control holds its set point until it reaches a limit, in the base load flow and in every N-1 and N-2 outage
- [ ] The RAW file states the same mode and limits
- [ ] A study without voltage control stays byte-identical

## Files

`gridspine/static/loadflow.py`, `gridspine/static/contingency.py`, `gridspine/handoff/raw_writer.py`
