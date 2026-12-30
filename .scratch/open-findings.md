<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Open findings

Checked against master `73d9cac8f` on 2026-12-30. So far this covers the six calculation folders; the other folders and the walkthroughs follow.

- Open Status lines checked: **181**
- Closed now as done: **21**
- Still open: **160** (A: **40**, B: **73**, C: **47**), of which 37 partly done and 2 not confirmed

A = a wrong result or a false pass that the app does not say. B = wrong or optimistic where the app says so beside the figure, or too dear or incomplete. C = wording and convenience.
Verdicts come from reading the code and pull requests; no tests were run.
The integrated design's full plan (more issues and `order.md`) is on the branch [claude/reliability-network-spec](https://github.com/MLHaoChang/pypsa-eur/tree/claude/reliability-network-spec/.scratch/integrated-design), not on master; this page covers only the files on master. Issue numbers repeat between folders and branches, so go by the full file name.
3 open items are counted above but not listed below.

## A: wrong result, or a false pass

### Most serious

- Reliability can read "goal met" when it is not: the Reliability tab leaves out the generating units on the grid side; the tab and both sizing loops also leave out the feeders of loads that must stay on (0.50 hours short a year shown, 44.45 by the energy hub study). Open PR #3470 covers the grid side. [e4-13-tab-monte-carlo-grid-never-fails](engine-check-2026-12-22/issues/e4-13-tab-monte-carlo-grid-never-fails.md) — open PR #3470

### Engine check

- A single unit whose size is not a whole number of MW is still rounded to 1 MW steps in the capacity table; finer steps apply only to plants of several units. (partly done) [e4-01-copt-one-megawatt-grid](engine-check-2026-12-22/issues/e4-01-copt-one-megawatt-grid.md) — open PR #3304
- Sampling can still report no shortfall when it takes two rare outages together; only single rare units are covered. (partly done) [e4-04-zero-shortfall-run-is-certified](engine-check-2026-12-22/issues/e4-04-zero-shortfall-run-is-certified.md) — open PR #3299
- Switched-off or parallel feeder links are now read, but the size of lines and transformers feeding critical load is still not checked. (partly done) [e4-23-single-feeds-that-no-study-counts](engine-check-2026-12-22/issues/e4-23-single-feeds-that-no-study-counts.md) — open PR #3497
- A grid connection that is closed or limited still counts at full size in the critical-load availability. [e8-13-reliability-diagram-ignores-p-max-pu-of-a-link](engine-check-2026-12-22/issues/e8-13-reliability-diagram-ignores-p-max-pu-of-a-link.md) — open PR #3466
- The peak check and readiness facts still use the entered size of the grid connection, not the size the solve chose. [e8-15-peak-check-reads-the-entered-size-of-a-sized-link](engine-check-2026-12-22/issues/e8-15-peak-check-reads-the-entered-size-of-a-sized-link.md)
- With a connection fee, comparing import caps leaves out part of a fixed link's own yearly cost (68.5 million where 65.5 is right), so caps are compared wrongly. [e8-14-import-cap-lever-with-a-connection-fee-drops-the-links-cost](engine-check-2026-12-22/issues/e8-14-import-cap-lever-with-a-connection-fee-drops-the-links-cost.md)
- An import cap below an already built connection size still reads as saving about EUR 1 million a year that may not exist, with no note. [e8-16-import-cap-below-the-entered-size-is-credited-with-its-yearly-cost](engine-check-2026-12-22/issues/e8-16-import-cap-below-the-entered-size-is-credited-with-its-yearly-cost.md)

### Grid study coherence

- A result marked "not verified" is recorded but the results pages, exports and investment case do not show it, and runs made before the change are not marked. (partly done) [01-old-or-failed-solve-feeds-later-studies](gridspine-coherence-2026-12-22/issues/01-old-or-failed-solve-feeds-later-studies.md)
- After the plan is solved again, a new campus study can still run with the old equipment ratings without saying so. [02-campus-keeps-old-ratings-after-a-re-solve](gridspine-coherence-2026-12-22/issues/02-campus-keeps-old-ratings-after-a-re-solve.md)
- On a project without investment years, the failure table still counts switched-off equipment. (partly done) [04-critical-load-availability-ignores-periods](gridspine-coherence-2026-12-22/issues/04-critical-load-availability-ignores-periods.md) — open PR #3466
- A reliability study still reads as current after the user solves the plan again and the sizes change. [08-reliability-study-survives-a-re-solve](gridspine-coherence-2026-12-22/issues/08-reliability-study-survives-a-re-solve.md)
- Very short lines are still rounded badly in the PSS/E file, and the grid and converter source impedance is still a fixed 0.15. (partly done) [14-raw-source-impedance-and-short-lines](gridspine-coherence-2026-12-22/issues/14-raw-source-impedance-and-short-lines.md)
- Later checks still use the campus as it was before reinforcement and do not say so. [17-later-checks-use-the-campus-before-reinforcement](gridspine-coherence-2026-12-22/issues/17-later-checks-use-the-campus-before-reinforcement.md)
- The planning study still does not list how the plan's new, reinforced or switched-off lines differ from the built-in grid. [20-planning-study-ignores-expansion-results](gridspine-coherence-2026-12-22/issues/20-planning-study-ignores-expansion-results.md)
- An island solve made before the first campus draft still assumes 50 Hz on a 60 Hz grid. [25-island-solve-before-the-first-draft-uses-50-hz](gridspine-coherence-2026-12-22/issues/25-island-solve-before-the-first-draft-uses-50-hz.md)
- With an objective scale set, the stored constant cost part is shrunk, so a total cost can be wrong. [28-objective-scale-shrinks-the-stored-constant](gridspine-coherence-2026-12-22/issues/28-objective-scale-shrinks-the-stored-constant.md)
- After the solver settings are changed, the old results are still shown without an out-of-date label. [31-solver-settings-edit-leaves-results-unlabelled](gridspine-coherence-2026-12-22/issues/31-solver-settings-edit-leaves-results-unlabelled.md)
- The planned mix's availability ignores shared-cause groups and does not say so, so it can read too good. [39-planned-mix-availability-ignores-common-cause-groups](gridspine-coherence-2026-12-22/issues/39-planned-mix-availability-ignores-common-cause-groups.md)
- The link outage sweep still silently skips links whose size was chosen by the solver. [15-link-outage-sweep-skips-solver-sized-links](gridspine-coherence-2026-12-22/issues/15-link-outage-sweep-skips-solver-sized-links.md) — open PR #3092
- The PowerFactory export still drops generator and earthing data and does not list what it left out. [07-powerfactory-export-loses-machine-and-earthing-data](gridspine-coherence-2026-12-22/issues/07-powerfactory-export-loses-machine-and-earthing-data.md)
- A STATCOM is still written to the PSS/E file with its full rating as the Q limits and a 1.0 pu voltage setpoint, so PSS/E moves its Q away from the study's figure for that hour. (partly done) [06-exported-hour-loses-the-reactive-dispatch](gridspine-coherence-2026-12-22/issues/06-exported-hour-loses-the-reactive-dispatch.md) — same finding as [09-raw-statcom-regulates-at-1pu](walkthroughs/e2e-2026-12-22/grid/issues/09-raw-statcom-regulates-at-1pu.md)

### Integrated design

- Cable loading can still read "pass" when some or all cables have no result. [02-cable-loading-passes-without-a-result](integrated-design/issues/02-cable-loading-passes-without-a-result.md)
- For unequal transformers the equipment schedule still shows the smallest one as the rating. [03-schedule-shows-smallest-of-unequal-units](integrated-design/issues/03-schedule-shows-smallest-of-unequal-units.md)
- The equipment schedule and the investment table still count switchgear bays differently. [34-switchgear-has-two-bay-counts](integrated-design/issues/34-switchgear-has-two-bay-counts.md) — open PR #3224

### Grid compliance

- The PyPSA export ignores most switches and treats out-of-service equipment as in service. [01r-pypsa-switches-and-out-of-service](grid-compliance/issues/01r-pypsa-switches-and-out-of-service.md)
- A torsional check can read clear although part of the required clearance window lies outside the frequencies scanned, with no note. [08d3-clearance-window-past-band-edge](grid-compliance/issues/08d3-clearance-window-past-band-edge.md)
- The PSS/E file now holds capacitor banks and reactors, but the PyPSA export still drops them without saying so. (partly done) [01k-shunts-dropped-by-raw-and-pypsa-export](grid-compliance/issues/01k-shunts-dropped-by-raw-and-pypsa-export.md)

### Templates end to end

- On a staged site the connection limit used in readiness and the report ignores the energization schedule, so an import above the energized amount can read as within the limit. [73-import-limit-and-energization](template-e2e/issues/73-import-limit-and-energization.md)
- With several grid ties of different usable shares, the weak-grid study can allow more import than the site's real limit. [76-weak-pack-split-ignores-p-max-pu](template-e2e/issues/76-weak-pack-split-ignores-p-max-pu.md)
- After save and reload, a solve with unknown settings is shown as solved with no lost-load value and no target, which nobody knows. [94-unknown-solve-settings-lost-on-reload](template-e2e/issues/94-unknown-solve-settings-lost-on-reload.md)

### Data-centre study chain

- Equipment with no failure data is still counted as never failing; several reports now say so, but the quick screen and the reserve margin only count it, and no per-engine test exists. (partly done) [65-outage-params-carrier-without-default](dc-template-study-chain/issues/65-outage-params-carrier-without-default.md)
- A project that must survive the loss of a line is still sized without that requirement (only a note says so). [69-sclopf-projects-sized-as-plain-lopf](dc-template-study-chain/issues/69-sclopf-projects-sized-as-plain-lopf.md)
- Several shaft-oscillation checks remain (follow-up points 2 to 5 and 10 to 12), including a mode outside the bands being judged against a power limit. (partly done) [77-torsional-bands-follow-ups](dc-template-study-chain/issues/77-torsional-bands-follow-ups.md)
- One generator reactance value is still used both for short-circuit and dynamic studies, which need different ones, and it does not say which it is. [84-genset-xdpp-saturated-or-unsaturated](dc-template-study-chain/issues/84-genset-xdpp-saturated-or-unsaturated.md)
- After a failure rate or repair time is edited, the reliability and planning steps made by the scenario copies still read as up to date. [84-ram-step-stays-fresh-after-a-failure-rate-edit](dc-template-study-chain/issues/84-ram-step-stays-fresh-after-a-failure-rate-edit.md)
- The load card can still show one hour's curves under another hour's time and event. [86-load-card-pairs-windows-by-index](dc-template-study-chain/issues/86-load-card-pairs-windows-by-index.md)
- Export packs with old load curves or an old study record are still listed and downloaded with no out-of-date warning. [87-emt-pack-playback-out-of-date-at-download](dc-template-study-chain/issues/87-emt-pack-playback-out-of-date-at-download.md)
- After an approximate on/off plan the sizing loop neither checks it with whole units nor says the check was skipped. [68-sizing-loop-binary-check-after-linearised-plan](dc-template-study-chain/issues/68-sizing-loop-binary-check-after-linearised-plan.md)
- In an hour where a generator produces less than its governor's minimum, the exported model still keeps that minimum, so a simulation can start from a wrong state. [74-governor-vmin-above-dispatch-at-a-zero-dispatch-hour](dc-template-study-chain/issues/74-governor-vmin-above-dispatch-at-a-zero-dispatch-hour.md)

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
