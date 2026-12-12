<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01a The cost, reliability and CO2 front in chat

Status: done
Model: claude-opus-5-5
Review: GK A + UX
Blocked by: none
Size: M
Source: issue 01. The front shipped without a chat tool (not_via_chat entry `multi_objective_front`, disposition `unbuilt`).
Severity: minor

## Problem

The front's routes have no chat tool, so the assistant cannot run the study, read its points, or use a design:

- `GET /api/results/front`
- `POST /api/results/front`
- `POST /api/results/front/abort`
- `POST /api/results/front/apply`
- `GET /api/results/eh_front`

A user who asks in chat which designs are on the front, or to use one, is pointed to Results › Adequacy (Expert) or the Guided Results card.

## Fix

Add chat tools that start and stop the study, read the points in the panel's words (`pages/results/front/frontModel.ts`), and apply a point through the same revision-checked route, with the apply behind the usual confirmation. Then drop the `held-by-spec` route-parity declarations that point here and move the not_via_chat entry `multi_objective_front` off `unbuilt`.

## Comments

- 2026-12-08, GK A (47) plan verdict: GO on the engine-facing parts. Q1 (a): delete the not_via_chat entry, since every route it listed is served. Q2 (a): a separate `abort_multi_objective_front` in the fragment. Conditions: F1, test the campaign charge against literal solve counts for two (levels, caps) shapes and against a counted run; F2, the apply binds the point the user saw (only source `front`, the card shows index, label, level, CO2 cap, cost and built assets, and the dispatcher re-reads `/results/front` and refuses when the row changed or the revision moved); F3, an out-of-date read says the panel's text and the apply is refused, tested through the tool; F4, "not judged" never reads "on the front", and "not read" sizes never read as zero; F5, a 204 gives no_data naming the missing run. The harness surface goes to GK B (GK-SPLIT-1).
- 2026-12-08, UX (42): no objection to the placement. Wording: "the cost, reliability and CO₂ front", "CO₂", and an apply card worded like the panel's "Use this design". Pin the card titles in a test. Shots of the card (Expert and Guided, light) and of one chat answer go in the PR.
- 2026-12-12, builder: shipped in PR #2462 (merged 2026-12-09; GK A, GK B and UX OKs on the PR). The not_via_chat entry `multi_objective_front` is gone and no held-by-spec route-parity declaration points here. Follow-ups are in 01b and 01c.
