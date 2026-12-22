<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 Critical-load availability counts retired and future units

Status: needs-triage
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, s10 re-run by the review: `repro/C/s8_capex.py`, `s9_rbd_period.py`, `s10_rbd_period_peak.py`
Related: Same fault as ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/10; build once, there or here

## What

`template_rbd` builds one diagram from every asset in the table and the highest peak of the horizon. It ignores `active`, `build_year` and `lifetime`. On a modified staged case it reports 121.7 h/yr; each period's own assets and peak give 46.3 (2027), 62.0 (2030) and 325.4 h/yr (2035). The mix "meets target" verdict, the RAM stage, the FMECA, the contingency dispatch (DC 27) and the chain feedback driver (DC 32) all call it.

## Fix and acceptance

Needs an owner decision on which period the headline stands for (question Q1 in the README). Recommended: compute every period, report the worst and list the rest. A single-period network keeps its value unless an asset is inactive.

- [ ] Per-period values equal a single-period network holding only that period's assets
- [ ] DC 27 and DC 32 callers take the same value; coordinate before changing the signature

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/adequacy/rbd.py:477, 598-817`, `services/study_chain/mix.py:749`, `bundle_chain.py:261`
