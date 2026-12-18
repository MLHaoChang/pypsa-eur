<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Guided risk table follow-ups from te 24

Status: done
Type: task
Review: GK C1 + UX
Source: te 24 hand-off (#2092, #2097, #2117) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- GK C1: the stored EH report carries no network fingerprint, so a report cannot be matched to the network it was computed on.
- Guided ResultsCard "Biggest risks" and the headline read `fmeaTopRows`, which is class-B only (`pages/hubDesign/cards/ResultsCard.tsx`, `headline.ts`; checked on master 2026-11-28, still so). Overlaps te 18 (headline figures); decide there or here.
- UX 33: LCOE notation reads "413.2 €/MWh" while the rest of the page uses another form of the unit.
- NPV shown without `money()`.
- The "rarely runs" wording has no stated threshold.
- Zero-cost genset nit (wording when a genset has no fuel cost).

## Comments

Triage 2026-12-01: EH report network fingerprint and Biggest-risks overlap with te 18 undecided; rarely-runs threshold unstated.

**2026-12-08** Owner decision TE52-RARE-1: the builder proposes a threshold for "rarely runs" (e.g. under 5% of hours) for owner approval; Biggest-risks is settled under te 18.

**2026-12-12** (te 52 builder) Item 2 (Biggest risks reads class-B rows only) closed: settled under te 18 per owner decision TE52-RARE-1; see `18-headline-figures-disagree.md`. Items 4 (NPV in `money()`, Investment case headlines) and 6 (LCOE caveat cause counts only gensets with a capital or marginal cost) in PR A. Items 3 (LCOE notation) and 5 ("rarely runs" threshold) sent to the owner as questions.

**2026-12-12** GK A (43) conditions for PR B (item 1, network fingerprint on the stored EH report):
- B1. Stamp the fingerprint of the study's input: the live network read in te 59's P1 hold, before the pack overlay or any stage mutates the copy. Test: a finished study with no edits reads fresh against the live network.
- B2. Freshness is three-valued: stale if the fingerprint or te 59's `study_basis` moved; unknown if the stamp is missing, unreadable, or its recipe version differs; never fresh by default. The stamp carries recipe name and version (FP-OLD-1).
- B3. The load and http read do not hash the network on a polled path before knowing there is a report; read through `ctx_read` with a bounded acquire and a `held_here()` refusal, or a revision-keyed cached fingerprint. A busy network reads `network_busy`/unknown, never fresh.
- B4. One recipe: if `portfolio.network_fingerprint` and `workflow_tools._network_input_fingerprint` differ, name the one used and why; it excludes inert settings the study does not read.
- B5. PR B lands after te 59 item 2 (reworks the same hold in eh_study.py); rebase onto it.
- PR B anchor (te 59, #2663): the hold moved to `services/adequacy/private_study.py` `enter_private_study`; fingerprint the live input in its `on_copy_locked(live)` callback (runs under the shared lock); assembly in eh_study.py unchanged.

**2026-12-13** (te 52 builder, items 3 and 5) Owner decisions TE52-RARE-1 and PRICE-TILE-1 (2026-12-13).
- Item 5: the LCOE caveat's cause sentence adds "which runs in under 5% of hours" only when the costed gensets produce power in under 5 % of solved hours, weighted by `snapshot_weightings['generators']` (`services/results/lcoe_caveat.py` `backup_run_share`); no dispatch, or any doubt, keeps the sentence without the claim. PR `claude/te52-rarely-runs` (GK A).
- Item 3: every €/<unit> price tile reads "€ 413.2/MWh" (`utils/format.ts` `kpiFigure`/`joinFigure`; Investment `fmtHeadline('price')`). The business-case NPV tiles are amounts, not prices, and keep `fmtAmount`. Shots in `.scratch/template-e2e/evidence/52/`. PR `claude/te52-price-tiles` (UX).
- Follow-ups: te 90 (inputs_freshness not shown), te 91 (prices outside the tiles).
