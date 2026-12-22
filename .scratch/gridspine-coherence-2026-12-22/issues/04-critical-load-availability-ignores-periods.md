<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 Critical-load availability counts retired and future units

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, s10 re-run by the review: `repro/C/s8_capex.py`, `s9_rbd_period.py`, `s10_rbd_period_peak.py`
Related: Same fault as ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/10; build once, there or here

## What

`template_rbd` builds one diagram from every asset in the table and the highest peak of the horizon. It ignores `active`, `build_year` and `lifetime`. On a modified staged case it reports 121.7 h/yr; each period's own assets and peak give 46.3 (2027), 62.0 (2030) and 325.4 h/yr (2035). The mix "meets target" verdict, the RAM stage, the FMECA, the contingency dispatch (DC 27) and the chain feedback driver (DC 32) all call it.

## Fix and acceptance

Compute every period, report the worst as the headline and list every period (owner decision STAGED-OUTAGE-1). A single-period network keeps its value unless an asset is inactive.

- [ ] Per-period values equal a single-period network holding only that period's assets
- [ ] DC 27 and DC 32 callers take the same value; coordinate before changing the signature

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/adequacy/rbd.py:477, 598-817`, `services/study_chain/mix.py:749`, `bundle_chain.py:261`

## Comments

**2026-12-22 · Owner answer, relayed by the coordinator.** STAGED-OUTAGE-1: the headline is the worst period, with every period listed.

**2026-12-22 · GK A (67), plan verdict: GO, verbatim.**

GK A (67): GO on "Staged availability" PR 1, with rulings A-C and conditions S1-S10. Record this verbatim under ## Comments in the issue file.

RULINGS
A: yes, your proposal. If any period that has critical load refuses the floor, no floor is handed on, and the RAM stage is skipped with a reason that names every refusing period. That follows GK A (53) on #2690: never done without its floor. The skipped record also lists the availability of each period, so the user sees more than a missing floor.
B: yes. Each entry in `periods` carries that period's own single points of failure. It also carries that period's own `truncated` and `capped` flags, because a capped search never claims there are none.
C: yes, in this same PR. On a staged network the all-periods diagram is marked in `assumptions`, and `system_metric` and `ram_exchange.constraints_out` refuse it by name. `feedback_template.ram()` calls `constraints_out` outside its try, so its change to the shared function must land in the same PR or that loop crashes. If the DC 32 session has not answered, you make that change and tell them.

CONDITIONS
S1 Connection dates. `template_rbd` counts the grid import at its full rating and never reads the energization schedule. The shipped eh_datacenter_staged has a 55 MW connection with only 15 MW energized in 2027. In a period view, an import's capacity is the smaller of its solved capacity and `energization.energized_mw_by_period` for that period. Test it with a period whose peak is above the energized MW. If this moves your 46.3 h/yr for 2027, report the new figure and why. Leave flat networks as they are and file the same gap there as a follow-up.
S2 Vintages apply to every credited component, links and branches as well as generators, through the same `capacity_by_period` rule.
S3 A flat network gets no new keys: `period` and `periods` appear only on a staged network. Pin the flat payloads of mix, RAM and FMECA against whole-dict literals recorded on master.
S4 Worst period = lowest availability, and a tie goes to the earliest period. Each `periods` entry also has `eue_mwh_per_year`. A period without critical load is listed with its reason and never ranked.
S5 Floor: the largest cover and the largest k are taken separately, because `with_ram_floor` reads the MW and `with_ram_k` reads k. The record names the period each came from.
S6 Derates: a generator that serves only in periods with no diagram gets no derate, so planning would credit it at nameplate. Name it in the record, never leave it silent.
S7 Old records. A RAM record, or a stored mix figure, written before this PR on a staged network holds the all-periods figure, and its network fingerprint still matches. It must not read as current. Show it as out of date with a plain reason. Test it with a stored old-form record.
S8 Common-cause groups: a group with fewer than two members in service in a period is not applied in that period and is named; it never raises. The FMECA counts common cause and the mix figure does not, so their worst periods can differ. The payload says which basis it used.
S9 The period view must be a real test, not the code against itself. Compare each period with a separately built single-period network, with a peak and an outage rate that differ per period. Mutants to kill: the wrong period's snapshots, the activity mask dropped for one component class, the best period instead of the worst, the refused period skipped, the schedule cap dropped.
S10 In the PR body, a before/after table for all shipped staged templates and the modified case. If the diff passes about 1,500 lines, split it: engine, mix, RAM and DC 32 first, then FMECA and its readers.

The PR needs a second pass, because it changes a headline figure. It needs no security review, unless a route's input or a file path changes.

**2026-12-22 · Slice 1 is #3080; left for slice 2** (ruling B, S8, the FMECA part of S3, GK A2 (2) F1 on #3080).

- [x] The FMECA and the RBD panels still read `template_rbd(n)`. On a staged project they show the all-periods figure.
- [x] On a flat project with an inactive asset they still count that asset, while the mix and the RAM stage leave it out: 0.9945 against 0.8798 with `grid_supply` inactive on the flat data centre. On a flat network every availability figure must come from the same assets. Check that a stored common-cause group or maintenance window naming an inactive unit is still handled.
- [x] Test: the mix, RAM and FMECA figures of a flat network with one inactive unit are equal.

**2026-12-22 · Slice 2** (`claude/staged-fmeca-per-period`). A stored group or window that names an inactive or out-of-period unit is named in the payload and not applied; one that names a unit no longer in the network still refuses. A group with a member out of service that still has two counts those and names the one left out (`common_cause_partial`). A refused period reaches the UI as data (`rbd.NoDiagram.cause`), never as the engine's text. The maintenance block of a staged project is that of the lowest calendar availability, which can be another period than the worksheet's; it names its own. `contingency_dispatch.py` (DC 27) still reads `template_rbd(n)`, for names and rates only.

**2026-12-22 · GK A2 (4) on slice 2, before the PR: both behaviours confirmed, with conditions.**

1. The maintenance block is the period with the lowest calendar availability. (a) When it is not the worksheet's period, its text names both, in the payload, the xlsx, the report and the chat; otherwise the text stays. (b) Those outputs are tested on `_close_call`.
2. A group with a member out of service keeps its beta for the others. (a) `common_cause_partial` appears only when a group is partial, and the flat pin does not move. (b) A group is in `common_cause_partial` or `common_cause_not_applied`, never both; tested with 3, 2 and 1 of three in service. (c) The top-level list is the worksheet period's.
3. The refusal as data is fine. (a) The panels, the xlsx, the chat, the report and the workbook read the object the route sends, and the new kind has its own fragment. (b) `NoDiagram` stays a `ValueError` apart from `NoCriticalLoad`, and the error keeps `.models`. (c) The PR body lists what each `except ValueError` around `template_rbd` and `period_rbds` does with the new type.

**2026-12-22 · UX (62) on slice 2, replacing UX (61), whose plan GO stands.** The seven conditions in UX (62)'s short form, word for word; UX (61)'s own message is not copied here.

> (1) The first line, and when it names the groups. (2) The "All investment periods" table, with a "Downtime (h per year)" column. (3) The count line names the period. (4) The diagram table and the download name the period. (5) A refused period gives one sentence per cause, sent as data and not rebuilt from a message. (6) Groups that are left out read "not counted". (7) The overlap with #3085 is resolved, so nothing is said twice. Line order: "Left out", then the period line, then RamSummary.

Settled since:

- (1) "It has the lowest availability, with common-cause groups counted.", without "the saved". On a tie, judged on the unrounded values: "No other period has a lower availability."
- (6) More than five names in a list read "and N more".
- After a capped search that found no single point of failure, "none" stands again (GK A2 (5) below, UX (62) agrees), with a visible line saying what may be missing.

**2026-12-22 · GK A2 (5), replacing GK A2 (4): one clause of ruling B is replaced.** "Because a capped search never claims there are none" no longer holds: a capped search finds every single point of failure and can only miss larger cut sets. Checked by two separate brute forces, GK's on 113,481 diagrams (43,736 capped), with no wrong list. The rest of ruling B stands: each `periods` entry keeps its own single points of failure, `truncated` and `capped`. Conditions:

1. It holds for a block of any width: single failures are walked before the cap applies.
2. The brute-force check is a test, with an evaluator of its own, standby blocks and common-cause groups.
3. "None" in every reader after a capped search that found none.
4. The note goes wherever that "none" is shown, and says only that larger combinations of failures may not all be listed. The rows' lowest cut-set order stays "not established".
5. A project without periods keeps master's words and payload, capped or not; one capped case is pinned.
6. A refused period still shows its reason, never "none".
