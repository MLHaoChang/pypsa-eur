<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Open findings

Checked against master `73d9cac8f` on 2026-12-30. It covers the calculation folders, the other folders, the walkthroughs and the few briefs and notes outside `issues/` that carry an open task.

- Open Status lines checked: **673**
- Closed now as done: **74**
- Still open: **599** (A: **114**, B: **173**, C: **312**), of which 138 partly done and 10 not confirmed
- Of the open ones, 12 are marked as repeating or overlapping a finding in another file

A = a wrong result or a false pass that the app does not say. B = wrong or optimistic where the app says so beside the figure, or too dear or incomplete. C = wording and convenience.
Repeats were looked for only in part, so the counts are numbers of files, not of separate faults.
Verdicts come from reading the code and pull requests; no tests were run.
Every file first closed was read a second time, point by point; 41 went back to open as partly done. One of them, project-workflow E1, was already marked done before this check.
The integrated design's full plan (more issues and `order.md`) is on the branch [claude/reliability-network-spec](https://github.com/MLHaoChang/pypsa-eur/tree/claude/reliability-network-spec/.scratch/integrated-design), not on master; this page covers only the files on master. Issue numbers repeat between folders and branches, so go by the full file name.
7 open items are counted above but not listed below.

## A: wrong result, or a false pass

### Changes a calculated figure or a verdict

#### Most serious

- Reliability can read "goal met" when it is not: the Reliability tab leaves out the generating units on the grid side; the tab and both sizing loops also leave out the feeders of loads that must stay on (0.50 hours short a year shown, 44.45 by the energy hub study). Open PR #3470 covers the grid side. [e4-13-tab-monte-carlo-grid-never-fails](engine-check-2026-12-22/issues/e4-13-tab-monte-carlo-grid-never-fails.md) — open PR #3470
- The unit-trip check only tries losing the largest source, so an hour can pass although losing a smaller one would fail. On one test campus, 63 of 119 hours passed and 11 of these fail when the battery is lost instead. [02-unit-trip-runs-every-source](offgrid-running-diesels/issues/02-unit-trip-runs-every-source.md)
- For an hour where the grid power-flow finds no working point, some frequency checks still run on estimated import or are left out without failing the hour. [02-frequency-events-not-judged-without-an-operating-point](island-flow-limits/issues/02-frequency-events-not-judged-without-an-operating-point.md) — open PR #3296
- A simulation recording with a gap in the middle is still judged complete. [24-recording-with-a-gap-judged-complete](walkthroughs/e2e-2026-12-22/grid/issues/24-recording-with-a-gap-judged-complete.md)
- The link outage sweep still silently skips links whose size was chosen by the solver. [15-link-outage-sweep-skips-solver-sized-links](gridspine-coherence-2026-12-22/issues/15-link-outage-sweep-skips-solver-sized-links.md) — open PR #3092
- The backup proof tests only one outage window, so a plan that fails in another year can pass. [01-the-proof-tries-one-window-only](genset-proof-spare/issues/01-the-proof-tries-one-window-only.md)
- Cable loading can still read "pass" when some or all cables have no result. [02-cable-loading-passes-without-a-result](integrated-design/issues/02-cable-loading-passes-without-a-result.md)
- Sampling can still report no shortfall when it takes two rare outages together; only single rare units are covered. (partly done) [e4-04-zero-shortfall-run-is-certified](engine-check-2026-12-22/issues/e4-04-zero-shortfall-run-is-certified.md) — open PR #3299
- With several grid ties of different usable shares, the weak-grid study can allow more import than the site's real limit. [76-weak-pack-split-ignores-p-max-pu](template-e2e/issues/76-weak-pack-split-ignores-p-max-pu.md)

#### The others

- A single unit whose size is not a whole number of MW is still rounded to 1 MW steps in the capacity table; finer steps apply only to plants of several units. (partly done) [e4-01-copt-one-megawatt-grid](engine-check-2026-12-22/issues/e4-01-copt-one-megawatt-grid.md) — open PR #3304
- Switched-off or parallel feeder links are now read, but the size of lines and transformers feeding critical load is still not checked. (partly done) [e4-23-single-feeds-that-no-study-counts](engine-check-2026-12-22/issues/e4-23-single-feeds-that-no-study-counts.md) — open PR #3497
- A grid connection that is closed or limited still counts at full size in the critical-load availability. [e8-13-reliability-diagram-ignores-p-max-pu-of-a-link](engine-check-2026-12-22/issues/e8-13-reliability-diagram-ignores-p-max-pu-of-a-link.md) — open PR #3466
- The peak check and readiness facts still use the entered size of the grid connection, not the size the solve chose. [e8-15-peak-check-reads-the-entered-size-of-a-sized-link](engine-check-2026-12-22/issues/e8-15-peak-check-reads-the-entered-size-of-a-sized-link.md)
- With a connection fee, comparing import caps leaves out part of a fixed link's own yearly cost (68.5 million where 65.5 is right), so caps are compared wrongly. [e8-14-import-cap-lever-with-a-connection-fee-drops-the-links-cost](engine-check-2026-12-22/issues/e8-14-import-cap-lever-with-a-connection-fee-drops-the-links-cost.md)
- An import cap below an already built connection size still reads as saving about EUR 1 million a year that may not exist, with no note. [e8-16-import-cap-below-the-entered-size-is-credited-with-its-yearly-cost](engine-check-2026-12-22/issues/e8-16-import-cap-below-the-entered-size-is-credited-with-its-yearly-cost.md)
- After the plan is solved again, a new campus study can still run with the old equipment ratings without saying so. [02-campus-keeps-old-ratings-after-a-re-solve](gridspine-coherence-2026-12-22/issues/02-campus-keeps-old-ratings-after-a-re-solve.md)
- On a project without investment years, the failure table still counts switched-off equipment. (partly done) [04-critical-load-availability-ignores-periods](gridspine-coherence-2026-12-22/issues/04-critical-load-availability-ignores-periods.md) — open PR #3466
- Very short lines are still rounded badly in the PSS/E file, and the grid and converter source impedance is still a fixed 0.15. (partly done) [14-raw-source-impedance-and-short-lines](gridspine-coherence-2026-12-22/issues/14-raw-source-impedance-and-short-lines.md)
- Later checks still use the campus as it was before reinforcement and do not say so. [17-later-checks-use-the-campus-before-reinforcement](gridspine-coherence-2026-12-22/issues/17-later-checks-use-the-campus-before-reinforcement.md)
- An island solve made before the first campus draft still assumes 50 Hz on a 60 Hz grid. [25-island-solve-before-the-first-draft-uses-50-hz](gridspine-coherence-2026-12-22/issues/25-island-solve-before-the-first-draft-uses-50-hz.md)
- With an objective scale set, the stored constant cost part is shrunk, so a total cost can be wrong. [28-objective-scale-shrinks-the-stored-constant](gridspine-coherence-2026-12-22/issues/28-objective-scale-shrinks-the-stored-constant.md)
- The planned mix's availability ignores shared-cause groups and does not say so, so it can read too good. [39-planned-mix-availability-ignores-common-cause-groups](gridspine-coherence-2026-12-22/issues/39-planned-mix-availability-ignores-common-cause-groups.md)
- The PowerFactory export still drops generator and earthing data and does not list what it left out. [07-powerfactory-export-loses-machine-and-earthing-data](gridspine-coherence-2026-12-22/issues/07-powerfactory-export-loses-machine-and-earthing-data.md)
- A STATCOM is still written to the PSS/E file with its full rating as the Q limits and a 1.0 pu voltage setpoint, so PSS/E moves its Q away from the study's figure for that hour. (partly done) [06-exported-hour-loses-the-reactive-dispatch](gridspine-coherence-2026-12-22/issues/06-exported-hour-loses-the-reactive-dispatch.md) — same finding as [09-raw-statcom-regulates-at-1pu](walkthroughs/e2e-2026-12-22/grid/issues/09-raw-statcom-regulates-at-1pu.md)
- On a site that normally runs off the grid, inner transformers are still sized and passed from a load flow with the grid connected. The blocking PR #3112 has merged. No template shows it. [issue-open-connection-sizing](integrated-design/grid-checks-4/issue-open-connection-sizing.md)
- The PyPSA export ignores most switches and treats out-of-service equipment as in service. [01r-pypsa-switches-and-out-of-service](grid-compliance/issues/01r-pypsa-switches-and-out-of-service.md)
- A torsional check can read clear although part of the required clearance window lies outside the frequencies scanned, with no note. [08d3-clearance-window-past-band-edge](grid-compliance/issues/08d3-clearance-window-past-band-edge.md)
- The PSS/E file now holds capacitor banks and reactors, but the PyPSA export still drops them without saying so. (partly done) [01k-shunts-dropped-by-raw-and-pypsa-export](grid-compliance/issues/01k-shunts-dropped-by-raw-and-pypsa-export.md)
- On a staged site the connection limit used in readiness and the report ignores the energization schedule, so an import above the energized amount can read as within the limit. [73-import-limit-and-energization](template-e2e/issues/73-import-limit-and-energization.md)
- Equipment with no failure data is still counted as never failing; several reports now say so, but the quick screen and the reserve margin only count it, and no per-engine test exists. (partly done) [65-outage-params-carrier-without-default](dc-template-study-chain/issues/65-outage-params-carrier-without-default.md)
- Several shaft-oscillation checks remain (follow-up points 2 to 5 and 10 to 12), including a mode outside the bands being judged against a power limit. (partly done) [77-torsional-bands-follow-ups](dc-template-study-chain/issues/77-torsional-bands-follow-ups.md)
- One generator reactance value is still used both for short-circuit and dynamic studies, which need different ones, and it does not say which it is. [84-genset-xdpp-saturated-or-unsaturated](dc-template-study-chain/issues/84-genset-xdpp-saturated-or-unsaturated.md)
- After an approximate on/off plan the sizing loop neither checks it with whole units nor says the check was skipped. [68-sizing-loop-binary-check-after-linearised-plan](dc-template-study-chain/issues/68-sizing-loop-binary-check-after-linearised-plan.md)
- In an hour where a generator produces less than its governor's minimum, the exported model still keeps that minimum, so a simulation can start from a wrong state. [74-governor-vmin-above-dispatch-at-a-zero-dispatch-hour](dc-template-study-chain/issues/74-governor-vmin-above-dispatch-at-a-zero-dispatch-hour.md)
- The reserve margin now respects what ordinary lines can carry, but the firm-power rule and the outage studies still ignore it, and sizing behind a grid import is still refused. (partly done) [07-the-margin-ignores-how-much-an-ordinary-branch-carries](adequacy-loops/issues/07-the-margin-ignores-how-much-an-ordinary-branch-carries.md) — open PR #3368
- Electrolyser utilisation in early years is divided by the final size, so it reads too low. [12-electrolyser-utilisation-divides-by-the-final-size](adequacy-loops/issues/12-electrolyser-utilisation-divides-by-the-final-size.md)
- Stored energy of a store can be totalled with the wrong time weighting, so two places in the app can disagree. [60-store-asset-route-weighting-basis](assistant-assurance/issues/60-store-asset-route-weighting-basis.md)
- Saving a campus design does not check it is based on the latest version, so it can overwrite newer changes. [01-campus-save-checks-its-base](campus-save-base/issues/01-campus-save-checks-its-base.md)
- Island sizing uses one fixed efficiency even when efficiency changes by hour. [01-island-sizing-reads-one-efficiency](claude-co2-hourly-efficiency/issues/01-island-sizing-reads-one-efficiency.md)
- Several pages still use the demand as typed, without growth, so two pages can show different peaks for one project. [01-readers-of-the-typed-demand](claude-growth-constant-loads/issues/01-readers-of-the-typed-demand.md)
- A critical load that is switched off still counts in the island limits, so the study sizes for a load the site does not have. [02-switched-off-critical-load-counts-in-the-island-rows](claude-island-study-not-checked/issues/02-switched-off-critical-load-counts-in-the-island-rows.md)
- The yearly fuel price growth you set applies only to bought-in hydrogen-type fuel, not to the fuel that generators burn. [03-fuel-price-growth](claude-lcoe-contract-settlement/issues/03-fuel-price-growth.md)
- The "real" cost per MWh is stated in first-year money, not in the base-year money it should be in. [04-real-lcoe-money-year](claude-lcoe-contract-settlement/issues/04-real-lcoe-money-year.md)
- The value left in equipment at the end of the study is still worked out with the rate that includes inflation. [02-terminal-value-rate](claude-real-rate-1/issues/02-terminal-value-rate.md)
- The staged ammonia example adds a CO2 cost in 2020 money to the purchase price, so the price is too low. [03-ammonia-co2-money-year](claude-real-rate-1/issues/03-ammonia-co2-money-year.md)
- The water bill for cooling towers is missing from operating cost, cost per MWh and project value, so water cooling looks cheaper than it is. [13b-cooling-plant-base-water-cost](dc-template-review-2026-11-24/issues/13b-cooling-plant-base-water-cost.md)
- An uploaded answer shows on the card but the model that runs still uses the old value, and nothing says so. [16-data-request-answer-reaches-ledger-not-network](dc-template-review-2026-11-24/issues/16-data-request-answer-reaches-ledger-not-network.md)
- A fixed-size transformer with a standard type is limited to the type's rating in the solve but the load-flow table can show it as half loaded against the typed size. [fixed-typed-transformer-limit](engine-check/issues/fixed-typed-transformer-limit.md)
- A sized transformer with typed impedance is still held at its type rating in the baseline run and the integrated-design candidate run, a fixed-size one is still solved at the type rating, and an island check run before the fix can still read as current. (partly done) [e1-64-typed-transformer-impedance](engine-check/issues/e1-64-typed-transformer-impedance.md)
- Some fuel burners without an efficiency are not named, and a CO2 limit can read as kept on a total that is too low with no warning on the headline. [01-follow-up-of-e5-34](genset-efficiency/issues/01-follow-up-of-e5-34.md)
- The Bill tab adds up what it has and calls it Total even when the engine says the bill is incomplete. [23-bill-total-shown-for-an-incomplete-bill](guided-results/issues/23-bill-total-shown-for-an-incomplete-bill.md)
- A tariff can be applied to a site that is outside its eligibility range without any warning. [08a-tariff-eligibility-preflight](library-gap-implementation/issues/08a-tariff-eligibility-preflight.md)
- An imported line with no rating shows as 'configured' with zero overload hours, so it can be taken as safe. [08-assumed-rating-reads-configured-in-the-load-flow-table](psse-import/issues/08-assumed-rating-reads-configured-in-the-load-flow-table.md)
- A reliability run can still report no shortfall when it takes two rare outages happening together. (partly done) [01-upper-end](rare-outages/issues/01-upper-end.md) — open PR #3299 — same finding as [e4-04-zero-shortfall-run-is-certified](engine-check-2026-12-22/issues/e4-04-zero-shortfall-run-is-certified.md)
- Many result, cost, solve and check screens still count loads that are switched off; only a few of the listed readers were changed. (partly done) [01-other-readers](switched-off-loads/issues/01-other-readers.md)
- Without a marked critical bus the hub study still treats the side with the most load as the site and does not say so. [01-hub-study-picks-the-side-with-most-load](turned-grid-link/issues/01-hub-study-picks-the-side-with-most-load.md)
- Hydrogen cost counts running cost in reverse-flow hours with the wrong sign compared with the optimiser. [22-lcoh-vom-on-abs-p0](walkthroughs/e2e-2026-12-09/reports/issues/22-lcoh-vom-on-abs-p0.md)
- After Run study, the Expert capacity tables still show nothing built although the headline figures include new equipment (risk tables are fixed). (partly done) [02-after-run-study-the-expert-capacity-tables-fmeca-and-copt-le](walkthroughs/e2e-2026-12-22/dc-expert/issues/02-after-run-study-the-expert-capacity-tables-fmeca-and-copt-le.md)
- The PSS/E export states each generator's maximum output as its machine rating and its present output as zero. [07-raw-pt-is-mbase](walkthroughs/e2e-2026-12-22/grid/issues/07-raw-pt-is-mbase.md)
- The PSS/E export makes the STATCOM hold voltage at 1.0, unlike the study. [09-raw-statcom-regulates-at-1pu](walkthroughs/e2e-2026-12-22/grid/issues/09-raw-statcom-regulates-at-1pu.md)
- Very short connections are written to PSS/E with zero reactance. [10-raw-short-ties-zero-reactance](walkthroughs/e2e-2026-12-22/grid/issues/10-raw-short-ties-zero-reactance.md) — same short-line fault as in [14-raw-source-impedance-and-short-lines](gridspine-coherence-2026-12-22/issues/14-raw-source-impedance-and-short-lines.md)
- The short-circuit sequence file gives the grid impedance without the standard's voltage factor, so fault currents read elsewhere differ. [11-seq-grid-impedance-without-c](walkthroughs/e2e-2026-12-22/grid/issues/11-seq-grid-impedance-without-c.md)
- The newer-format (v35) PSS/E file leaves out the harmonic filter. [12-v35-raw-lacks-harmonic-filter](walkthroughs/e2e-2026-12-22/grid/issues/12-v35-raw-lacks-harmonic-filter.md)
- The PowerFactory export drops some equipment, such as earthing transformers and switches, without saying so. [13-dgs-drops-without-note](walkthroughs/e2e-2026-12-22/grid/issues/13-dgs-drops-without-note.md) — the earthing part overlaps [07-powerfactory-export-loses-machine-and-earthing-data](gridspine-coherence-2026-12-22/issues/07-powerfactory-export-loses-machine-and-earthing-data.md)
- The PowerFactory import silently ignores several settings, including out-of-service couplers and nodes and open switches. [15-dgs-import-silent-drops](walkthroughs/e2e-2026-12-22/grid/issues/15-dgs-import-silent-drops.md)
- Embedded generation attached to loads in a PSS/E v35 file is dropped on import. [16-psse-v35-load-dg-dropped](walkthroughs/e2e-2026-12-22/grid/issues/16-psse-v35-load-dg-dropped.md)
- Edits to unit templates are not used when units are ranked or in the dynamic data. [19-template-edits-skip-ranking-and-dyr](walkthroughs/e2e-2026-12-22/grid/issues/19-template-edits-skip-ranking-and-dyr.md)
- Cable ratings are still picked from the solved hours only, without saying so, and the assistant's description omits unsolved hours. (partly done) [23-ratings-sized-from-solved-cases-only](walkthroughs/e2e-2026-12-22/grid/issues/23-ratings-sized-from-solved-cases-only.md)
- Comparing projects works out money figures with the open project's discount rate and settings, not each project's own. [02-compare-uses-the-open-projects-discount-rate](walkthroughs/e2e-2026-12-22/ipp-finance/issues/02-compare-uses-the-open-projects-discount-rate.md) — same finding as part (a) of [02-compare-prices-with-the-open-projects-rate-and-shows-stale-as-fresh](walkthroughs/e2e-2026-12-22/shared/issues/02-compare-prices-with-the-open-projects-rate-and-shows-stale-as-fresh.md)
- A replaced equipment cost line is valued at the end as if it were one year younger than it is. [06-refreshed-capex-line-terminal-value-one-year-too-long](walkthroughs/e2e-2026-12-22/ipp-finance/issues/06-refreshed-capex-line-terminal-value-one-year-too-long.md)
- The what-if on higher or lower purchase costs leaves the fixed replacement costs unchanged. [07-capex-sensitivity-leaves-fixed-replacements-unscaled](walkthroughs/e2e-2026-12-22/ipp-finance/issues/07-capex-sensitivity-leaves-fixed-replacements-unscaled.md)
- A solar or other non-battery plant keeps ageing after it has been replaced, so later output is too low. [08-output-fade-not-reset-on-replacement](walkthroughs/e2e-2026-12-22/ipp-finance/issues/08-output-fade-not-reset-on-replacement.md)
- Under the book-value end value, the return without debt changes with the amount of debt. [09-unlevered-npv-depends-on-debt-under-book-value](walkthroughs/e2e-2026-12-22/ipp-finance/issues/09-unlevered-npv-depends-on-debt-under-book-value.md)
- Re-applying a business preset in the chat drops values the user had typed, such as shares, indexation and years. [10-reapplying-a-preset-by-chat-drops-stated-values](walkthroughs/e2e-2026-12-22/ipp-finance/issues/10-reapplying-a-preset-by-chat-drops-stated-values.md)
- Comparing dispatch costs ignores prices that change by the hour. [11-compare-dispatch-opex-ignores-hourly-prices](walkthroughs/e2e-2026-12-22/ipp-finance/issues/11-compare-dispatch-opex-ignores-hourly-prices.md)
- Missing quarter-hours in an imported price series shift the hourly price without a warning. [12-missing-quarter-hours-bias-a-price-series](walkthroughs/e2e-2026-12-22/ipp-finance/issues/12-missing-quarter-hours-bias-a-price-series.md)
- A capped power contract loses revenue to panel ageing even when output stays above the cap. [13-capped-ppa-degraded-although-output-stays-above-the-cap](walkthroughs/e2e-2026-12-22/ipp-finance/issues/13-capped-ppa-degraded-although-output-stays-above-the-cap.md)
- Some capacity expansion figures ignore the chosen period, and downloaded column names say euro whatever the currency. [14-capacity-expansion-period-and-csv-labels](walkthroughs/e2e-2026-12-22/ipp-finance/issues/14-capacity-expansion-period-and-csv-labels.md)
- When several plans cost the same, the business case follows whichever the solver picks, and its figures can differ without saying so. [21-business-case-follows-one-of-several-equal-plans](walkthroughs/e2e-2026-12-22/ipp-finance/issues/21-business-case-follows-one-of-several-equal-plans.md)
- Some totals still add tonnes of product to megawatt-hours of electricity. [20-tonnes-in-the-remaining-sums](walkthroughs/e2e-2026-12-22/microgrid/issues/20-tonnes-in-the-remaining-sums.md)
- The curtailment cost also counts plants before they are built, after they retire, and fixed-size plants the optimisation does not charge. [21-curtailment-cost-of-a-plant-that-does-not-stand](walkthroughs/e2e-2026-12-22/microgrid/issues/21-curtailment-cost-of-a-plant-that-does-not-stand.md)
- A typed declining-balance depreciation rate above the legal maximum is still accepted without any message. [23-typed-declining-rate-above-the-law](walkthroughs/e2e-2026-12-22/microgrid/issues/23-typed-declining-rate-above-the-law.md)
- A purchase made in a later stage still takes the whole case's start month, and the page does not say so. [24-later-stage-uses-the-start-month](walkthroughs/e2e-2026-12-22/microgrid/issues/24-later-stage-uses-the-start-month.md)
- Compare still counts curtailment only for plants with an hourly availability profile, so a plant without one is left out. [25-compare-curtailment-needs-a-profile](walkthroughs/e2e-2026-12-22/microgrid/issues/25-compare-curtailment-needs-a-profile.md)
- Compare still prices other projects with the open project's discount rate and can show figures from edited inputs as a fresh run. [02-compare-prices-with-the-open-projects-rate-and-shows-stale-as-fresh](walkthroughs/e2e-2026-12-22/shared/issues/02-compare-prices-with-the-open-projects-rate-and-shows-stale-as-fresh.md)
- The results workbook's Lost load sheet still adds tonnes of unmade product to MWh without saying so. (partly done) [13-concentrator-workbook-adds-tonnes](walkthroughs/e2e-2026-12-22/microgrid/issues/13-concentrator-workbook-adds-tonnes.md)

### Only shows something old or misleading

- A result marked "not verified" is recorded but the results pages, exports and investment case do not show it, and runs made before the change are not marked. (partly done) [01-old-or-failed-solve-feeds-later-studies](gridspine-coherence-2026-12-22/issues/01-old-or-failed-solve-feeds-later-studies.md)
- A reliability study still reads as current after the user solves the plan again and the sizes change. [08-reliability-study-survives-a-re-solve](gridspine-coherence-2026-12-22/issues/08-reliability-study-survives-a-re-solve.md)
- The planning study still does not list how the plan's new, reinforced or switched-off lines differ from the built-in grid. [20-planning-study-ignores-expansion-results](gridspine-coherence-2026-12-22/issues/20-planning-study-ignores-expansion-results.md)
- After the solver settings are changed, the old results are still shown without an out-of-date label. [31-solver-settings-edit-leaves-results-unlabelled](gridspine-coherence-2026-12-22/issues/31-solver-settings-edit-leaves-results-unlabelled.md)
- For unequal transformers the equipment schedule still shows the smallest one as the rating. [03-schedule-shows-smallest-of-unequal-units](integrated-design/issues/03-schedule-shows-smallest-of-unequal-units.md)
- The equipment schedule and the investment table still count switchgear bays differently. [34-switchgear-has-two-bay-counts](integrated-design/issues/34-switchgear-has-two-bay-counts.md) — open PR #3224
- After save and reload, a solve with unknown settings is shown as solved with no lost-load value and no target, which nobody knows. [94-unknown-solve-settings-lost-on-reload](template-e2e/issues/94-unknown-solve-settings-lost-on-reload.md)
- After a failure rate or repair time is edited, the reliability and planning steps made by the scenario copies still read as up to date. [84-ram-step-stays-fresh-after-a-failure-rate-edit](dc-template-study-chain/issues/84-ram-step-stays-fresh-after-a-failure-rate-edit.md)
- The load card can still show one hour's curves under another hour's time and event. [86-load-card-pairs-windows-by-index](dc-template-study-chain/issues/86-load-card-pairs-windows-by-index.md)
- Export packs with old load curves or an old study record are still listed and downloaded with no out-of-date warning. [87-emt-pack-playback-out-of-date-at-download](dc-template-study-chain/issues/87-emt-pack-playback-out-of-date-at-download.md)
- Several screens can still show an older study result as current after the solve rules have changed. [01-screens-that-miss-the-solve-rules](a-line-with-losses-carries-its-rating/issues/01-screens-that-miss-the-solve-rules.md)
- An imported project's grid study never reads out of date after the loads change. [01-imported-bundle-never-reads-out-of-date](copies-carry-grid-study/issues/01-imported-bundle-never-reads-out-of-date.md)
- An island check made before the transformer fix can still show as current and say the site survives when it may not. Rare: it needs a user-added sized transformer with a type. [older-island-check-typed-transformer](engine-check/issues/older-island-check-typed-transformer.md)
- A contract that cannot be settled disappears, and the tab can say no contracts are set. [24-unsettled-contracts-vanish](guided-results/issues/24-unsettled-contracts-vanish.md)
- The planning-to-dynamics screen does not mark an out-of-date run, and the assistant still judges it by file dates. [17-run-freshness-follow-ups](project-io/issues/17-run-freshness-follow-ups.md)
- An island study can be saved and shown as current although the project was edited while it ran. [13-island-study-written-after-concurrent-edit](walkthroughs/control-strategy-2026-11-17/issues/13-island-study-written-after-concurrent-edit.md)
- Expert still shows a reliability "unserved of allowed" figure on a hub that has no verdict, without saying so. [06-expert-reliability-card-on-no-verdict-hub](walkthroughs/e2e-2026-12-09/h2/issues/06-expert-reliability-card-on-no-verdict-hub.md)
- The equipment schedule still lists calculated sizes, not what the study bought, so it disagrees with the Investment table (owner decided EQUIP-SCHED-1). [07-equipment-schedule-disagrees-with-the-investment-table-of-th](walkthroughs/e2e-2026-12-22/dc-expert/issues/07-equipment-schedule-disagrees-with-the-investment-table-of-th.md)
- A risk run made before a new solve is still shown as belonging to that solve, so two unlike results are compared without warning. [34-two-solves-of-the-users-own-have-one-name](walkthroughs/e2e-2026-12-22/dc-expert/issues/34-two-solves-of-the-users-own-have-one-name.md)
- Result files from an older run can still be shown as the latest ones. [18-old-run-artifacts-shown-as-latest](walkthroughs/e2e-2026-12-22/grid/issues/18-old-run-artifacts-shown-as-latest.md)
- The grid-check count does not show as out of date after the grid code is changed. [22-grid-checks-count-ignores-grid-code-change](walkthroughs/e2e-2026-12-22/grid/issues/22-grid-checks-count-ignores-grid-code-change.md)
- A study that checked nothing now reads Not checked, but the agreed condition to mark the island study out of date after edits is not built (see issue 06 in this folder). (partly done) [03-island-study-checked-nothing-reads-pass](walkthroughs/e2e-2026-12-22/microgrid/issues/03-island-study-checked-nothing-reads-pass.md)
- After the load or other inputs change, the old cost of islanding still shows as current. [06-island-cost-study-has-no-freshness](walkthroughs/e2e-2026-12-22/microgrid/issues/06-island-cost-study-has-no-freshness.md)
- After a re-run, the Capacity expansion build tables can still show the previous run's capacities because a finished solve does not reload the asset data. [01-results-tables-lag-one-solve-after-edit](walkthroughs/templates-2026-11-21/issues/01-results-tables-lag-one-solve-after-edit.md)
- Asset costs still shows a yearly capital cost of 0 for assets priced by overnight cost, although the run charges them. [06-asset-costs-table-shows-zero-annualised-capex](walkthroughs/templates-2026-11-21/issues/06-asset-costs-table-shows-zero-annualised-capex.md)
- A Guided study report saved before the fix, with a user-typed capital cost escalation, keeps the old figures and is not marked out of date. (partly done) [01-first-stage-capex-not-escalated](finance-engine/01-first-stage-capex-not-escalated.md)
- An old saved hub report for a multi-period study solved with multi-investment-periods switched off still shows the too-high ammonia cost without saying it is out of date. (partly done) [04-hydrogen-cost-charges-unbuilt-years](finance-engine/04-hydrogen-cost-charges-unbuilt-years.md)

## B: too dear or incomplete

### Engine check

- On an island or with a full grid connection, a worn battery still loses no money in the finance case, although it would mean more fuel or unserved load; the app says so. [E5-27-microgrid-fuel-saved](engine-check-2026-12-22/issues/E5-27-microgrid-fuel-saved.md)
- A project with several periods can still spend more than its budget on an asset whose build year is not one of the periods; the budget check names the asset. [e1-10b-staged-asset-from-before-the-horizon-has-no-budget](engine-check-2026-12-22/issues/e1-10b-staged-asset-from-before-the-horizon-has-no-budget.md)
- Power wasted by charging and discharging a store through two links at once is still not flagged. [e1-13b-wasted-power-through-a-store-behind-two-links](engine-check-2026-12-22/issues/e1-13b-wasted-power-through-a-store-behind-two-links.md)
- The user still cannot say on which side the grid tie opens, so the island earthing check cannot take it into account. [e3-11-live-33-kv-section-without-earth](engine-check-2026-12-22/issues/e3-11-live-33-kv-section-without-earth.md)
- Saved report documents, decision studies, run evidence and older snapshots are still not marked as computed before the correction. (partly done) [e4-05-stored-copies-show-old-figures-unmarked](engine-check-2026-12-22/issues/e4-05-stored-copies-show-old-figures-unmarked.md)
- A study that varies the electricity price still moves only the market price, not the tariff energy charge, although you decided both move together (GRID-PRICE-1); the app says so. [e5-25-grid-energy-price-leaves-out-the-tariff](engine-check-2026-12-22/issues/e5-25-grid-energy-price-leaves-out-the-tariff.md)
- The UK, Canada and US regional defaults still cost a gas engine set as a simple-cycle gas turbine. [e5-32-regional-gas-gensets-are-turbines](engine-check-2026-12-22/issues/e5-32-regional-gas-gensets-are-turbines.md)
- A design with a single unit still does not say in the result that it has no spare. [e6-15-a-single-transformer-escapes-n-1](engine-check-2026-12-22/issues/e6-15-a-single-transformer-escapes-n-1.md)
- The sizing loop still does not try the next size down, which you asked for (LOOP-SIZE-DOWN-1). [e8-05-rounding-up-can-miss-a-cheaper-transformer](engine-check-2026-12-22/issues/e8-05-rounding-up-can-miss-a-cheaper-transformer.md)
- Hours held at a connection agreement's cap are still not flagged or counted as at the import limit. [e8-17-load-shape-flags-leave-out-the-cap-of-a-connection-agreement](engine-check-2026-12-22/issues/e8-17-load-shape-flags-leave-out-the-cap-of-a-connection-agreement.md)
- The plan sets aside an assumed 1 % of the largest load for site losses instead of taking the losses the study finds and solving again by itself; the user must type the figure in and solve again. (partly done) [e3-10-island-plan-leaves-no-room-for-losses](engine-check-2026-12-22/issues/e3-10-island-plan-leaves-no-room-for-losses.md)
- The follow-up is not built: the app never asks 'Signed for this project?' for a contract on plant already standing, so a fee signed for the project still cancels out (the case only says it is not counted). (partly done) [e5-26-contract-fee-cancels-in-comparison](engine-check-2026-12-22/issues/e5-26-contract-fee-cancels-in-comparison.md)
- The study does not read the lowest and highest grid fault levels entered on the project's grid connection; it uses only the one bus figure or an assumed one, so the lowest level stays assumed until typed into the campus file. (partly done) [e6-02-filter-judged-at-min-fault-level](engine-check-2026-12-22/issues/e6-02-filter-judged-at-min-fault-level.md)

### Grid study coherence

- Transformers of an imported grid are listed but still not drafted into the campus. (partly done) [12-campus-draft-drops-elements-silently](gridspine-coherence-2026-12-22/issues/12-campus-draft-drops-elements-silently.md)
- Only the frequency check counts a fleet as separate units; the campus build, the oscillation check and the equipment schedule still treat it as one large set. (partly done) [18-genset-fleet-counted-differently](gridspine-coherence-2026-12-22/issues/18-genset-fleet-counted-differently.md)
- Still left: the PSS/E pack's outage file cannot be imported back, the grid machine is capped at 100 MW, and unused imported study files are not named. (partly done) [21-small-import-and-adequacy-gaps](gridspine-coherence-2026-12-22/issues/21-small-import-and-adequacy-gaps.md)
- No stated finishing time for a week-long island check exists. [22-island-checks-do-not-scale-to-a-week](gridspine-coherence-2026-12-22/issues/22-island-checks-do-not-scale-to-a-week.md)
- The planning study still always runs on the built-in 39-bus test grid. [23-planning-study-accepts-a-real-grid](gridspine-coherence-2026-12-22/issues/23-planning-study-accepts-a-real-grid.md)
- Findings of the grid checks do not feed back into the plan; this is planned for the integrated design (issue 47 on claude/reliability-network-spec) and open for the plain expansion plan. [24-grid-findings-return-to-the-expansion-plan](gridspine-coherence-2026-12-22/issues/24-grid-findings-return-to-the-expansion-plan.md)
- Proof that a size was solved can be lost when a plan is saved, for links and for results that are all zero. [26-solved-size-evidence-lost](gridspine-coherence-2026-12-22/issues/26-solved-size-evidence-lost.md)
- Batteries and links are refused by name but still not carried into the planning study. [30-planning-study-carries-batteries-and-links](gridspine-coherence-2026-12-22/issues/30-planning-study-carries-batteries-and-links.md)

### Integrated design

- A rarely started motor is still judged on the stricter frequent-start limit, so it can fail wrongly. [35-motor-start-infrequent-limit](integrated-design/issues/35-motor-start-infrequent-limit.md)
- The investment table does not warn when a chosen transformer misses the EU minimum efficiency. [36-transformer-efficiency-flag](integrated-design/issues/36-transformer-efficiency-flag.md)

### Grid compliance

- The programme cannot take a rated current for a series capacitor, so capacitor loading is never judged (the report says so). [01h-series-capacitor-rated-current](grid-compliance/issues/01h-series-capacitor-rated-current.md)
- The fast outage screen still refuses any site with a closed switch between two busbars. [01i-lightsim-bus-couplers](grid-compliance/issues/01i-lightsim-bus-couplers.md)
- The fast outage screen still refuses some transformers with an off-nominal voltage rating or tap setting. [01l-lightsim-off-nominal-hv-and-tapped](grid-compliance/issues/01l-lightsim-off-nominal-hv-and-tapped.md)
- The exported DC sensitivity tables and the two-outage screen still refuse any network with a series capacitor. [01m-dc-sensitivities-series-capacitors](grid-compliance/issues/01m-dc-sensitivities-series-capacitors.md)
- The PSS/E package has no static short-circuit script that closes series-capacitor bypasses, so a fault study run by hand in PSS/E does not treat them as bypassed. [01p-psse-fault-runs-bypassed-caps](grid-compliance/issues/01p-psse-fault-runs-bypassed-caps.md)
- A user still cannot declare which units make up a plant. [04f-declared-plant-members-and-aggregated-variant](grid-compliance/issues/04f-declared-plant-members-and-aggregated-variant.md)
- Shunt losses are still not written to the PowerFactory file, pending a verified attribute name. [17-dgs-shunt-loss-attribute](grid-compliance/issues/17-dgs-shunt-loss-attribute.md)
- The PSS/E scripts still record current at the machine terminal, not at the grid connection point; needs a PSS/E licence. [25-psspy-poc-end-current-channel](grid-compliance/issues/25-psspy-poc-end-current-channel.md)
- Two PSS/E behaviour assumptions are still unverified against a licensed PSS/E (logged poll time, control reference scaling). [33-psse-poll-time-and-plant-current-assumptions](grid-compliance/issues/33-psse-poll-time-and-plant-current-assumptions.md)
- The run reads the uploaded outage list with the computer's default text encoding, so names with special characters can be misread or fail. [38-tso-contingency-list-run-read-encoding](grid-compliance/issues/38-tso-contingency-list-run-read-encoding.md)
- The report pack still reads only two of the eight study packages. [39-report-pack-reads-two-of-eight-packages](grid-compliance/issues/39-report-pack-reads-two-of-eight-packages.md)
- Voltage control results are sent by the server but no screen shows them. [40-voltage-control-results-have-no-view](grid-compliance/issues/40-voltage-control-results-have-no-view.md)
- The PowerFactory file leaves out closed switches between busbars, so busbars that are joined on site are separate in that model (it notes this). [01q-dgs-bus-bus-switches](grid-compliance/issues/01q-dgs-bus-bus-switches.md)

### Templates end to end

- After signing in again the study's solve is still not restored for the results pages, so figures come from the live network; some views now warn and ask for a re-run. (partly done) [71-te-58-study-solve-lost-on-resume](template-e2e/issues/71-te-58-study-solve-lost-on-resume.md)
- No screen reads the report's own check of whether it matches the current network; only the separate edited-since-study banner warns. [90-show-eh-report-inputs-freshness](template-e2e/issues/90-show-eh-report-inputs-freshness.md)

### Data-centre study chain

- A project that must survive the loss of a line is still sized without that requirement (only a note says so). [69-sclopf-projects-sized-as-plain-lopf](dc-template-study-chain/issues/69-sclopf-projects-sized-as-plain-lopf.md)
- A copy or bundle of a project does not carry the sub-second load profile, so it has to be generated again. [06c-carry-dc-hires-artefacts-in-project-bundles](dc-template-study-chain/issues/06c-carry-dc-hires-artefacts-in-project-bundles.md)
- The study steps keep no record of the generated sub-second load, so they cannot show it as done or out of date. [06d-sub-second-load-in-the-stage-record](dc-template-study-chain/issues/06d-sub-second-load-in-the-stage-record.md) — open PR #3489
- The planning step that should use the smoothed grid-connection load still does not read it. [07b-stage-3-reads-the-smoothed-poc-series](dc-template-study-chain/issues/07b-stage-3-reads-the-smoothed-poc-series.md)
- The mix comparison is calculated, but there is no screen, stored choice or chat tool to see it. (partly done) [21-mix-comparison](dc-template-study-chain/issues/21-mix-comparison.md)
- The normal-day and bad-day dispatch is calculated and stored, but the screens that show it are not built. (partly done) [27-dispatch-mode-views](dc-template-study-chain/issues/27-dispatch-mode-views.md)
- Nothing builds the list of dynamic simulation cases from the study's own results. [28-dynamic-case-builder-from-the-chain](dc-template-study-chain/issues/28-dynamic-case-builder-from-the-chain.md)
- A failed simulation result does not yet turn into a design change and a re-plan. [29-read-back-results-become-planning-cuts](dc-template-study-chain/issues/29-read-back-results-become-planning-cuts.md)
- Case files can be downloaded and some grid results uploaded and judged, but the dynamics step does not show the design changes made, the case-to-change table, or a 'not run yet' limitation in the report. (partly done) [30-dynamics-step-views](dc-template-study-chain/issues/30-dynamics-step-views.md)
- The report still has no chapters for the mix comparison, outage dispatch modes, carbon-free matching, dynamics verdicts or the three-futures comparison. (partly done) [34-report-chapters-planning-dispatch-dynamics-and-sce](dc-template-study-chain/issues/34-report-chapters-planning-dispatch-dynamics-and-sce.md)
- There is no end-to-end test of the reference study in Guided and Expert mode. [39-reference-study-end-to-end-in-both-modes](dc-template-study-chain/issues/39-reference-study-end-to-end-in-both-modes.md)
- The system-event case writer exists, but a campus run in the app does not yet write those cases. (partly done) [47-psse-system-event-cases-and-channels](dc-template-study-chain/issues/47-psse-system-event-cases-and-channels.md) — open PR #3448
- Simulation results for system events (frequency dip, rate of change, rotor swings, oscillation) are not judged. [49-read-back-judgments-for-system-events](dc-template-study-chain/issues/49-read-back-judgments-for-system-events.md)
- The export now has the network and load playback; the remaining control-parameter sheets and the shaft model are not built. (partly done) [50-pscad-emt-export-network-load-playback-and-control-sheets](dc-template-study-chain/issues/50-pscad-emt-export-network-load-playback-and-control-sheets.md)
- The underlying ramp calculation is fixed, but the data-centre combined-cycle turbine still has no ramp limit, so it can reach full power in its start hour. (partly done) [53-ccgt-ramp-row-for-committable-units](dc-template-study-chain/issues/53-ccgt-ramp-row-for-committable-units.md)
- A study with the combined-cycle turbine cannot use the CO2 limit goal; the run is refused. [54-co2-cap-counts-fuel-curve-co2](dc-template-study-chain/issues/54-co2-cap-counts-fuel-curve-co2.md)
- The reliability diagram cannot include one piece of equipment, such as a shared busbar, on two paths. [55-rbd-shared-components](dc-template-study-chain/issues/55-rbd-shared-components.md)
- The check of the shortened time base still does not measure its error in yearly cost or battery use. [56-time-base-cost-and-throughput-error](dc-template-study-chain/issues/56-time-base-cost-and-throughput-error.md)
- Battery wear now lowers the earnings in the investment case, but the hour-by-hour operation still assumes a new battery every year; the app says so. (partly done) [57-bess-capacity-fade-into-dispatch](dc-template-study-chain/issues/57-bess-capacity-fade-into-dispatch.md)
- The guided decision study still ignores battery wear, so the battery looks more profitable than it is; the app says so. [58-bess-degradation-into-the-decision-study](dc-template-study-chain/issues/58-bess-degradation-into-the-decision-study.md)
- The app reads shared-failure groups a project already has, but it still does not propose any from how the site is wired. (partly done) [59-template-common-cause-groups-from-topology](dc-template-study-chain/issues/59-template-common-cause-groups-from-topology.md)
- Building the staged ammonia example twice now gave identical results, but no cause was ever named and no test checks it, so it cannot be called fixed. (not confirmed) [62-ammonia-staged-first-build-differs](dc-template-study-chain/issues/62-ammonia-staged-first-build-differs.md)
- The sizing loop still ignores the project's own solver and presolve settings (it says so). [67-sizing-loop-merges-project-solver-options](dc-template-study-chain/issues/67-sizing-loop-merges-project-solver-options.md)
- A finished comparison is still lost when the server restarts. [75-persist-intent-comparison-record](dc-template-study-chain/issues/75-persist-intent-comparison-record.md)
- Only the first study step can be marked done on a project itself; reliability, load, time base, planning, dispatch, dynamics, report and naming the connection bus are left. (partly done) [78-stage-records-on-the-base-project](dc-template-study-chain/issues/78-stage-records-on-the-base-project.md) — open PR #3445, #3449, #3489
- A user still cannot upload a measured load trace; results always use the made-up one. [79-measured-load-trace-has-no-way-in](dc-template-study-chain/issues/79-measured-load-trace-has-no-way-in.md)
- Battery replacement year and wear cost are computed but still not shown on screen. [80-lifecycle-cost-block-is-hidden](dc-template-study-chain/issues/80-lifecycle-cost-block-is-hidden.md)
- Seven linked-day and firm-power settings still have no control in the app. [81-linked-days-and-firm-power-have-no-control](dc-template-study-chain/issues/81-linked-days-and-firm-power-have-no-control.md)
- Saving and reopening a project can still mark results out of date although nothing changed. [85-input-fingerprint-changes-when-a-save-drops-a-default-series](dc-template-study-chain/issues/85-input-fingerprint-changes-when-a-save-drops-a-default-series.md)
- Each export pack still stores its own copy of the load curves, so large runs take much disk and time. [88-emt-pack-one-copy-of-the-load-windows-per-run](dc-template-study-chain/issues/88-emt-pack-one-copy-of-the-load-windows-per-run.md)
- Expert shows a study stage as Done even when its freshness is unknown, where Guided adds 'Not yet checked'. (partly done) [01c-expert-lists-no-study-chain-status](dc-template-study-chain/issues/01c-expert-lists-no-study-chain-status.md)
- No screen or chat tool starts or watches the feedback loop, so its round count, elapsed time and cost-drop flag are not visible, and outside cuts cannot be passed to a run. (partly done) [32-chain-feedback-driver](dc-template-study-chain/issues/32-chain-feedback-driver.md)
- Before/after results are reported only for the data centre example, not every moved template, and the UK, US and Canadian price sets still price the gas genset as a gas turbine. (partly done) [60-gas-genset-priced-from-its-own-engine-rows](dc-template-study-chain/issues/60-gas-genset-priced-from-its-own-engine-rows.md)

### assistant-assurance

- Many assistant actions that change things still do not check afterwards that the change happened. (partly done) [11-required-guards-and-effect-verification](assistant-assurance/issues/11-required-guards-and-effect-verification.md)
- Two chats can still change the same thing at once if they use different write tools. [46b-other-write-tools-not-held-across-chats](assistant-assurance/issues/46b-other-write-tools-not-held-across-chats.md)
- Run metrics are still refused when too many snapshots are excluded. [50-run-metrics-range-encoded-excluded-snapshots](assistant-assurance/issues/50-run-metrics-range-encoded-excluded-snapshots.md)

### battery-relief

- Battery relief still cannot treat real transformers as the site connection. [01-real-transformers-as-connections](battery-relief/issues/01-real-transformers-as-connections.md)
- The outage sweep and stress scenarios still assume batteries help in every outage. [02-outage-sweep-and-stress-scenarios](battery-relief/issues/02-outage-sweep-and-stress-scenarios.md)
- Battery relief of feeders without a stated control is still not handled. [03-feeder-relief-without-a-control](battery-relief/issues/03-feeder-relief-without-a-control.md)
- Equally full batteries with long time steps still give "Not decided". [04-equally-full-batteries-in-long-steps](battery-relief/issues/04-equally-full-batteries-in-long-steps.md) — open PR #3485

### claude-island-study-not-checked

- A fully fixed plan still reads "Not checked" instead of running the survival check, and its fuel line is not checked either. [01-island-study-of-a-fixed-plan-runs-the-survival-check](claude-island-study-not-checked/issues/01-island-study-of-a-fixed-plan-runs-the-survival-check.md)

### claude-lcoe-contract-settlement

- A year in which exports earn less than nothing is still counted as a cost, raising the cost per MWh (no template has such a year). [05-negative-export-year-counts-as-cost](claude-lcoe-contract-settlement/issues/05-negative-export-year-counts-as-cost.md)

### claude-real-rate-1

- Equipment sizing still leaves out contingency and the share of the money paid before construction ends. [08-contingency-and-timing-in-sizing](claude-real-rate-1/issues/08-contingency-and-timing-in-sizing.md)
- The second change the issue asks for is missing: an older template project (7 %, inflation 0) is not corrected when opened, with the one-time message and the way to set it back. (partly done) [01-one-real-rate](claude-real-rate-1/issues/01-one-real-rate.md)
- The app never names a piece of equipment whose addition lowers the profit after tax, and does not show per battery the wear by the curve beside the wear charged (only a warning flag). (partly done) [05-battery-cell-life-in-sizing](claude-real-rate-1/issues/05-battery-cell-life-in-sizing.md)

### clean-energy-share

- Power from batteries is still not counted as carbon-free, so a clean-energy target makes the plan build more. [01-battery-power-is-not-counted-as-carbon-free](clean-energy-share/issues/01-battery-power-is-not-counted-as-carbon-free.md)

### copies-carry-grid-study

- Decision study options leave the grid equipment out and nothing says so. [03-decision-study-options-do-not-count-grid-equipment](copies-carry-grid-study/issues/03-decision-study-options-do-not-count-grid-equipment.md)

### dc-template-review-2026-11-24

- The exports have not been checked in PSS/E, PowerFactory or PSCAD; this needs a person with licences. [11-external-tool-validation-record](dc-template-review-2026-11-24/issues/11-external-tool-validation-record.md)
- The timeline chart does not mark the time-to-power date or draw served, shed and curtailed load after a run (both are text lines only). (partly done) [06-demand-vs-energization-timeline](dc-template-review-2026-11-24/issues/06-demand-vs-energization-timeline.md)

### dgs-seed

- If a seeded AC load flow does not converge, it is not retried from a flat start. [01-seeded-pf-fails-on-parallel-shifted-loop](dgs-seed/01-seeded-pf-fails-on-parallel-shifted-loop.md)

### engine-prices

- Projects whose candidates come from an older price pack are refused instead of handled. [01-candidates-on-an-older-pack](engine-prices/issues/01-candidates-on-an-older-pack.md)
- Methane leaking from gas engines is not counted in emissions; the app says so among its assumptions and the owner has not decided. [02-count-the-methane-of-gas-engines](engine-prices/issues/02-count-the-methane-of-gas-engines.md)
- When several battery sizes cost the same, the results do not say so and a project check can read as unresolved. [03-equal-cost-battery-hours](engine-prices/issues/03-equal-cost-battery-hours.md)

### experience-2026-12-22

- The summary now leads with the study verdict, but the adequacy card can still show a green cap, and the shortfall-against-goal bar, supply chart and folded assumptions are missing. (partly done) [01-answer-first](experience-2026-12-22/issues/01-answer-first.md)

### genset-proof-spare

- The backup proof cannot test generators fed from a fuel bus or unlisted turbine and fuel-cell candidates; it says not shown. [02-gensets-fed-from-a-fuel-bus](genset-proof-spare/issues/02-gensets-fed-from-a-fuel-bus.md)

### guided-results

- Expert now shows the study verdict and shortfall, but has no Why this number, and chat cannot explain those figures. (partly done) [05-expert-results-parity](guided-results/issues/05-expert-results-parity.md)
- Bills built on demo tariffs are not labelled as demo data. [16-bill-demo-tariff-label](guided-results/issues/16-bill-demo-tariff-label.md)

### homer-parity

- Load growth works in the optimisation, but the finance years do not yet grow with it. (partly done) [04-annual-load-growth](homer-parity/issues/04-annual-load-growth.md)
- No screen shows the renewable share that the solved network actually reached. [07-achieved-renewable-fraction-has-no-view](homer-parity/issues/07-achieved-renewable-fraction-has-no-view.md)

### island-fuel-tank

- The size of the site's fuel tank cannot be entered, so the fuel requirement is never checked (the app says not checked). [01-tank-size-as-an-input](island-fuel-tank/issues/01-tank-size-as-an-input.md) — open PR #3352

### library-gap-implementation

- The FMEA worksheet on screen does not show which entries had their basis refused; the readiness checklist and report do. [13e-fmea-worksheet-refused-basis-ui](library-gap-implementation/issues/13e-fmea-worksheet-refused-basis-ui.md)
- An organisation administrator has no way to switch web research on or off. [21a-org-admin-switch-for-web-research](library-gap-implementation/issues/21a-org-admin-switch-for-web-research.md)
- An organisation admin has no way to switch web research on or suspend it; only a database edit can. (partly done) [21-research-web-fetch-allowlist-audit-and-switch](library-gap-implementation/issues/21-research-web-fetch-allowlist-audit-and-switch.md)

### live-copilot

- Equipment that is simply not built yet or retired is still reported as missing data by the plausibility check. [20d-plausibility-inactive-branches-not-a-gap](live-copilot/issues/20d-plausibility-inactive-branches-not-a-gap.md)
- A multi-step plan paused at an ordinary confirmation card cannot be continued from that card. [51-plan-paused-at-a-card-has-no-continue](live-copilot/issues/51-plan-paused-at-a-card-has-no-continue.md)
- The network report has no sensitivity chapter. [52-network-report-has-no-sensitivity-chapter](live-copilot/issues/52-network-report-has-no-sensitivity-chapter.md)

### matpower-export

- The rating-of-zero problem is fixed, but importing a MATPOWER file still ignores the generators' set power output. (partly done) [01-ratings-and-generator-output](matpower-export/issues/01-ratings-and-generator-output.md)

### offgrid-running-diesels

- Off the grid, the sizing step can try to fix a failure by enlarging generators that are not running; the app then stops and says so. [01-hub-cut-rows-count-idle-genset-units](offgrid-running-diesels/issues/01-hub-cut-rows-count-idle-genset-units.md)
- Both shipped microgrid examples still fail the app's own island frequency check in many hours. [04-microgrid-templates-fail-their-own-frequency-check](offgrid-running-diesels/issues/04-microgrid-templates-fail-their-own-frequency-check.md)

### performance-2026-12-22

- The app still recalculates the same network fingerprint many times within one request, which makes jobs slow. [03-reuse-the-input-fingerprint](performance-2026-12-22/issues/03-reuse-the-input-fingerprint.md)
- The Mac build still runs the whole test suite in one serial job that is expected to exceed its time limit. [07-macos-build-test-gate](performance-2026-12-22/issues/07-macos-build-test-gate.md)
- Solves still run inside the server process, so other users are slowed while one runs. [09-solve-in-a-separate-process](performance-2026-12-22/issues/09-solve-in-a-separate-process.md)
- Result charts still rebuild their labels on every redraw and the idle redraws were not addressed. [10-idle-chart-re-renders](performance-2026-12-22/issues/10-idle-chart-re-renders.md)
- An idle open project still asks the server for updates far more often than the agreed single check. [11-merge-the-polls](performance-2026-12-22/issues/11-merge-the-polls.md)
- Opening a project after a restart still loads it in a way that holds up every other request. [12-load-projects-off-the-event-loop](performance-2026-12-22/issues/12-load-projects-off-the-event-loop.md)
- The list of files needing merge-rules review and Security on the exact version leaves out helper files the browser journeys depend on, so a change weakening a journey check is treated as ordinary code. (partly done) [14-full-suite-on-batches-only](performance-2026-12-22/issues/14-full-suite-on-batches-only.md)

### project-io

- The report of what an import changed is saved but cannot be read in the app. [18-import-report-read-view](project-io/issues/18-import-report-read-view.md)
- The app never shows that a project's library items have changed since it was saved. [23-library-drift-is-not-shown](project-io/issues/23-library-drift-is-not-shown.md)
- 'Overwrite & Create' no longer keeps the old chat, but still keeps the old project's uploads, reports and layout. (partly done) [24-forced-create-keeps-old-side-files](project-io/issues/24-forced-create-keeps-old-side-files.md)
- If saving fails or is refused before switching projects, the switch still happens and unsaved edits can be lost with only a log line. [25-other-refused-saves-before-a-switch](project-io/issues/25-other-refused-saves-before-a-switch.md)
- A first save of a new network can overwrite an existing project that has no results, without asking. [26-first-save-over-an-existing-project](project-io/issues/26-first-save-over-an-existing-project.md)

### provenance-graph

- Some result readings can still read the live model without the guard used elsewhere. [17-results-json-readers-through-ctx-read](provenance-graph/issues/17-results-json-readers-through-ctx-read.md)

### results-workbook

- The Excel export still leaves out the bill, contracts, products and grid risk sheets. [05-commercial-product-and-grid-risk-sheets](results-workbook/issues/05-commercial-product-and-grid-risk-sheets.md)

### site-commercial-ux

- A live lookup redirected to another operator is still read with the first operator's rules; only test hosts are listed today. [05a-refuse-redirect-to-another-operator](site-commercial-ux/issues/05a-refuse-redirect-to-another-operator.md)

### staged-goal

- The staged concentrator example still misses its reliability goal in 2027 and shows Not certified (owner decided STAGE-GOAL-1 that it must be repaired). [02-concentrator-example-misses-its-goal-in-2027](staged-goal/issues/02-concentrator-example-misses-its-goal-in-2027.md)

### study-harness

- Studies that run on a private copy of the project do not get the common-cause failure groups, so a rule that uses them cannot run there. [68-private-study-copies-miss-the-common-cause-groups](study-harness/issues/68-private-study-copies-miss-the-common-cause-groups.md)

### template-outage-data

- Only the data-centre transformer and hospital feeder have sourced failure figures; the grid connection (which decides the data-centre results), engines, batteries and others still have none. (partly done) [01-failure-figures-in-the-templates](template-outage-data/issues/01-failure-figures-in-the-templates.md) — open PR #3295
- The app now warns that each modelled week starts with full batteries, but the simulation still does so, even during an outage. (partly done) [02-stores-start-each-week-full](template-outage-data/issues/02-stores-start-each-week-full.md) — open PR #3277

### Walkthrough asset-investment-2026-11-17

- Chained must-stay-on pockets are still not simulated, and the sizing loops and the Expert Monte Carlo still do not count feeder outage hours. (partly done) [09-critical-feeders-outside-certification](walkthroughs/asset-investment-2026-11-17/issues/09-critical-feeders-outside-certification.md) — open PR #3470

### Walkthrough control-strategy-2026-11-17

- The island study has no unit type for an electrolyser rectifier. [14-electrolyser-rectifier-no-island-unit-kind](walkthroughs/control-strategy-2026-11-17/issues/14-electrolyser-rectifier-no-island-unit-kind.md)

### Walkthrough e2e-2026-12-09

- The reliability line is fixed, but the Control row still always says 'No control results yet'. (partly done) [12-results-summary-says-no-control-results-yet-no-rel](walkthroughs/e2e-2026-12-09/dc/issues/12-results-summary-says-no-control-results-yet-no-rel.md)
- A solve still makes the hub review read as out of date. [18-eh-review-reads-stale-after-a-solve](walkthroughs/e2e-2026-12-09/dc/issues/18-eh-review-reads-stale-after-a-solve.md)
- The investment case shows a positive NPV without saying the design misses its reliability goal. [13-microgrid-npv-positive-beside-not-certified](walkthroughs/e2e-2026-12-09/finance-2/issues/13-microgrid-npv-positive-beside-not-certified.md)
- The 'Share' box still does not say it is a fraction, so 0.5 means 50 %. [14-share-unit-unclear](walkthroughs/e2e-2026-12-09/finance/issues/14-share-unit-unclear.md)
- The cable loading check still says "pass" when there is no cable to check. [06-cable-loading-pass-no-cable](walkthroughs/e2e-2026-12-09/grid/issues/06-cable-loading-pass-no-cable.md)
- Hydrogen cost is now in Expert, but the Guided yearly cost (7.6M) and the Expert total (9.02M) still differ with nothing saying why. (partly done) [05-headline-figures-disagree-and-no-h2-cost-in-expert](walkthroughs/e2e-2026-12-09/h2/issues/05-headline-figures-disagree-and-no-h2-cost-in-expert.md)
- The headline now states its basis, but the separate "Cost of hydrogen" card still does not say the volume, period or costs included, nor why the staged figure differs. (partly done) [07-hydrogen-cost-card-has-no-basis](walkthroughs/e2e-2026-12-09/h2/issues/07-hydrogen-cost-card-has-no-basis.md)
- The "Biggest risks" list still includes items marked as not counted. [08-risks-list-ranks-not-counted-items](walkthroughs/e2e-2026-12-09/h2/issues/08-risks-list-ranks-not-counted-items.md)
- Guided results for the renewables-producer example still show no battery size and no revenue by stream. [04-ipp-guided-results-omit-battery-size-and-revenue-streams](walkthroughs/e2e-2026-12-09/process/issues/04-ipp-guided-results-omit-battery-size-and-revenue-streams.md)
- Two windows signed in to one account can still edit the same project with no warning, although the owner decided the second should be locked out. [07-same-user-two-sessions-share-lock](walkthroughs/e2e-2026-12-09/project/issues/07-same-user-two-sessions-share-lock.md)

### Walkthrough e2e-2026-12-22

- After an edit, a battery the study built drops out of the Monte Carlo run and no line names it. [35-a-battery-the-study-built-is-not-named-as-left-out](walkthroughs/e2e-2026-12-22/dc-expert/issues/35-a-battery-the-study-built-is-not-named-as-left-out.md)
- Importing a MATPOWER case still ignores the generators' output values in the file. (partly done) [03-matpower-export-import-drop-data](walkthroughs/e2e-2026-12-22/grid/issues/03-matpower-export-import-drop-data.md)
- In the PSS/E export the grid and converter source impedances are still a fixed assumed value (gensets are fixed). (partly done) [08-raw-zsorce-constant](walkthroughs/e2e-2026-12-22/grid/issues/08-raw-zsorce-constant.md)
- A PSS/E v35 file with its usual '@!' header lines is refused. [14-psse-v35-header-lines-refused](walkthroughs/e2e-2026-12-22/grid/issues/14-psse-v35-header-lines-refused.md)
- An Excel workbook naming an unknown node or type imports without complaint and fails only when run. [17-excel-workbook-unknown-node-or-type](walkthroughs/e2e-2026-12-22/grid/issues/17-excel-workbook-unknown-node-or-type.md)
- One hour that fails to solve still stops the whole study. [20-one-diverged-hour-fails-the-study](walkthroughs/e2e-2026-12-22/grid/issues/20-one-diverged-hour-fails-the-study.md)
- The grid study refuses a staged project whose units have no build year. [35-grid-study-refuses-a-staged-project-without-build-years](walkthroughs/e2e-2026-12-22/grid/issues/35-grid-study-refuses-a-staged-project-without-build-years.md) — open PR #3455
- A plant built of several modules gets a dearer, not exact, reserve cover (the results page says so). [37-exact-cover-for-a-plant-of-modules](walkthroughs/e2e-2026-12-22/grid/issues/37-exact-cover-for-a-plant-of-modules.md) — open PR #3537
- An island study made before a network edit still reads as a pass (with a note to re-run), and a reactive-power shortfall with a zero-sized unit reads 'unknown'. (partly done) [18-island-ride-through-false-pass](walkthroughs/e2e-2026-12-22/h2/issues/18-island-ride-through-false-pass.md)
- Loading reference costs can still write euro prices into a case kept in another currency; only the investment case now warns beside the figures. (partly done) [03-cost-reference-writes-eur-into-a-non-eur-case](walkthroughs/e2e-2026-12-22/ipp-finance/issues/03-cost-reference-writes-eur-into-a-non-eur-case.md)
- The business case still cannot be run on the result of a Guided study. [04-business-case-cannot-run-on-a-guided-study-solve](walkthroughs/e2e-2026-12-22/ipp-finance/issues/04-business-case-cannot-run-on-a-guided-study-solve.md)
- A project whose last run failed still opens as completed after reopening. [01-reopened-failed-run-reads-completed](walkthroughs/e2e-2026-12-22/shared/issues/01-reopened-failed-run-reads-completed.md) — open PR #3420
- After a server restart, the next message from an open chat tab still reaches the assistant without the earlier conversation. [04-chat-forgets-the-conversation-after-a-restart](walkthroughs/e2e-2026-12-22/shared/issues/04-chat-forgets-the-conversation-after-a-restart.md)
- The workbook's operating cost line still includes storage charging, so it differs from the report's. [12-opex-differs-between-report-and-workbook](walkthroughs/e2e-2026-12-22/shared/issues/12-opex-differs-between-report-and-workbook.md)
- A paused tab can still show the other project's values under its own name. [15-a-paused-tab-shows-the-other-projects-values](walkthroughs/e2e-2026-12-22/shared/issues/15-a-paused-tab-shows-the-other-projects-values.md)
- A second tab on the same project still keeps showing old network values. [16-second-tab-never-refreshes](walkthroughs/e2e-2026-12-22/shared/issues/16-second-tab-never-refreshes.md)
- The status bar, results header, Compare and the assistant still do not all mark results out of date after a value edit (the results tabs do). [17-out-of-date-missing-in-some-places](walkthroughs/e2e-2026-12-22/shared/issues/17-out-of-date-missing-in-some-places.md)
- The Summary page of the downloaded investment workbook does not say the case is out of date; only the About page does, although both were asked for. (partly done) [15-workbook-of-a-stale-case-does-not-say-so](walkthroughs/e2e-2026-12-22/ipp-finance/issues/15-workbook-of-a-stale-case-does-not-say-so.md)
- When a unit setting differs between the island settings and the campus file, the integrated design's off-grid verdict does not name it beside the verdict, and the two 'apply recommended settings' approval cards do not say the last campus run becomes out of date. (partly done) [05-plan](walkthroughs/e2e-2026-12-22/microgrid/issues/05-plan.md)
- On staged plans with a curtailment cost, the cost figure still charges for plant that is not built yet. (partly done) [11-curtailment-counts-unbuilt-plant](walkthroughs/e2e-2026-12-22/microgrid/issues/11-curtailment-counts-unbuilt-plant.md)
- The report for a multi-period project still has no price figures. (partly done) [12-staged-report-loses-chapters](walkthroughs/e2e-2026-12-22/microgrid/issues/12-staged-report-loses-chapters.md)

### Walkthrough templates-2026-11-20

- Headline money now has a currency and a reason beside missing figures; other tables are still raw numbers and nothing links to the missing input. (partly done) [06-investment-case-headline-returns-raw-and-incomplete](walkthroughs/templates-2026-11-20/issues/06-investment-case-headline-returns-raw-and-incomplete.md)

### Walkthrough templates-2026-11-21

- It is not proven that a saved discount rate reaches every asset's cost in the next run; the panel now says which rate sizing uses, but a two-run test is needed. (not confirmed) [02-economics-discount-rate-no-effect](walkthroughs/templates-2026-11-21/issues/02-economics-discount-rate-no-effect.md)
- A site with no load is still flagged for having nothing that must stay on, and no single connection size is shown across screens. [03-guided-connection-three-sizes-and-load-flag-on-ipp](walkthroughs/templates-2026-11-21/issues/03-guided-connection-three-sizes-and-load-flag-on-ipp.md)
- The cause of your own project going read-only after a long solve was never found and no fix is recorded. (not confirmed) [05-own-project-read-only-after-solve](walkthroughs/templates-2026-11-21/issues/05-own-project-read-only-after-solve.md)

### campus-cuts-verdict

- The island report still counts a UPS as failed when the rule says 'not judged, still on battery when the simulation ended', and never says which UPS runs empty in which event. (partly done) [01-ups-empty-in-summary-and-report](campus-cuts-verdict/issues/01-ups-empty-in-summary-and-report.md)

### dc-template-coherence-2026-12-10

- In Guided, the one Run does not run the business case; the user must go to Expert and start it. (partly done) [11b-business-case-in-guided](dc-template-coherence-2026-12-10/issues/11b-business-case-in-guided.md)
- The refusal offers naming the three futures by load growth or fuel price, but no screen or chat tool lets the user do that before creating them, so the one-week data centre template still needs a full year. (partly done) [20-three-futures-refused-on-a-partial-month](dc-template-coherence-2026-12-10/issues/20-three-futures-refused-on-a-partial-month.md)

### live-voice

- A server restarted within 90 seconds of a crash still leaves the dead server's speech session holding its reservation. (partly done) [25-startup-handlers-never-run](live-voice/issues/25-startup-handlers-never-run.md)

## C: wording and convenience

### Engine check

- The extra security check for a lost line still refuses to run when a ring of lines is open in some hours only. [e1-41b-n-1-with-a-ring-that-opens-by-the-hour](engine-check-2026-12-22/issues/e1-41b-n-1-with-a-ring-that-opens-by-the-hour.md)
- The island frequency check still uses one fixed response time of 0.5 s for the generators; only a note says so. [e3-09-one-response-time-for-every-engine](engine-check-2026-12-22/issues/e3-09-one-response-time-for-every-engine.md)
- The assistant still has no tool to read or set the unit size of a plant. [e4-56b-set-the-unit-size-in-chat](engine-check-2026-12-22/issues/e4-56b-set-the-unit-size-in-chat.md)
- One product reliability reading ignores the island setting for batteries; no shown figure is wrong today. [e4-56c-product-simulation-counts-a-plants-units](engine-check-2026-12-22/issues/e4-56c-product-simulation-counts-a-plants-units.md)
- The availability figure still does not say that the lowest hour of the connection schedule counts for the whole year. [e8-18-say-at-the-availability-figure-that-the-lowest-schedule-hour-counts](engine-check-2026-12-22/issues/e8-18-say-at-the-availability-figure-that-the-lowest-schedule-hour-counts.md) — open PR #3466

### Grid study coherence

- Drafting a campus for an unsolved plan with all units at 0 MW still writes an unusable file without saying so. (partly done) [26-a-campus-without-units-stops-with-a-key-error](gridspine-coherence-2026-12-22/issues/26-a-campus-without-units-stops-with-a-key-error.md)
- The page does not name the shared-cause groups that the simulation leaves out. [40-groups-outside-the-monte-carlo-fleet-are-not-named](gridspine-coherence-2026-12-22/issues/40-groups-outside-the-monte-carlo-fleet-are-not-named.md)
- On a staged plan the simulation does not say in which periods a shared-cause group has no effect. [41-monte-carlo-on-a-staged-plan-does-not-say-where-a-group-is-cut](gridspine-coherence-2026-12-22/issues/41-monte-carlo-on-a-staged-plan-does-not-say-where-a-group-is-cut.md)
- The fix is in, but the asked check that every shipped template without a schedule gives the same result as before is pinned for only the data-centre template. (partly done) [27-template-rbd-ignores-energization-on-single-period](gridspine-coherence-2026-12-22/issues/27-template-rbd-ignores-energization-on-single-period.md)

### Integrated design

- The chat assistant cannot read the integrated design result. [01-read-the-design-in-chat](integrated-design/issues/01-read-the-design-in-chat.md)
- A site without any cable still reads "Cable loading: pass". [35-cable-loading-passes-without-a-cable](integrated-design/issues/35-cable-loading-passes-without-a-cable.md)
- The "After the run" list says "not checked" where the table says "no limit". [36-after-run-says-not-checked-for-no-limit](integrated-design/issues/36-after-run-says-not-checked-for-no-limit.md)
- The chat assistant cannot set the design goal or start and stop a design run. [40-set-the-goal-in-chat](integrated-design/issues/40-set-the-goal-in-chat.md)
- The report's grid readiness table shows a verdict without the reason the page gives. [issue-report-reason](integrated-design/grid-checks-4/issue-report-reason.md)

### Grid compliance

- Outage results for a line already open at one end come out right, but its column in the factor table still holds non-zero factors and the issue's first test is missing. (partly done) [01n-dc-open-line-switch-keying](grid-compliance/issues/01n-dc-open-line-switch-keying.md)
- A test that pins one numerical safety threshold from both sides is still missing. [01o-dc-island-tol-floor-boundary](grid-compliance/issues/01o-dc-island-tol-floor-boundary.md)
- The small series-capacitor tidy-ups (rule wording, stricter tests, a missing note) are not done. [01s-series-capacitor-followups](grid-compliance/issues/01s-series-capacitor-followups.md)
- The PSS/E card does not show the plant or the model-set citation that the server sends. [04g-psse-card-shows-plant-and-citation](grid-compliance/issues/04g-psse-card-shows-plant-and-citation.md)
- A text value in a grid readiness result still reads unknown, and one message prints a raw program list. [34-band-pass-disposition-and-cap-list-text](grid-compliance/issues/34-band-pass-disposition-and-cap-list-text.md)

### Templates end to end

- Most internal names now read as plain words, but the automated walk-through still expects some raw underscore names to remain on screen. (partly done) [05-raw-names-in-ui](template-e2e/issues/05-raw-names-in-ui.md)
- The chat assistant cannot say that a result it reads comes from the guided study's own solve. [70-te-58-chat-reads-say-study-solve](template-e2e/issues/70-te-58-chat-reads-say-study-solve.md)
- The study panel heading still says Levers, a word the glossary says to avoid. [73-levers-heading-driver](template-e2e/issues/73-levers-heading-driver.md)
- The connection limit field still says it is the most the site can draw, even when only part of the rating is usable. [74-connection-limit-hint-below-full-pu](template-e2e/issues/74-connection-limit-hint-below-full-pu.md)
- On an off-grid site, Guided mode still has no button to the connection limits editor. [75-guided-no-way-to-the-connection-drawer-off-grid](template-e2e/issues/75-guided-no-way-to-the-connection-drawer-off-grid.md)
- The Expert asset editor can still open with blank fields until reopened; the test still retries around it. [77-expert-editor-opens-blank](template-e2e/issues/77-expert-editor-opens-blank.md)
- Before a run, a project with no load and no generation-only template still says the site pays for its energy today. [80-ic-before-run-line-no-load-without-template](template-e2e/issues/80-ic-before-run-line-no-load-without-template.md)
- The code suggests Expert's Run study button is now disabled without a site location, but no test shows it and nothing records a fix. (not confirmed) [82-expert-top-bar-run-study-enabled-when-unlocated](template-e2e/issues/82-expert-top-bar-run-study-enabled-when-unlocated.md)
- The top-bar location notice is still cut off; the full words appear only on hover or keyboard focus. [83-top-bar-location-notice-truncated](template-e2e/issues/83-top-bar-location-notice-truncated.md)
- A cost-reliability front still reads out of date after a campus edit that changes nothing it used. [84-front-basis-self-stales-on-campus-draft](template-e2e/issues/84-front-basis-self-stales-on-campus-draft.md)
- The sizing comparison still reads out of date after a campus edit that keeps the frequency. [85-sizing-freshness-on-study-basis](template-e2e/issues/85-sizing-freshness-on-study-basis.md)
- Loop verdicts still show internal setting names instead of the field labels. [86-verdict-shows-engine-key](template-e2e/issues/86-verdict-shows-engine-key.md)
- The Check risks button still looks enabled while a risk check is already running. [87-check-risks-second-start](template-e2e/issues/87-check-risks-second-start.md)
- The loop can still say the plan was restored for a status it does not know, and always blames an edit when it withholds the result. [88-restore-chip-names-only-what-happened](template-e2e/issues/88-restore-chip-names-only-what-happened.md)
- Whether prices outside the tiles should use the new form is still undecided and they are unchanged. [91-price-form-outside-tiles](template-e2e/issues/91-price-form-outside-tiles.md)
- Signed money amounts are still written differently from other amounts, with two helpers. [92-npv-signed-money-style](template-e2e/issues/92-npv-signed-money-style.md)

### Data-centre study chain

- While an edit is still being applied, nothing yet marks results as about to be out of date, so a result saved in that short moment can look current. [01b-edit-middleware-bumps-before-the-route](dc-template-study-chain/issues/01b-edit-middleware-bumps-before-the-route.md)
- The full-resolution load window cannot be downloaded; only a thinned version and the hourly schedule. [06e-full-resolution-window-download](dc-template-study-chain/issues/06e-full-resolution-window-download.md)
- When a smoothing run is out of date, the comparison silently leaves it out without saying so. [07d-compare-discloses-an-unapplied-smoothing-run](dc-template-study-chain/issues/07d-compare-discloses-an-unapplied-smoothing-run.md)
- A group name typed on the wrong kind of outage scenario is silently ignored instead of refused. [26b-contingency-stray-group-key](dc-template-study-chain/issues/26b-contingency-stray-group-key.md)
- The assistant in chat cannot run or read the three-futures scenario bundle. [31b-scenario-bundle-in-chat](dc-template-study-chain/issues/31b-scenario-bundle-in-chat.md)
- The assistant has no tools to run a single study step, although one route (chain feedback) now writes a step record. [38c-per-stage-run-tools](dc-template-study-chain/issues/38c-per-stage-run-tools.md)
- The spare-capacity formula is still written twice in two places (code tidiness; results are tied by a test). [57-shared-unit-headroom](dc-template-study-chain/issues/57-shared-unit-headroom.md)
- The blank Excel template still changes depending on which example projects were built earlier in the same session. [63-excel-template-bytes-order-dependent](dc-template-study-chain/issues/63-excel-template-bytes-order-dependent.md)
- The sizing note still strings its sentences together with semicolons. [66-sizing-basis-note-lines-join-with-semicolons](dc-template-study-chain/issues/66-sizing-basis-note-lines-join-with-semicolons.md)
- Two refusal messages still show raw internal error text to the user. [70-ram-step-refusals-carry-exception-text](dc-template-study-chain/issues/70-ram-step-refusals-carry-exception-text.md)
- A reliability result with no rows can still put an empty 'None' note on the planning step. [71-planning-note-none-for-a-ram-record-with-no-rows](dc-template-study-chain/issues/71-planning-note-none-for-a-ram-record-with-no-rows.md)
- Comparison errors still send the user to the data-centre load page even when the problem is elsewhere. [76-compare-routes-planning-refusals-to-dc-load](dc-template-study-chain/issues/76-compare-routes-planning-refusals-to-dc-load.md)
- The app now explains the refusal with the least emissions reachable, but the cause (which constraint binds) is not named anywhere. (partly done) [64-datacenter-co2-goal-infeasible](dc-template-study-chain/issues/64-datacenter-co2-goal-infeasible.md)

### accounts-onboarding

- The signed-out page still has no forgot-password option. [04-no-forgot-password-on-the-signed-out-page](accounts-onboarding/issues/04-no-forgot-password-on-the-signed-out-page.md)

### adequacy-loops

- The app still does not show what the single hour that decides the reserve margin costs. [10-what-the-hour-that-decides-the-margin-costs](adequacy-loops/issues/10-what-the-hour-that-decides-the-margin-costs.md)
- The number of peak hours used by the reserve margin has no field on screen. [11-the-number-of-peak-hours-has-no-field](adequacy-loops/issues/11-the-number-of-peak-hours-has-no-field.md)
- The random-network test with unequal availabilities (adding a unit never lowers the figure, shutting a branch never raises it) is not there any more. (partly done) [08-a-weak-unit-behind-an-import-lowers-the-credit](adequacy-loops/issues/08-a-weak-unit-behind-an-import-lowers-the-credit.md)

### anthropic-sdk-major

- The app has not moved to version 2 of the Anthropic library. [01-move-to-sdk-2x](anthropic-sdk-major/issues/01-move-to-sdk-2x.md)

### assistant-assurance

- Some tabs still check only what is on screen, and browser journeys and keyboard and screen-reader checks are missing. (partly done) [06-evidence-ux-and-navigation](assistant-assurance/issues/06-evidence-ux-and-navigation.md)
- Reviewer and assurance recovery work, but recovery for general tasks and effects and the final status audit are left. (partly done) [07-review-history-and-recovery](assistant-assurance/issues/07-review-history-and-recovery.md)
- The test gates run in CI, but domain review, calibration, load budgets, release enablement and full browser journeys are left. (partly done) [08-comprehensive-release-gates](assistant-assurance/issues/08-comprehensive-release-gates.md)
- The checked answer still has no scroll cue and the launcher chips are still hidden until hover. [56-checked-answer-scroll-cue-and-launcher-chip-jump](assistant-assurance/issues/56-checked-answer-scroll-cue-and-launcher-chip-jump.md)
- Requests in any language are not yet in scope; still waiting for triage. [57-arbitrary-language-request-scope](assistant-assurance/issues/57-arbitrary-language-request-scope.md)
- The broader storage economics feature has not been built. [58-broader-storage-economics](assistant-assurance/issues/58-broader-storage-economics.md)
- Assurance calibration and release gates are not done. [59-assurance-calibration-and-release-gates](assistant-assurance/issues/59-assurance-calibration-and-release-gates.md)
- A failed step on non-network data is still described as stopping after changing the network. [changed-before-error-phrase-wrong-for-non-network-stores](assistant-assurance/issues/changed-before-error-phrase-wrong-for-non-network-stores.md)
- The extra 'also check' point is not done: the sizing loop still passes on a solver cost without checking that it is a real number. (partly done) [47-frontier-cost-not-established-copy](assistant-assurance/issues/47-frontier-cost-not-established-copy.md)

### business-case

- The report variants are offered, but the real-app Word check on the hybrid template is not recorded. (partly done) [19-report-variants](business-case/issues/19-report-variants.md)
- Chat can run one sensitivity step, but cannot read the results or start and stop the full run. (partly done) [20a-sensitivities-in-chat](business-case/issues/20a-sensitivities-in-chat.md)
- A guided chart still says its source is the latest solve. [24-guided-chart-source-says-solve](business-case/issues/24-guided-chart-source-says-solve.md)
- Preset notes still name the internal setting refresh_years. [25-preset-notes-name-refresh-years-key](business-case/issues/25-preset-notes-name-refresh-years-key.md)
- GPU lines are still priced per "unit". [26-gpu-lines-priced-per-unit](business-case/issues/26-gpu-lines-priced-per-unit.md)
- The category dropdown still cuts off long names. [27-category-select-clips](business-case/issues/27-category-select-clips.md)
- The source note box still cuts off text. [28-source-note-input-clips](business-case/issues/28-source-note-input-clips.md)
- Price fields still have no thousands separators. [29-price-inputs-no-thousands-separators](business-case/issues/29-price-inputs-no-thousands-separators.md)
- The floating back button can still cover business case rows. [30-back-pill-covers-business-case-rows](business-case/issues/30-back-pill-covers-business-case-rows.md)
- The start year box still shows "COD" as its hint. [31-start-year-placeholder-cod](business-case/issues/31-start-year-placeholder-cod.md)

### coord-tooling

- The check that changes only add things compares with the branch start, not also with the latest master. [06-additive-contract-test-also-compare-origin-master](coord-tooling/issues/06-additive-contract-test-also-compare-origin-master.md)
- A browser test that failed by chance on a label has no identifiable fix. (not confirmed) [07-ci-flake-browser-journey-lc03-label-race](coord-tooling/issues/07-ci-flake-browser-journey-lc03-label-race.md)
- The tool that lists open work still misses walkthrough issues. [09-frontier-misses-walkthrough-issues](coord-tooling/issues/09-frontier-misses-walkthrough-issues.md)
- Whether the scheduled full test run has since passed cannot be checked from here. (not confirmed) [10-scheduled-test-run-is-red](coord-tooling/issues/10-scheduled-test-run-is-red.md)
- One test still fails when run on its own. [12-order-dependent-test-symlinked-ledger](coord-tooling/issues/12-order-dependent-test-symlinked-ledger.md)

### coordination

- One tracker spec is still marked ready-for-agent although all its issues are finished. (partly done) [S-stale-status-pack-2](coordination/outsource/S-stale-status-pack-2.md)

### copies-carry-grid-study

- Restoring a snapshot does not bring back the grid study. [02-snapshots-leave-the-grid-study-out](copies-carry-grid-study/issues/02-snapshots-leave-the-grid-study-out.md)
- A run made with the guided solve reads out of date in a copy, with no message saying why. [04-a-run-on-the-guided-solve-is-out-of-date-in-a-copy](copies-carry-grid-study/issues/04-a-run-on-the-guided-solve-is-out-of-date-in-a-copy.md)
- A damaged grid run is left out of a copy without telling the user. [05-a-left-out-damaged-run-is-only-in-the-log](copies-carry-grid-study/issues/05-a-left-out-damaged-run-is-only-in-the-log.md)

### dc-template-coherence-2026-12-10

- The dips and restart section explains a data centre only when it has no process units; it gives no IT load figures and keeps process-plant words. (partly done) [22-dips-restart-it-load-words](dc-template-coherence-2026-12-10/issues/22-dips-restart-it-load-words.md)
- The backup requirements link is still drawn in the wrong link style. [23-backup-requirements-link-red](dc-template-coherence-2026-12-10/issues/23-backup-requirements-link-red.md)
- The island card still shows assumed values as words in brackets. [24-island-card-assumed-brackets](dc-template-coherence-2026-12-10/issues/24-island-card-assumed-brackets.md)
- The grid-forming margin on the island card is shown without a unit. [25-island-gfm-margin-unit](dc-template-coherence-2026-12-10/issues/25-island-gfm-margin-unit.md)
- Buses that the app's site layout placed close together still raise a "same spot" warning. [26-site-placed-buses-same-spot-warning](dc-template-coherence-2026-12-10/issues/26-site-placed-buses-same-spot-warning.md)
- The guided island card still cannot create the island settings or fix island problems. [27-guided-island-card-cannot-create-or-fix](dc-template-coherence-2026-12-10/issues/27-guided-island-card-cannot-create-or-fix.md)
- The rack breakdown cannot be changed after the project is created. [30-rack-breakdown-cannot-be-edited-after-creation](dc-template-coherence-2026-12-10/issues/30-rack-breakdown-cannot-be-edited-after-creation.md)

### dc-template-review-2026-11-24

- The assistant still says "CO2 cap" and engineering terms where the screen says "CO2 limit". [01b-front-chat-answer-in-panel-terms](dc-template-review-2026-11-24/issues/01b-front-chat-answer-in-panel-terms.md)
- Some review notes remain: an unsolved point can be refused with the wrong message, a point with no cost cannot be applied, and some tests are missing. (partly done) [01c-front-chat-review-followups](dc-template-review-2026-11-24/issues/01c-front-chat-review-followups.md)
- The data-request workbook can put a row on the wrong sheet because it matches parts of words. [15-data-request-sheet-of-substring-match](dc-template-review-2026-11-24/issues/15-data-request-sheet-of-substring-match.md)
- Part of the control-strategy tests was never proven, and the list of known settings gaps is still full. [17-control-strategy-mutants-and-known-gaps-ceiling](dc-template-review-2026-11-24/issues/17-control-strategy-mutants-and-known-gaps-ceiling.md)
- The strategy now reads out of date after a grid-code change, but no test proves it end to end. (partly done) [18-control-strategy-stale-after-grid-code-put](dc-template-review-2026-11-24/issues/18-control-strategy-stale-after-grid-code-put.md)
- A small code-tidiness remark from a review is not recorded, so it cannot be checked. (not confirmed) [19-whole-nit-on-2474](dc-template-review-2026-11-24/issues/19-whole-nit-on-2474.md)
- The cooling plant's results are still shown under its inputs, not on a Results tab. [20-cooling-plant-results-to-results-tab](dc-template-review-2026-11-24/issues/20-cooling-plant-results-to-results-tab.md)
- After editing only the cooling plant, the screen says to run the study instead of "Out of date". [21-cooling-plant-edit-reads-out-of-date](dc-template-review-2026-11-24/issues/21-cooling-plant-edit-reads-out-of-date.md)
- Both applies now take the same lock, but no test runs the two against each other. (partly done) [22-gfm-settings-apply-outside-campus-lock](dc-template-review-2026-11-24/issues/22-gfm-settings-apply-outside-campus-lock.md)
- Saving island settings can wait with no time limit while the same project reruns a short-circuit study. [23-sidecar-lock-unbounded-across-rerun](dc-template-review-2026-11-24/issues/23-sidecar-lock-unbounded-across-rerun.md)
- At narrow widths a colour swatch in the site legend can wrap away from its label. [25-site-legend-swatch-wraps-from-its-band](dc-template-review-2026-11-24/issues/25-site-legend-swatch-wraps-from-its-band.md)
- The Expert list of assumptions behind the control screen still reads as chains of brackets. [26-assumed-ledger-bracket-chain](dc-template-review-2026-11-24/issues/26-assumed-ledger-bracket-chain.md)
- The equipment schedule has no way to show each deployment unit separately. [27-equipment-schedule-show-each-unit](dc-template-review-2026-11-24/issues/27-equipment-schedule-show-each-unit.md)
- After a campus layout edit the page says to run again, when the campus file must be drafted again. [28-campus-stale-line-names-its-cause](dc-template-review-2026-11-24/issues/28-campus-stale-line-names-its-cause.md)
- The Guided and Expert screenshots of a non-data-centre legend were not found. (partly done) [24-shared-load-labelled-data-hall](dc-template-review-2026-11-24/issues/24-shared-load-labelled-data-hall.md)

### edit-keeps-the-assets-place

- Editing a global limit moves it to the end of the list and marks results as not current even if nothing changed. [01-a-global-constraint-still-moves-to-the-end](edit-keeps-the-assets-place/issues/01-a-global-constraint-still-moves-to-the-end.md)

### excel-input-workbook

- Some refusal messages still show the raw value in code style and an internal field name in front. [09-form-error-wording-followups](excel-input-workbook/issues/09-form-error-wording-followups.md)

### experience-2026-12-22

- The Guided side bar still shows Quick actions instead of the ten sections as a rail. [02-guided-section-rail](experience-2026-12-22/issues/02-guided-section-rail.md)
- Results still stacks a title, subtitle, status pill and a second group header. [03-one-results-header](experience-2026-12-22/issues/03-one-results-header.md)
- Charts still do not give each energy carrier one fixed colour. [04-one-colour-per-carrier](experience-2026-12-22/issues/04-one-colour-per-carrier.md)
- Some screens count a finished study as a run, but the canvas and the snapshot picker still say to run a simulation. (partly done) [05-study-counts-as-a-run](experience-2026-12-22/issues/05-study-counts-as-a-run.md)
- While results load the page can be blank or say not run yet. [06-loading-says-loading](experience-2026-12-22/issues/06-loading-says-loading.md)
- The summary figures come first, but each disclosure is still its own red-bordered box with no single How to read these figures group. (partly done) [07-report-opens-with-figures](experience-2026-12-22/issues/07-report-opens-with-figures.md)
- Home cards show bus and time-step counts and the creation date, not where the project stands. [08-home-cards-say-where-it-stands](experience-2026-12-22/issues/08-home-cards-say-where-it-stands.md)
- The header uses the project name, but exported network files are still called network. whatever the project. (partly done) [09-project-name-everywhere](experience-2026-12-22/issues/09-project-name-everywhere.md)
- The Start card does not first show this site's name, place and type, and still offers every template tile. [10-start-shows-this-site](experience-2026-12-22/issues/10-start-shows-this-site.md)
- Some charts still repeat the unit on every tick instead of titling the axis. [11-chart-axis-titles](experience-2026-12-22/issues/11-chart-axis-titles.md)
- The commercial tabs still repeat the same material in three places; no new layout has been decided. [12-commercial-tab-depth](experience-2026-12-22/issues/12-commercial-tab-depth.md)

### expert-catalogue

- The field-label check exists; the typed range-flag row, the untested name variants and the database search are still loose ends. (partly done) [12-exp-cat-01-follow-ups](expert-catalogue/issues/12-exp-cat-01-follow-ups.md)
- The canvas follow-ups are still waiting, for example new types get generic 3D shapes and lines and buses carry no warning marks. [14-exp-cat-04-follow-ups](expert-catalogue/issues/14-exp-cat-04-follow-ups.md)
- A dropped transformer preset label is still not reported, and the bulk test for an old unknown line type is missing (the possible raw error was not run). [15-exp-cat-10-follow-ups](expert-catalogue/issues/15-exp-cat-10-follow-ups.md)

### gap-review-2026-11-21

- Six pairs of issue files still share a number. [dup-numbers](gap-review-2026-11-21/issues/dup-numbers.md)

### golden-cache-isolation

- The test cache of solved networks only guards one kind of in-place edit (test reliability only). [01-guard-all-in-place-edits](golden-cache-isolation/issues/01-guard-all-in-place-edits.md)

### guided-results

- The specialist table still uses jargon such as IBR share. [09-specialist-packet-plain-words](guided-results/issues/09-specialist-packet-plain-words.md)
- The commercial tabs keep the awkward wording: not-run pill, rounded export amount, hyphen minus and unnamed export parties. [10-commercial-tabs-wording](guided-results/issues/10-commercial-tabs-wording.md)
- Chat cannot be asked for the cost per tonne of ammonia. [20-chat-reads-ammonia-cost](guided-results/issues/20-chat-reads-ammonia-cost.md)
- Two product sections can both be headed ore, and process units show as internal ids like Haber bosch. [21-products-section-and-unit-names](guided-results/issues/21-products-section-and-unit-names.md)
- The note is unclear whether it reports a bug or asks for a feature; the headline strip has no ammonia card and only ammonia gets a cost per tonne. (not confirmed) [22-ammonia-card-on-headline-strip-and-eur-per-t](guided-results/issues/22-ammonia-card-on-headline-strip-and-eur-per-t.md)
- The requested end-to-end test (solve at a non-default discount rate and show the figure differs from the default-settings figure) is not written as described. (partly done) [19-lcoh-route-run-cfg-test](guided-results/issues/19-lcoh-route-run-cfg-test.md)

### harness

- None of the listed assistant tool-selection fixes and guard tests has landed. [Q-tool-selection-pins](harness/outsource/Q-tool-selection-pins.md)

### header-places

- Below about 1000 px the left-hand header buttons are not checked and can jump while the page loads. [01-left-controls-below-1000-px](header-places/issues/01-left-controls-below-1000-px.md)

### homer-parity

- The comparison and grid-extension figures exist, but there is no screen for the map of which system type wins. (partly done) [03-best-per-architecture-and-system-type-map](homer-parity/issues/03-best-per-architecture-and-system-type-map.md)
- A badly formed load-growth setting can still give an unclear error, or break the change preview when the stored value is already malformed. [04c-load-growth-malformed-input-follow-ups](homer-parity/issues/04c-load-growth-malformed-input-follow-ups.md)

### library-gap-implementation

- Tariff time bands can only start and end on whole hours. [10-minute-boundary-tariff-extension](library-gap-implementation/issues/10-minute-boundary-tariff-extension.md)
- No power-purchase or renewable price benchmarks were added; the work is parked because the source workbook could not be downloaded. [12-ppa-and-renewable-benchmarks](library-gap-implementation/issues/12-ppa-and-renewable-benchmarks.md)
- The field gap map and ammonia check landed, but the hydrogen/ammonia reference pilot still lacks a cleared data source and the mining and data-centre research is not done. (partly done) [15-sector-process-reference-pilots](library-gap-implementation/issues/15-sector-process-reference-pilots.md)
- The rapid load-control evidence study was never written; it needs a decision whether the adapter is still wanted. [16-rapid-load-control-evidence](library-gap-implementation/issues/16-rapid-load-control-evidence.md)
- The live-lookup audit page does not show or filter which channel a request came through. [22b-live-lookup-audit-page-channel](library-gap-implementation/issues/22b-live-lookup-audit-page-channel.md)
- The assistant's topic keywords miss the hyphenated spelling ENTSO-E. [22c-entsoe-day-ahead-prices-hyphen-keyword](library-gap-implementation/issues/22c-entsoe-day-ahead-prices-hyphen-keyword.md)
- Three tests for the market-price switch and audit are still missing. [22d-market-prices-egress-test-gaps](library-gap-implementation/issues/22d-market-prices-egress-test-gaps.md)

### live-copilot

- The plausibility screen reads only the live network, not the saved run shown in Results, and this is not documented. [20c-plausibility-reads-the-results-run](live-copilot/issues/20c-plausibility-reads-the-results-run.md)
- A few of the reasons a check can give for 'could not check this' have no test of their own. (partly done) [K-results-plausibility](live-copilot/outsource/K-results-plausibility.md)

### live-voice

- The voice service adapters are built against stand-ins, but the paid live trial, the audio worker and the browser connection are still to do. (partly done) [01-transport](live-voice/issues/01-transport.md)
- Parts of the continuous voice screen exist, but there is no shipped audio link, no mute control and no real-device test. (partly done) [03-conversation-ui](live-voice/issues/03-conversation-ui.md)
- Spending limits for voice sessions exist, but response-time measurements and the live cost and reconnect checks are not done. (partly done) [04-budgets-resume](live-voice/issues/04-budgets-resume.md)
- The end-to-end release checks for voice conversation have not been run and no evidence is recorded. [05-workflow-validation](live-voice/issues/05-workflow-validation.md)
- Chat experiments now cover network and one commercial sensitivity step, reliability stays refused by owner choice, but the GridSpine kind is still not supported. (partly done) [10-cross-domain-experiments](live-voice/issues/10-cross-domain-experiments.md)
- Heavy use by many chat sessions can still push out another session's progress records, and ending a session does not free them. [23-progress-cursor-tables-shared-and-not-released](live-voice/issues/23-progress-cursor-tables-shared-and-not-released.md)
- Three small startup clean-ups remain: a misplaced code marker, one damaged conversation file can stop the voice-session clean-up, and a quick restart leaves a voice session unsettled. [26-startup-follow-ups](live-voice/issues/26-startup-follow-ups.md)

### money-notation

- The cost-reference apply window still writes EUR instead of the euro sign used elsewhere. [01-cost-reference-drawer-in-euro-symbol](money-notation/issues/01-cost-reference-drawer-in-euro-symbol.md)

### offgrid-running-diesels

- The island summary tables still show internal code names in their first column. [03-names-in-the-summary-tables](offgrid-running-diesels/issues/03-names-in-the-summary-tables.md)

### outage-record-values

- The outage-data record still calls the zero rate a mismatch without naming the switch that causes it, and counts an unused repair time as used. [02-reason-names-the-availability-switch](outage-record-values/issues/02-reason-names-the-availability-switch.md)

### performance-2026-12-22

- Tests are now split by measured time, but the required check over 10 runs that the slowest group is within 15 percent is not recorded. (partly done) [01-pack-shards-by-duration](performance-2026-12-22/issues/01-pack-shards-by-duration.md)
- The trial of four test workers for the backend test groups has not been run or recorded. [13-four-test-workers-per-shard](performance-2026-12-22/issues/13-four-test-workers-per-shard.md)
- The 3D models, fonts and sign-in picture still keep the same file names across updates. [14-hash-the-remaining-static-files](performance-2026-12-22/issues/14-hash-the-remaining-static-files.md)

### project-io

- A copy of a project still leaves out any inner folder named 'run', and the screen does not say where the copy takes its dispatch from. (partly done) [16-fork-copy-walk-and-dispatch-source-follow-ups](project-io/issues/16-fork-copy-walk-and-dispatch-source-follow-ups.md)
- Many log messages still put names in straight quotes. [21-applog-lines-keep-repr-quotes](project-io/issues/21-applog-lines-keep-repr-quotes.md)

### project-viewer-role

- The viewer-role browser check is not run automatically. [11-viewer-smoke-script-not-in-ci](project-viewer-role/issues/11-viewer-smoke-script-not-in-ci.md)

### project-workflow

- Creating a project does not ask for the planning years. [20-planning-years-on-create](project-workflow/issues/20-planning-years-on-create.md)
- Investment case and island checks still cannot be started from the run step. [21-investment-case-and-island-checks-in-the-run](project-workflow/issues/21-investment-case-and-island-checks-in-the-run.md)
- Users cannot add their own charts. [22-user-added-charts](project-workflow/issues/22-user-added-charts.md)
- The results header has no 'Explain these results' button. [23-explain-these-results-button](project-workflow/issues/23-explain-these-results-button.md)
- The server can compare a base with its cases in one read, but the screen still compares only two. (partly done) [24-compare-base-with-eight-cases](project-workflow/issues/24-compare-base-with-eight-cases.md)
- There is no way to add a shunt in the app. [25-add-a-shunt-in-the-app](project-workflow/issues/25-add-a-shunt-in-the-app.md)
- Opening a sensitivity case shows no banner or way back to the base. [S5-sensitivity-case-banner](project-workflow/issues/S5-sensitivity-case-banner.md)
- Most audit findings are fixed; adding lines and transformers is still not offered in the network section, and network items stay listed under Assets. (partly done) [UX-flow-expert-audit](project-workflow/issues/UX-flow-expert-audit.md)
- None of the five wording fixes has been made. [P-ui-wording-pack-2](project-workflow/outsource/P-ui-wording-pack-2.md)
- The decision-study report has neither the template-assumptions appendix nor the 'no template ledger' line the parent issue asks for. (partly done) [L-report-template-ledger](project-workflow/outsource/L-report-template-ledger.md)
- The decision-study report has no "no template ledger" line. (partly done) [E1-report-template-ledger](project-workflow/issues/E1-report-template-ledger.md) — same finding as [L-report-template-ledger](project-workflow/outsource/L-report-template-ledger.md)

### provenance-graph

- No test with a meaningful billing or value-flow case checks that they use the backup settings from the solve. [18-billing-value-flows-backup-spec-case](provenance-graph/issues/18-billing-value-flows-backup-spec-case.md)

### renewable-profiles

- The assistant's new profile behaviour is in place, but its planned scripted journeys (OJ-47 to OJ-54) are missing. (partly done) [08-chat-default-first-and-calibration](renewable-profiles/issues/08-chat-default-first-and-calibration.md)
- A generator with no weather profile does not prompt an offer to generate default ones. [10-guided-offer](renewable-profiles/issues/10-guided-offer.md)
- Screenshots and release notes exist, but the glossary terms and a record of the live trial are missing. (partly done) [11-qa-and-evidence](renewable-profiles/issues/11-qa-and-evidence.md)
- The profile Tune dialog and compare view never show the warnings the server sends back (such as an assumed time basis), neither in the compare nor after Apply. (partly done) [G-b-profile-tuning-frontend](renewable-profiles/outsource/G-b-profile-tuning-frontend.md)

### retro-frag-1

- The new per-file registry loaders work, but the existing entries have not been moved into them. (partly done) [01-registry-fragment-loaders](retro-frag-1/issues/01-registry-fragment-loaders.md)

### run-progress

- Grid and campus runs show only 'Solving' or 'Running', with no stage progress or time left. [07-per-stage-progress-and-eta](run-progress/issues/07-per-stage-progress-and-eta.md)

### server-busy

- A sign-in check failure still tells the user to start Postgres. [01-sign-in-check-wording](server-busy/issues/01-sign-in-check-wording.md)
- If the project list fails to load, the home page says there are no saved projects. [02-project-list-could-not-be-loaded](server-busy/issues/02-project-list-could-not-be-loaded.md)

### site-commercial-ux

- Saving to the library and 'Update available' work; live lookup lists only test hosts, PPA lookup is unbuilt, and the assistant cannot list updates. (partly done) [05-library-scope-and-live-lookup](site-commercial-ux/issues/05-library-scope-and-live-lookup.md)
- Fetched price values show no currency. [05b-live-values-show-no-currency](site-commercial-ux/issues/05b-live-values-show-no-currency.md)
- When a lookup budget is used up, the message does not say which budget. [05c-budget-refusal-does-not-name-the-budget](site-commercial-ux/issues/05c-budget-refusal-does-not-name-the-budget.md)
- Price fetch, PPA defaults and market packs are built; the one live check against ENTSO-E is left and needs the owner's token. (partly done) [06-market-data-and-ppa-defaults](site-commercial-ux/issues/06-market-data-and-ppa-defaults.md)
- The six commercial tabs can still wrap onto a second line. [09-expert-commercial-tab-row-wraps](site-commercial-ux/issues/09-expert-commercial-tab-row-wraps.md)
- The two rate labels are still kept outside the parameter catalogue. [10-rate-labels-in-catalogue](site-commercial-ux/issues/10-rate-labels-in-catalogue.md)
- The floating Back button can still cover the 'Continue anyway' link. [11-back-pill-covers-continue](site-commercial-ux/issues/11-back-pill-covers-continue.md)
- Participants now show by name, but money has no currency and the finance date fields still name assets by id. (partly done) [12-participants-result-words](site-commercial-ux/issues/12-participants-result-words.md)
- Switching the commercial group off and on again stops the project following the template's preset. [13-commercial-group-toggle-stores-project-source](site-commercial-ux/issues/13-commercial-group-toggle-stores-project-source.md)
- An organisation cannot add its own lookup hosts (a later feature). [18-org-added-allowlist-hosts](site-commercial-ux/issues/18-org-added-allowlist-hosts.md)

### site-scene-generation

- The Blender worker and the server side of the return are built, but there is no screen to review and apply what comes back. (partly done) [06-blender-worker-and-refinement](site-scene-generation/issues/06-blender-worker-and-refinement.md)
- Layout import is built; reconstruction from photos is not. (partly done) [07-layout-and-photo-proposals](site-scene-generation/issues/07-layout-and-photo-proposals.md)
- The guided 3D-site help is built; several acceptance checks are only partly proven and the trial with a real AI provider is not done. (partly done) [08-ai-guided-project-flow](site-scene-generation/issues/08-ai-guided-project-flow.md)
- In a read-only chat, declining a 3D site change leaves its preview open until it expires. [14-read-only-chat-rule-fails-the-preview-cancel](site-scene-generation/issues/14-read-only-chat-rule-fails-the-preview-cancel.md)
- After a declined 3D site change the assistant is not told what happened to the preview. [15-deny-returns-the-generic-confirmation-denied](site-scene-generation/issues/15-deny-returns-the-generic-confirmation-denied.md)

### staged-goal

- The pass check still adds unserved energy over all stages instead of testing each stage; no wrong answer today because the solve itself holds each stage's limit. [01-unserved-energy-checked-on-the-sum](staged-goal/issues/01-unserved-energy-checked-on-the-sum.md)

### study-cost-lcoe

- Two helper calculations still read the period weights after the solve restored them; the headline cost is replaced correctly, but a reconciliation figure can be off for a staged project solved with multi-investment off. [01-weights-read-after-the-solve](study-cost-lcoe/issues/01-weights-read-after-the-solve.md)

### study-harness

- Changing a template's growth placeholders or the last lost-load result does not mark a stored investment case as out of date. [64-ic-inputs-outside-the-assumptions-hash](study-harness/issues/64-ic-inputs-outside-the-assumptions-hash.md)
- There is still no button or route that reverts the changes a run made. [65-revert-the-runs-changes-has-no-control](study-harness/issues/65-revert-the-runs-changes-has-no-control.md)
- When an assistant's queued solve fails, the open project still looks idle; only the job list says it failed. [67-failed-captured-solve-leaves-the-open-project-idle](study-harness/issues/67-failed-captured-solve-leaves-the-open-project-idle.md)
- An ordinary queued solve saves the settings but not the market-pack record, which is lost if the project is reloaded before the next save. [69-ordinary-queued-solve-leaves-the-pack-pin-in-memory](study-harness/issues/69-ordinary-queued-solve-leaves-the-pack-pin-in-memory.md)
- Most rules shown as not evaluated still give no plain reason. [70-plain-reasons-for-rules-not-evaluated](study-harness/issues/70-plain-reasons-for-rules-not-evaluated.md)

### template-outage-data

- A data centre created for other planning years still loses the rows that give the source of its grid-supply figures and the battery-role note. [03-grid-supply-rows-missing-on-entered-years](template-outage-data/issues/03-grid-supply-rows-missing-on-entered-years.md)

### theme-light

- Try again, Open settings and Start new chat in the chat error box are still pale pink and hard to read in light mode. [03-chat-error-banner-links](theme-light/issues/03-chat-error-banner-links.md)

### ui-cohesion

- The FMEA table still shows internal component names such as genset_new. [03-fmea-tab-shows-raw-component-names](ui-cohesion/issues/03-fmea-tab-shows-raw-component-names.md)
- Critical hours now have words, but a dash is still used instead of the dot and an empty Short circuit table still shows only headings. (partly done) [04-electrical-design-raw-keys-and-empty-table](ui-cohesion/issues/04-electrical-design-raw-keys-and-empty-table.md)
- The red button in confirm dialogs still has too little contrast. [05-confirm-dialog-danger-button-contrast](ui-cohesion/issues/05-confirm-dialog-danger-button-contrast.md)

### Walkthrough control-strategy-2026-11-17

- There is no control on screen to pick a preset for the project's island controls. [15-no-project-control-preset-picker](walkthroughs/control-strategy-2026-11-17/issues/15-no-project-control-preset-picker.md)

### Walkthrough dc-grid-readiness-2026-11-17

- A fault level the user measured is still labelled as assumed. [08-measured-fault-level-labelled-assumed](walkthroughs/dc-grid-readiness-2026-11-17/issues/08-measured-fault-level-labelled-assumed.md)

### Walkthrough e2e-2026-12-09

- 'Answer not checked' still appears under each ordinary chat answer. [03-answer-not-checked-noise](walkthroughs/e2e-2026-12-09/chat/issues/03-answer-not-checked-noise.md)
- Your messages and the assistant's are still hard to tell apart. [04-roles-hard-to-tell-apart](walkthroughs/e2e-2026-12-09/chat/issues/04-roles-hard-to-tell-apart.md)
- Without a key, the companion still pops an error message and offers two setup buttons. [05-companion-nokey-toast](walkthroughs/e2e-2026-12-09/chat/issues/05-companion-nokey-toast.md)
- The 'Latest' button still sits on top of chat text. [06-latest-button-overlaps-text](walkthroughs/e2e-2026-12-09/chat/issues/06-latest-button-overlaps-text.md)
- The empty Activity panel still uses technical jargon. [07-activity-empty-jargon](walkthroughs/e2e-2026-12-09/chat/issues/07-activity-empty-jargon.md)
- The chat error banner can still show an internal error code as its title. [08-error-banner-raw-kind](walkthroughs/e2e-2026-12-09/chat/issues/08-error-banner-raw-kind.md)
- The chat has still not been walked with a real model. [09-no-api-key-coverage](walkthroughs/e2e-2026-12-09/chat/issues/09-no-api-key-coverage.md)
- The button still says 'Run the investment case' after a report exists. [03-run-the-investment-case-button-keeps-its-first-ru](walkthroughs/e2e-2026-12-09/dc/issues/03-run-the-investment-case-button-keeps-its-first-ru.md)
- A card still says checked figures are off and only an administrator can turn them on. [04-lcoe-card-says-checked-figures-are-off-on-this-ins](walkthroughs/e2e-2026-12-09/dc/issues/04-lcoe-card-says-checked-figures-are-off-on-this-ins.md)
- Nothing explains why the load card's peak is 40.51 MW and not the IT load entered. [05-loads-card-shows-it-load-peak-40-51-mw-after-the-f](walkthroughs/e2e-2026-12-09/dc/issues/05-loads-card-shows-it-load-peak-40-51-mw-after-the-f.md)
- A project just created from a template still says it has unsaved changes. [06-a-project-just-created-from-the-template-says-unsa](walkthroughs/e2e-2026-12-09/dc/issues/06-a-project-just-created-from-the-template-says-unsa.md)
- A grid-code setting now exists, but the site's location still neither suggests a grid code nor flags a mismatch. (partly done) [07-grid-code-screening-reads-eu-rfg-dcc-continental-e](walkthroughs/e2e-2026-12-09/dc/issues/07-grid-code-screening-reads-eu-rfg-dcc-continental-e.md)
- Pressing Escape still closes the setup form and discards what was typed, without asking. [10-escape-closes-the-dc-setup-form-and-drops-everythi](walkthroughs/e2e-2026-12-09/dc/issues/10-escape-closes-the-dc-setup-form-and-drops-everythi.md)
- Cannot tell without running the app whether the assistant panel still takes too much width. (not confirmed) [11-assistant-dock-takes-about-40-of-the-width-with-no](walkthroughs/e2e-2026-12-09/dc/issues/11-assistant-dock-takes-about-40-of-the-width-with-no.md)
- Some tables still show internal ids and field names. [15-raw-ids-and-field-names-appear-in-user-tables](walkthroughs/e2e-2026-12-09/dc/issues/15-raw-ids-and-field-names-appear-in-user-tables.md)
- A backup assessment caveat is still written in engine jargon. [16-assess-caveats-are-engine-jargon](walkthroughs/e2e-2026-12-09/dc/issues/16-assess-caveats-are-engine-jargon.md)
- Battery wear is now counted in sizing, but the sensitivity chart still does not say the plant is re-sized at each step. (partly done) [06-capex-high-step-raises-npv](walkthroughs/e2e-2026-12-09/finance-2/issues/06-capex-high-step-raises-npv.md) — same finding as [01-battery-sized-on-25-year-cells-the-case-replaces-every-6](walkthroughs/e2e-2026-12-22/ipp-finance/issues/01-battery-sized-on-25-year-cells-the-case-replaces-every-6.md)
- The results workbook still shows internal names, very long numbers and 'not_established', and lacks equity IRR and NPV. [08-workbook-summary-raw-keys](walkthroughs/e2e-2026-12-09/finance-2/issues/08-workbook-summary-raw-keys.md)
- The raw cost line is now labelled, but the Word report still lacks the power-contract price, storage cost, equity NPV, sensitivities and summary figures. (partly done) [09-docx-investment-section-is-thin](walkthroughs/e2e-2026-12-09/finance-2/issues/09-docx-investment-section-is-thin.md)
- Caveats still repeat, and an IRR flagged as not unique has no mark on its headline row; skipped chips explain why only on hover. [10-investment-case-caveats-repeat-and-skip](walkthroughs/e2e-2026-12-09/finance-2/issues/10-investment-case-caveats-repeat-and-skip.md)
- The sensitivities text still says the runs take minutes each. [11-sensitivities-text-says-minutes-each](walkthroughs/e2e-2026-12-09/finance-2/issues/11-sensitivities-text-says-minutes-each.md)
- The power-contract price solve still accepts inputs the case cannot use, such as no contract chosen. [12-ppa-solve-inputs-accept-what-the-case-cannot-use](walkthroughs/e2e-2026-12-09/finance-2/issues/12-ppa-solve-inputs-accept-what-the-case-cannot-use.md)
- The side bar words unsaved changes differently from the status bar. [14-unsaved-wording-differs-from-status-bar](walkthroughs/e2e-2026-12-09/finance-2/issues/14-unsaved-wording-differs-from-status-bar.md)
- Participant names now read as words, but the status chips still use engine words such as 'ok', 'skipped' and 'Template: custom'. (partly done) [06-participants-raw-ids](walkthroughs/e2e-2026-12-09/finance/issues/06-participants-raw-ids.md)
- The run button keeps its first-run wording. [08-run-again-button](walkthroughs/e2e-2026-12-09/finance/issues/08-run-again-button.md) — same finding as [03-run-the-investment-case-button-keeps-its-first-ru](walkthroughs/e2e-2026-12-09/dc/issues/03-run-the-investment-case-button-keeps-its-first-ru.md)
- The business-case lines table is still wider than the panel and needs sideways scrolling. [13-business-case-table-clipped](walkthroughs/e2e-2026-12-09/finance/issues/13-business-case-table-clipped.md)
- The report still says the minimum debt cover ratio is 'not established' when there is no debt. [15-report-chapter-dscr-no-debt](walkthroughs/e2e-2026-12-09/finance/issues/15-report-chapter-dscr-no-debt.md)
- After a solve, the grid plan card still shows the earlier refusal. [03-grid-plan-card-stale-after-solve](walkthroughs/e2e-2026-12-09/grid/issues/03-grid-plan-card-stale-after-solve.md)
- The chat assistant still cannot change the grid-code setting. [04c-grid-code-setting-in-chat](walkthroughs/e2e-2026-12-09/grid/issues/04c-grid-code-setting-in-chat.md)
- The grid code now travels with copies and scenarios, but saved snapshots still do not carry it. (partly done) [04d-grid-code-setting-travels-with-copies](walkthroughs/e2e-2026-12-09/grid/issues/04d-grid-code-setting-travels-with-copies.md)
- The unsized case is fixed, but for other causes the same grid-strength message still appears twice. (partly done) [07-grid-strength-message-twice](walkthroughs/e2e-2026-12-09/grid/issues/07-grid-strength-message-twice.md)
- An imported file can still be given its title comment (a whole sentence) as the project name. [08-import-default-name-is-file-comment](walkthroughs/e2e-2026-12-09/grid/issues/08-import-default-name-is-file-comment.md)
- The list of assumed values after import still repeats one long sentence per line item. [09-import-assumed-list-repeats](walkthroughs/e2e-2026-12-09/grid/issues/09-import-assumed-list-repeats.md)
- In Guided mode an imported grid still opens on the hub design page and its tour. [10-imported-network-lands-in-hub-tour](walkthroughs/e2e-2026-12-09/grid/issues/10-imported-network-lands-in-hub-tour.md)
- The bottom bar can show an "LP objective" figure before the user has solved anything. [12-status-bar-lp-objective-before-solve](walkthroughs/e2e-2026-12-09/grid/issues/12-status-bar-lp-objective-before-solve.md)
- After a server restart, saving can still be refused with "load the project first" and the page does not reload it (read in code, not reproduced). [13-resume-after-restart-refuses-save](walkthroughs/e2e-2026-12-09/grid/issues/13-resume-after-restart-refuses-save.md)
- The grid-code notes still use internal abbreviations and code ids. [14-grid-code-notes-wording](walkthroughs/e2e-2026-12-09/grid/issues/14-grid-code-notes-wording.md)
- Setting the site location lands on a time-range panel that does not say coordinates are enough. [01-site-location-lands-on-snapshot-panel](walkthroughs/e2e-2026-12-09/h2/issues/01-site-location-lands-on-snapshot-panel.md)
- The hydrogen example start note still shows the engine term "fmea top". [02-fmea-jargon-in-start-note](walkthroughs/e2e-2026-12-09/h2/issues/02-fmea-jargon-in-start-note.md)
- A hydrogen hub with no reliability verdict is still described with "reliability study" wording. [03-reliability-wording-on-no-verdict-hub](walkthroughs/e2e-2026-12-09/h2/issues/03-reliability-wording-on-no-verdict-hub.md)
- The reason there is no verdict still sits below the list of assumptions. [04-no-verdict-reason-below-assumptions](walkthroughs/e2e-2026-12-09/h2/issues/04-no-verdict-reason-below-assumptions.md)
- Where a cost figure is switched off, the app still does not say which setting turns it on. [09-lcoe-unavailable-no-way-to-enable](walkthroughs/e2e-2026-12-09/h2/issues/09-lcoe-unavailable-no-way-to-enable.md)
- Most names now read in plain words, but the assumption rows still list internal ids such as electrolyser_new_2030. (partly done) [12-raw-ids-in-guided-sections](walkthroughs/e2e-2026-12-09/h2/issues/12-raw-ids-in-guided-sections.md)
- Ready-made examples still start "Not ready to run" for lack of a site location, and the start card does not say so. [04-template-starts-blocked](walkthroughs/e2e-2026-12-09/microgrid/issues/04-template-starts-blocked.md)
- Autosave is still on by default only in Guided mode. [06-autosave-differs-by-mode](walkthroughs/e2e-2026-12-09/microgrid/issues/06-autosave-differs-by-mode.md)
- The grid-code section is now hidden where not in force, but data-centre UPS comparisons still show on an island project. (partly done) [07-island-grid-study-noise](walkthroughs/e2e-2026-12-09/microgrid/issues/07-island-grid-study-noise.md)
- The header button "Run study" still does not say it means the reliability study. [08-run-study-header-ambiguous](walkthroughs/e2e-2026-12-09/microgrid/issues/08-run-study-header-ambiguous.md)
- Guided still says only "The optimisation failed." with no reason or link. [02-optimisation-failed-shows-no-reason](walkthroughs/e2e-2026-12-09/process/issues/02-optimisation-failed-shows-no-reason.md)
- The warning now says grid charging can be intended, but the untouched example still opens with it. (partly done) [05-ipp-template-ships-with-arbitrage-warning](walkthroughs/e2e-2026-12-09/process/issues/05-ipp-template-ships-with-arbitrage-warning.md)
- The process unit form still shows efficiency as a percentage (e.g. 6,250 %), "Port 2 efficiency" and the code "dol"; only hover help explains. [07-process-unit-form-jargon](walkthroughs/e2e-2026-12-09/process/issues/07-process-unit-form-jargon.md)
- The Production block still heads each product with its internal id and lists in-between materials like final products. [08-process-products-listed-per-bus-with-raw-ids](walkthroughs/e2e-2026-12-09/process/issues/08-process-products-listed-per-bus-with-raw-ids.md)
- Ammonia results still use reliability-study wording. [09-non-reliability-wording-on-ammonia-results](walkthroughs/e2e-2026-12-09/process/issues/09-non-reliability-wording-on-ammonia-results.md) — same finding as [03-reliability-wording-on-no-verdict-hub](walkthroughs/e2e-2026-12-09/h2/issues/03-reliability-wording-on-no-verdict-hub.md)
- The eight example cases shipped with the renewables-producer example still cannot be created from the app. [10-ipp-example-cases-have-no-entry-point](walkthroughs/e2e-2026-12-09/process/issues/10-ipp-example-cases-have-no-entry-point.md)
- Some Guided sections of the process examples still show internal ids. (partly done) [11-process-templates-raw-ids-in-guided](walkthroughs/e2e-2026-12-09/process/issues/11-process-templates-raw-ids-in-guided.md) — same finding as [12-raw-ids-in-guided-sections](walkthroughs/e2e-2026-12-09/h2/issues/12-raw-ids-in-guided-sections.md)
- Two other messages still say the battery value is overstated or question the tariff. [12-arbitrage-wording-elsewhere-still-says-overstated](walkthroughs/e2e-2026-12-09/process/issues/12-arbitrage-wording-elsewhere-still-says-overstated.md)
- Three classic examples are now built on demand, but Belgium is still listed as available in a developer checkout where it is not built. (partly done) [03-classic-templates-missing-in-dev](walkthroughs/e2e-2026-12-09/project/issues/03-classic-templates-missing-in-dev.md)
- Imports still land on the hub design page. [04-import-lands-in-hub-design](walkthroughs/e2e-2026-12-09/project/issues/04-import-lands-in-hub-design.md) — same finding as [10-imported-network-lands-in-hub-tour](walkthroughs/e2e-2026-12-09/grid/issues/10-imported-network-lands-in-hub-tour.md)
- The Guided tour still starts for a read-only viewer. [06-tour-runs-for-viewer](walkthroughs/e2e-2026-12-09/project/issues/06-tour-runs-for-viewer.md)
- Import name and repeated assumption lines unchanged (also grid/issues/09). [08-psse-name-and-assumed-list](walkthroughs/e2e-2026-12-09/project/issues/08-psse-name-and-assumed-list.md) — same finding as [08-import-default-name-is-file-comment](walkthroughs/e2e-2026-12-09/grid/issues/08-import-default-name-is-file-comment.md)
- Client reports still contain engine terms and semicolon-joined sentences. [21-report-text-semicolon-chains-and-engine-terms](walkthroughs/e2e-2026-12-09/reports/issues/21-report-text-semicolon-chains-and-engine-terms.md)
- The Guided results summary is still titled "Reliability results"; needs the owner's call. [02-guided-summary-is-titled-reliability-results](walkthroughs/e2e-2026-12-09/results/issues/02-guided-summary-is-titled-reliability-results.md)
- The unavailable result tiles still tell the admin to ask an administrator and name no setting. [03-unavailable-tiles-give-an-admin-no-way-to-turn-checked-figures-on](walkthroughs/e2e-2026-12-09/results/issues/03-unavailable-tiles-give-an-admin-no-way-to-turn-checked-figures-on.md)
- The price tile still says 'System mean' although it is a plain average over connection points; only its hover text says so. [04-system-mean-price-is-the-plain-average-of-the-bus-means](walkthroughs/e2e-2026-12-09/results/issues/04-system-mean-price-is-the-plain-average-of-the-bus-means.md)
- Opening a project that does not exist still leaves the previous project on screen and offers a Retry that cannot work. [03-bad-project-keeps-old-project-editable](walkthroughs/e2e-2026-12-09/ux-general/issues/03-bad-project-keeps-old-project-editable.md)
- The new-project hint still joins two sentences with a long dash. [04-new-project-hint-em-dash](walkthroughs/e2e-2026-12-09/ux-general/issues/04-new-project-hint-em-dash.md)
- The guided tour box can still cover the step heading, and 'Every step works by hand' still appears both in the tour and in the banner behind it. [05-tour-popover-covers-step-heading](walkthroughs/e2e-2026-12-09/ux-general/issues/05-tour-popover-covers-step-heading.md)
- The canvas switch is still labelled 'Grp' and 'Each'. [06-canvas-layer-toggle-labels-cryptic](walkthroughs/e2e-2026-12-09/ux-general/issues/06-canvas-layer-toggle-labels-cryptic.md)
- The projects home page still has no light/dark switch. [07-projects-home-no-theme-or-mode-control](walkthroughs/e2e-2026-12-09/ux-general/issues/07-projects-home-no-theme-or-mode-control.md)
- The guided tour card is still drawn on top of the Ctrl+K search window. [09-tour-card-covers-command-palette](walkthroughs/e2e-2026-12-09/ux-general/issues/09-tour-card-covers-command-palette.md)
- Right after a Guided run Expert and Results agree, but after the project is reopened later (the held solve is not saved) the Expert canvas can again ask you to run a simulation while Results still shows the study. (partly done) [13-expert-results-state-after-guided-run](walkthroughs/e2e-2026-12-09/h2/issues/13-expert-results-state-after-guided-run.md)
- The screens now show the range per year, but the requested test that the range contains the estimate is missing, and the assistant's study report still quotes the range in whole-study hours without saying the unit. (partly done) [03-reliability-ci-in-horizon-hours-beside-per-year-headline](walkthroughs/e2e-2026-12-09/process/issues/03-reliability-ci-in-horizon-hours-beside-per-year-headline.md)

### Walkthrough e2e-2026-12-22

- When nothing sized is left to check, the two risk tables come back empty without saying why. [33-no-left-out-line-when-nothing-is-left-to-screen](walkthroughs/e2e-2026-12-22/dc-expert/issues/33-no-left-out-line-when-nothing-is-left-to-screen.md)
- The reliability summary says the study has no shortfall figure while its report is still loading. [36-ram-summary-says-no-figure-while-the-report-loads](walkthroughs/e2e-2026-12-22/dc-expert/issues/36-ram-summary-says-no-figure-while-the-report-loads.md)
- The planning panel does not refresh its record list after a run and shows the current settings, not those the run used. [21-planning-panel-small](walkthroughs/e2e-2026-12-22/grid/issues/21-planning-panel-small.md)
- The reserve margin counts a planned link for ever, past its assumed life. [36-reserve-margin-counts-a-planned-link-past-its-assumed-life](walkthroughs/e2e-2026-12-22/grid/issues/36-reserve-margin-counts-a-planned-link-past-its-assumed-life.md) — open PR #3455
- The report chapter of an investment case that could not be calculated does not give the reason. [16-report-chapter-of-a-refused-case-gives-no-reason](walkthroughs/e2e-2026-12-22/ipp-finance/issues/16-report-chapter-of-a-refused-case-gives-no-reason.md)
- Pressing Escape with the side drawer open closes the page behind it. [17-escape-closes-the-page-behind-the-drawer](walkthroughs/e2e-2026-12-22/ipp-finance/issues/17-escape-closes-the-page-behind-the-drawer.md)
- The Guided grid connection card shows only the import limit, not the export limit, and flags a missing critical load when there is no load. [18-guided-connection-shows-only-the-import-limit](walkthroughs/e2e-2026-12-22/ipp-finance/issues/18-guided-connection-shows-only-the-import-limit.md)
- The Expert summary shows two different total costs without saying clearly how they differ. [19-two-total-costs-on-the-expert-summary](walkthroughs/e2e-2026-12-22/ipp-finance/issues/19-two-total-costs-on-the-expert-summary.md)
- The card for replacing a price series does not show how the prices change, and the time-zone help text is wrong. [20-series-replacement-card-hides-a-price-change](walkthroughs/e2e-2026-12-22/ipp-finance/issues/20-series-replacement-card-hides-a-price-change.md)
- Saving solver settings without changing anything marks a fresh result out of date. [22-saving-unchanged-solver-settings](walkthroughs/e2e-2026-12-22/microgrid/issues/22-saving-unchanged-solver-settings.md)
- The results workbook can still credit a solve to an earlier or different kind of run. [03-workbook-names-an-earlier-run](walkthroughs/e2e-2026-12-22/shared/issues/03-workbook-names-an-earlier-run.md)
- After Stop, some confirmation cards stay up and can be approved although nothing runs. [05-stop-leaves-the-card-live](walkthroughs/e2e-2026-12-22/shared/issues/05-stop-leaves-the-card-live.md)
- New blank project is still refused while someone else holds the lock on the open shared project. [07-new-blank-project-refused-from-a-shared-project](walkthroughs/e2e-2026-12-22/shared/issues/07-new-blank-project-refused-from-a-shared-project.md)
- Renaming still accepts names that later steps refuse. [08-names-accepted-then-refused](walkthroughs/e2e-2026-12-22/shared/issues/08-names-accepted-then-refused.md)
- The chat's access view still does not tell a viewer that their changes will be refused. [09-access-view-hides-the-viewer-refusal](walkthroughs/e2e-2026-12-22/shared/issues/09-access-view-hides-the-viewer-refusal.md)
- An admin can still promote a memory item in a version they never saw. [10-org-memory-promoted-in-an-unseen-version](walkthroughs/e2e-2026-12-22/shared/issues/10-org-memory-promoted-in-an-unseen-version.md)
- A project with a damaged network file still opens with a bare server error, and template creation still writes that file directly. [11-damaged-network-file-answers-500](walkthroughs/e2e-2026-12-22/shared/issues/11-damaged-network-file-answers-500.md)
- Reloading the page with a card open can still block the chat for about five minutes. [14-reload-with-a-card-open-blocks-the-chat](walkthroughs/e2e-2026-12-22/shared/issues/14-reload-with-a-card-open-blocks-the-chat.md)
- The same yearly cost is still labelled in different ways. [18-yearly-cost-labelled-three-ways](walkthroughs/e2e-2026-12-22/shared/issues/18-yearly-cost-labelled-three-ways.md)
- The access view still says Expert edits need no card although a card appears. [19-access-view-says-no-card-for-expert-edits](walkthroughs/e2e-2026-12-22/shared/issues/19-access-view-says-no-card-for-expert-edits.md)
- The duplicate warning is fixed; raw Python errors in Guided chat, silent renaming in the new-project dialog and the pre-ticked reports crowding the message box remain. (partly done) [20-small-wording-and-layout](walkthroughs/e2e-2026-12-22/shared/issues/20-small-wording-and-layout.md)
- Two report reads can still answer from the open project under another project's name. [22-two-report-reads-answer-from-the-open-project](walkthroughs/e2e-2026-12-22/shared/issues/22-two-report-reads-answer-from-the-open-project.md)
- On an off-grid site the Expert campus electrical page still asks for the missing grid fault level. (partly done) [18-grid-wording-on-an-island](walkthroughs/e2e-2026-12-22/microgrid/issues/18-grid-wording-on-an-island.md)

### Walkthrough investment-business-case-2026-11-17

- Guided still has no billing site-connection form on its connection step; the run panel still sends the user to Expert or a drawer. [07-guided-no-billing-site-connection-control](walkthroughs/investment-business-case-2026-11-17/issues/07-guided-no-billing-site-connection-control.md)
- The tax table still shows raw internal values. [08-tax-layer-table-raw-values](walkthroughs/investment-business-case-2026-11-17/issues/08-tax-layer-table-raw-values.md)
- The same counterfactual warning is still worded twice. [10-counterfactual-flags-worded-twice](walkthroughs/investment-business-case-2026-11-17/issues/10-counterfactual-flags-worded-twice.md)

### Walkthrough templates-2026-11-20

- The connection step's button still reads 'Next: Goal', which is not a step name in the stepper, and skips sections 4 to 7. [01-next-goal-names-a-missing-step-and-skips-four](walkthroughs/templates-2026-11-20/issues/01-next-goal-names-a-missing-step-and-skips-four.md)
- Report disclosures still use engine words and can show a hydrogen note in a project without hydrogen. [02-report-disclosures-raw-engine-words](walkthroughs/templates-2026-11-20/issues/02-report-disclosures-raw-engine-words.md)
- The microgrid architecture comparison still only says it needs local mode. [05-microgrid-compare-architectures-needs-local-mode](walkthroughs/templates-2026-11-20/issues/05-microgrid-compare-architectures-needs-local-mode.md)
- The LCOE card and the headline name no needed input, and the Guided LCOE figure has no link. (partly done) [07-lcoe-card-says-solve-after-a-solve](walkthroughs/templates-2026-11-20/issues/07-lcoe-card-says-solve-after-a-solve.md)

### Walkthrough templates-2026-11-21

- The grid study still offers data-centre design choices on sites with no load. [04-grid-study-offers-data-center-intents-on-ipp](walkthroughs/templates-2026-11-21/issues/04-grid-study-offers-data-center-intents-on-ipp.md)
- A negative total system cost still does not say what it contains or how it differs from the developer's Net. [07-negative-system-cost-basis-unexplained](walkthroughs/templates-2026-11-21/issues/07-negative-system-cost-basis-unexplained.md)
- 'Checked figures are off' still names no setting or place to turn them on. [08-checked-figures-off-dead-end](walkthroughs/templates-2026-11-21/issues/08-checked-figures-off-dead-end.md)

### claude-lcoe-contract-settlement

- Where the cost per MWh is 'not established', data centres and microgrids are not pointed to 'Cost per MWh served' as the finance review asked. (partly done) [02-divide-by-the-added-energy](claude-lcoe-contract-settlement/issues/02-divide-by-the-added-energy.md)

### claude-real-rate-1

- The note that sizing works before tax appears only on the investment case screen, not beside the after-tax figures in the Hub design plant card, the written report or the spreadsheet. (partly done) [06-one-rate-before-and-after-tax](claude-real-rate-1/issues/06-one-rate-before-and-after-tax.md)

### island-dead-bus-start

- The requested test of a two-year campus whose first year is far below the list is missing. (partly done) [01-dead-bus-start-picks-up-the-last-years-load](island-dead-bus-start/issues/01-dead-bus-start-picks-up-the-last-years-load.md)
