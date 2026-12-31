<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 "Make three futures" is refused on the DC template: a partial month

Status: needs-triage; partly done (#2552), checked 2026-12-30; left: The refusal offers naming the three futures by load growth or fuel price, but no screen or chat tool lets the user do that before creating them, so the one-week data centre template still needs a full year.
Type: bug
Confidentiality: SAGC-1. Public standards and generic engineering only.
Source: DC COH 03 (PR #2642), found 2026-12-12 while taking shots. UX (46) asked for it to be filed.

## Problem

On a fresh project made from the "Data Center Energy Hub" template (Guided, §8 Goal / Scenarios), pressing "Make three futures" is refused:

> …time base fails that (2030-07 is a partial month (7 of 31 whole days))

The stress bundle refuses a partial month by name (`services/adequacy/stress_bundle.py` around line 272, from `dc-template-study-chain` issue 11, criterion C2). The template's own snapshots end part-way through a month, so a user of that template cannot make the three futures at all, and the Availability target field and the rest of the Three futures block can't be reached.

## Acceptance criteria

- [ ] On a fresh project from the DC template, "Make three futures" succeeds, or the template ships a time base the stress bundle accepts.
- [ ] If the refusal stays for other networks, its sentence tells the user what to change (the time base's end date, or where to set it) instead of only naming the month.
- [ ] A test builds the bundle on the template's own time base.

## Likely files

`services/adequacy/stress_bundle.py`, the DC template's snapshot/time-base definition, `services/study_chain/bundle.py`.
