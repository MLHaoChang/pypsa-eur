<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 Critical-load availability counts retired and future units

Status: ready-for-agent; partly done (#3080, #3502, #3505), checked 2026-12-30; left: On a project without investment years, the failure table still counts switched-off equipment.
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

- [ ] The FMECA and the RBD panels still read `template_rbd(n)`. On a staged project they show the all-periods figure.
- [ ] On a flat project with an inactive asset they still count that asset, while the mix and the RAM stage leave it out: 0.9945 against 0.8798 with `grid_supply` inactive on the flat data centre. On a flat network every availability figure must come from the same assets. Check that a stored common-cause group or maintenance window naming an inactive unit is still handled.
- [ ] Test: the mix, RAM and FMECA figures of a flat network with one inactive unit are equal.

**2026-12-29 · Slice 2 dropped; S8 done.** #3353 and #3359 give every period its own diagram and failure table and replace slice 2 (coordinator, 28 Dec). They cut a common-cause group to a period's members without naming it. `claude/name-cut-common-cause-groups` names it, under the three conditions of GK A2 (14): the words speak of the period's reliability diagram, since a member can be in service and not be credited; a period without a diagram names no group; and when another period than the shown one is affected, a sentence on top says which. Still open: an inactive asset in the failure table of a project without periods (with E4-07), and a cut-set search that was cut short.
