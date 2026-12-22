<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Owner decisions, 22 December 2026, evening

They move to `docs/agents/owner-decisions.md` with PR #3044. Until then, check against this list.

| Date | Id | Question | Answer | Recorded by |
|---|---|---|---|---|
| 2026-12-22 | CAMPUS-NEW-UNIT-1 | A unit the plan newly builds is missing in the campus file. | Owner card "Add it, say so (Recommended)": it is added with marked values and named | coordinator (ume5QucS) |
| 2026-12-22 | CAMPUS-NEW-UNIT-2 | Old campus files without a record: what about a unit the user removes again? | Owner card "Leave it out, name it (Recommended)": left out and named at every run, in the report and the compliance pack; projects with a record refuse by name | coordinator (ume5QucS) |
| 2026-12-22 | CAMPUS-RATING-1 | Which rating do frequency cuts use when one was typed in? | Owner card "Keep the typed rating (Recommended)" | coordinator (ume5QucS) |
| 2026-12-22 | BATCH-FRESH-1 | Must a batch be tested again when master has moved? | Owner card "No, test again (Recommended)": no merge on old tests; the batch is tested again | coordinator (ume5QucS) |
| 2026-12-22 | TEST-REVIEW-1 | Do PRs with only tests or only `pixi.lock` need approval? | Owner card "Yes, both (Recommended)": the gatekeeper's OK | coordinator (ume5QucS) |
| 2026-12-22 | ENGINE-CHECK-1 | Check of all engines, their hand-overs and loops. | Owner: check capacity expansion, load flow, control design, reliability and economics "with most details", so that one result flows into the next, "no data is lost during the exchange that would cause a false result", and loops "are also run correctly" | coordinator (ume5QucS) |
| 2026-12-22 | SOURCE-FLAG-1 | Inputs that no earlier engine produced. | Owner: flag them as default, calculated, industry data, library or assumption, "but give the options so that they can be updated" | coordinator (ume5QucS) |
| 2026-12-22 | LOOP-SIZE-DOWN-1 | Does the sizing loop also try the next smaller transformer? | Owner card "Try the smaller size (Recommended)": keep the cheaper one that passes | coordinator (ume5QucS) |
| 2026-12-22 | OFFGRID-DIESEL-1 | Which diesels count off the grid? | Owner card "Only running diesels (Recommended)" | coordinator (ume5QucS) |
| 2026-12-22 | GRID-DIESEL-RUNNING-1 | Grid-connected: does a diesel that delivers power count as running? | Owner card "Count it as running (Recommended)" | coordinator (ume5QucS) |
| 2026-12-22 | ZERO-SHORTFALL-1 | A simulation without a shortfall: certified? | Owner card "Certify only if proven (Recommended)" | coordinator (ume5QucS) |
| 2026-12-22 | RELIABILITY-NETWORK-1 | Load flow in the reliability figures. | Owner card "Add it in steps (Recommended)": first say it is not included, then judge each outage state by load flow: acceptable, not acceptable, not judged. Owner: not every outage must hold or lead to an added asset | coordinator (ume5QucS) |
| 2026-12-22 | RELIABILITY-OPT-1 | When does an outage lead to a new asset? | Owner: "an overall optimization result ... a trade-off between capex and the reliability index", over all simulated outages, single and common mode | coordinator (ume5QucS) |
| 2026-12-22 | INTEGRATED-GOAL-1 | How is the goal set? | Owner: in Guided or Expert; minimise capex by default (lifetime cost as an option) against the chosen reliability index, with proposed defaults; then only the missing parameters; the engines give one validated result together | coordinator (ume5QucS) |
| 2026-12-22 | GOAL-COST-CO2-1 | What else belongs to the goal? | Owner: "technology cost degradation over time" and "sustainability targets ... for different campuses" | coordinator (ume5QucS) |
| 2026-12-22 | INTEGRATED-DESIGN-1 | The main concept. | Owner: "the same concept should apply everywhere": reliability without upgrades, then the investment that reaches the goal within sustainability and other limits, then grid compliance of exactly that result with the control strategy | coordinator (ume5QucS) |
| 2026-12-22 | REL-NET-DATA-1 | Do library failure rates of cables and transformers count? | Owner card "Yes, marked assumed (Recommended)"; the network's share is shown separately | coordinator (ume5QucS) |
| 2026-12-22 | REL-NET-UNJUDGED-1 | An outage state the load flow cannot judge? | Owner card "Widen the range (Recommended)": upper end; it can hold back a certificate, never a fail alone | coordinator (ume5QucS) |
| 2026-12-22 | REL-NET-NOMODEL-1 | No up-to-date electrical model? | Owner card "As today, plus a note (Recommended)": never "validated" | coordinator (ume5QucS) |
| 2026-12-22 | REL-NET-REDISPATCH-1 | Does shifting output between running units count? | Owner card "No, show it separately (Recommended)" | coordinator (ume5QucS) |
| 2026-12-22 | RUNTIME-24H-1 | How long may the whole chain run? | Owner: "up to, let's say, 24 hours of runtime is still acceptable" for large models or combined scenarios | coordinator (ume5QucS) |
| 2026-12-22 | ACCURACY-FIRST-1 | Accuracy or speed? | Owner: "accuracy and correctness of the model over speed or simplification"; a simplification only when data are missing or the run would exceed RUNTIME-24H-1 | coordinator (ume5QucS) |
| 2026-12-22 | SWITCHING-1 | Does switching to spare parts count? | Owner: "for sure we should enable the switching operation ... there would probably be no outage if switching is possible" | coordinator (ume5QucS) |
| 2026-12-22 | SWITCHING-2 | How are switches modelled? | Owner: switches can fail (failure rate in the simulation); remote by default, manual with entered minutes; if one fails the overload stands | coordinator (ume5QucS) |
| 2026-12-22 | SWITCHING-3 | Remote switch and load without a UPS? | Owner card "Count it as an outage": the switching time counts for load without a UPS; bridged load has none. Replaces "remote switching causes no outage" for that load | coordinator (ume5QucS) |
| 2026-12-22 | BASELINE-1 | What does "without upgrades" mean? | Owner card "As first dimensioned (Recommended)": what the site has, plus what it needs to serve the load when nothing fails | coordinator (ume5QucS) |
| 2026-12-22 | ALL-TEMPLATES-1 | Only the data centre? | Owner: "all the other templates should be applying the same concept" | coordinator (ume5QucS) |
| 2026-12-22 | GENERIC-1 | Code built for the data centre. | Owner: make it "more generic", reuse it, refactor it "for other templates and use cases" | coordinator (ume5QucS) |
| 2026-12-22 | RESULT-PAGE-1 | How does the result page open? | Owner card "A: Answer first (Recommended)": answer, before and after, what to add, cost curve, grid checks | coordinator (ume5QucS) |
| 2026-12-22 | UNIT-TRIP-1 | Off the grid, what does the loss test remove? | Owner card "Largest unit, whole set beside it (Recommended)": one unit decides; the whole set is shown as a separate case | coordinator (ume5QucS) |
| 2026-12-22 | NIGHT-1 | Owner questions at night, 23:00 to 10:00 the owner's local time (UTC+8). | Owner: proceed with the recommendation once a critical reviewer agrees. Still waits: no clear recommendation, new permissions or denied actions, deleting what others made, spending, credentials, anything sent outside. List at 10:00 | coordinator (ume5QucS) |
| 2026-12-22 | GOAL-REACHED-1 | "Certified" beside "Not validated" for one design? | Owner card "\"Goal reached\" everywhere (Recommended)": "Certified" becomes "Reliability goal reached"; "validated" is kept for the full integrated run | coordinator (ume5QucS) |
| 2026-12-22 | OUTAGE-DATA-1 | Template failure figures without a source: the data centre's site transformer (0.5 %, 72 h) and the microgrid's hospital feeder (1 %, 8 h). | Owner card "Sourced library values (Recommended)": published values with their source, editable; before and after figures listed | coordinator (ume5QucS) |
| 2026-12-22 | PRODUCT-GOAL-1 | Default goal of a site that sells hydrogen, ammonia or concentrate? | Owner card "Deliver 99 % a year (Recommended)": 99 % of the contracted yearly amount, marked assumed, changeable | coordinator (ume5QucS) |
| 2026-12-22 | ARCHIVE-AUTO-2 | Does archiving a finished session need approval? | Owner, typed: "I do not need to approve archiving finished sessions. You should be able to automatically do it." The coordinator checks pushed work and hand-off, archives, and says which went | coordinator (ume5QucS) |
| 2026-12-22 | LATE-DELIVERY-1 | May a product site make up deliveries lost in an outage? | Owner card "Only within a month": the missing amount must be made up within a month, from real spare production; the period is an input. Part of PRODUCT-GOAL-1 | coordinator (ume5QucS) |
| 2026-12-22 | HYBRID-GOAL-1 | Default goal of the hybrid plant? | Owner card "97 % (Recommended)": 97 % of the energy the plant would deliver with no failures, marked assumed, changeable | coordinator (ume5QucS) |
| 2026-12-22 | ISLAND-DATA-1 | Hours with the grid out on projects without island data (hybrid plant, ammonia, concentrator)? | Owner card "As today, plus a note (Recommended)": they count without a load flow, the result says so and is never "validated" | coordinator (ume5QucS) |
| 2026-12-22 | MONEY-YEAR-1 | Equipment in 2025 money, plant in 2030 money: convert? (replaces the refusal of 2026-10-16) | Owner card "Convert at 2 % a year (Recommended)": at the case's own capex escalation, marked assumed; the owner sees before and after figures before the merge | coordinator (ume5QucS) |
