<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 No party board: value flows between parties have no editor (K4–K7)

Status: done
Owner: SCU04-K4K5-1.
Blocked by: 03
Design: `.scratch/project-workflow/commercial-finance.md` §7 rows K4–K7; design.md:318–322. Owner decisions: D5 (C5 + C6, then C7, C8, C9).
Source: gap review 2026-11-21, design map.
Model: opus (K4, gated finance), then sonnet (K5–K7). Review: GK B (finance) + UX.

## Problem

The design makes the party board the only `ValueFlowConfig` editor: party tags on contracts, per-stream splits, a per-party "my view" against BAU (K5), sector party templates (data centre, e-mobility, C&I, IPP, K6) and offsite PPAs on the board (K7). None is built or filed. `ipp-renewables-bess/01` covers only the PPA share.

## User-visible impact

A multi-party site (landlord, tenant, IPP, offtaker) cannot be set up, so the business case shows one party's view only.

## Question for the owner

1. **(Recommended) K4 then K5 as two packages after K1**, with K6 and K7 filed when K5 merges.
2. K4–K7 as one planned stack, opened together after K1.
3. Not on the roadmap now.

## Acceptance criteria (K4)

- [x] A board in section 7 lists parties and the streams between them. Each stream's split is editable and saved into `ValueFlowConfig`, which no other screen edits.
- [x] The investment case reads the board's splits, with a hand-oracle test on a two-party case.
- [x] End to end in the real app: on the data-centre template, add a landlord and a tenant, split the grid bill 70/30, run, and see both parties' NPV in Results.

## Likely files

`pypsa-gui/frontend/src/pages/commercial/StreamSplits.tsx`, `splitsModel.ts`, `ParticipantsDesigner.tsx` (there is no `PartyBoard.tsx`), `pypsa-gui/backend/services/value_flows*.py`, `pypsa-gui/backend/routers/results.py` (value-flow routes).

## Comments

**2026-12-18 audit (still open).** `PartyBoard.tsx` and K7b offsite PPA cards (#2801) are merged. K4 boxes stay unticked: not shown on master are editable splits saved into `ValueFlowConfig`, the investment-case hand-oracle test and the data-centre end-to-end; K5/K6 unverified.

**2026-12-19 audit and close (K4).** The 12-18 audit missed the K4 backend (#2746) and UI (#2757). The three boxes are met on master `b8b2cd7d`:

1. **Editable splits, one editor.**
   - The board is "Streams between parties" in 7e: `pages/commercial/StreamSplits.tsx`. A share is edited at :63-65, a split removed at :74 and added at :89-97.
   - "Save participants" (`ParticipantsDesigner.tsx:455`) sends `putValueFlows` (:189). That is PUT `/simulation/commercial/value_flows` with If-Match (`routers/simulation.py:1113`). The splits are stored as `ValueFlowConfig.splits` (`models/commercial.py:129`).
   - It is the only frontend writer. `saveCommercial`/`saveCommercialIf` drop `value_flows` (`api/commercial.ts:284-309`). PUT `/solver_config` refuses a change with 422 `value_flows_via_dedicated_route` (`routers/simulation.py:744`, tested in `test_value_flow_config.py`).
   - Guided and Expert section 7 mount the same component (`CommercialShell.tsx:106`). Chat's `define_participants` goes through the same route (`services/chat_tools.py:2741`).
2. **The investment case reads the splits.**
   - `services/commercial/participants.py:812-873` builds the split legs into the ledger; `services/results/finance_case.py:311` scopes the parties; `services/finance/report.py:836` computes the party NPV.
   - Hand oracle on a two-party case: `tests/test_value_flow_splits_case.py:63` (`test_a_70_30_bill_split_by_hand`).
3. **End to end, real app.** Re-run on master with `.scratch/site-commercial-ux/shots/k4-e2e/shoot.mjs`: data-centre template, site located, Landlord and Tenant added on the board, energy bill split 70/30, saved, solved, case run. Shots are in `shots/k4-e2e/`, light and dark:
   - `-1` the saved board;
   - `-2` Results › Participants: Landlord pays 6,745,200 and Tenant 2,890,800 a year, exactly 70/30;
   - `-3` "NPV by party": Landlord € 0 and Tenant € 0. Both are incremental against the site-today counterfactual. The DC design does not change grid import, so each party's bill share is the same in both cases. The nonzero case is K5's (issue 15). The report holds `-0.0`, and the card renders `€ 0` with no minus sign (shot `-3`).

   Oddities seen, not fixed here:
   - The stored tenant share reads `0.30000000000000004`. This is by design: `normalisedSplits` (`splitsModel.ts:123`) puts the float residue on the last party, so the server's exact sum-to-1 holds.
   - The template's site party is named "site".
   - Issue 14's normalisation and the oracle tests are still open.

**K5–K7 (out of scope, as found).** Issues 15 (K5), 16 (K6) and 17 (K7) read `Status: done`, but issue 15's acceptance boxes are unticked. That inconsistency is left for issue 15's owner; this PR does not touch it. Issue 14 (the K4 follow-ups) is still `ready-for-agent`.
