<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21a No organisation admin can turn web research on

Status: needs-triage
Review: GK B + UX
Blocked by: #3031 (shared page)
Size: S-M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

LG21-DEFAULT-1: research is off until an organisation admin opts in. Nothing writes the setting, so it takes a database edit. #3031 (market prices) is in review and adds a second per-organisation switch, and changes no frontend file.

## Evidence

- pypsa-gui/backend/db/models.py:33 `research_fetch_enabled`; its only reader is pypsa-gui/backend/harness/providers/research_egress.py:154; no route or frontend file mentions it

## User impact

Web research cannot be used by anyone.

## Proposed fix

One admin setting page for both switches, with an audit row for each change.

## Acceptance criteria

- [ ] An organisation admin turns research on and off in the app; a member cannot.
- [ ] Each change is recorded.
