<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# DC template study chain: run a data-centre energy-hub microgrid study end to end in Expert and Guided

Status: spec, filed 2026-12-03 from the owner's task ("consider this to be part of the data center template scope"). The owner accepted all eight recommended decisions (section 5, `docs/agents/owner-decisions.md` rows DC-CHAIN-D1 to DC-CHAIN-D8). Issues: `issues/01`–`issues/39`.
Scope: an extension of the data-centre template (`project_templates/eh_datacenter`, `eh_datacenter_staged`, `eh_templates.py`) and its Guided and Expert flows, its candidates, defaults, stages and report. It is not a separate product.
Confidentiality: SAGC-1 and GC-TEXT-1 apply. Issues cite only public grid codes and generic engineering. They carry no client, consultant or OEM name, no scope text and no client figures. The reference study (issue 39) uses the template's own illustrative numbers.

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`. "DC nn" means `.scratch/dc-template-review-2026-11-24/issues/nn`, "GC-nn" means `.scratch/grid-compliance/issues/nn`, and "DGR nn" means `.scratch/datacenter-grid-readiness/issues/nn`.

## 1. Summary: target end state

A data-centre energy-hub microgrid study runs as one **study chain** of eight stages on one DC project:

1. inputs and an assumptions / data-gap summary;
2. a high-resolution synthetic DC load, plus load-side BESS sizing for smoothing, ramp limiting and SSTI mitigation;
3. a linked representative-day time base and a best / average / worst stress bundle;
4. a RAM model: a reliability-block diagram, an FMECA, and SPOF and redundancy findings;
5. capacity planning of gas simple-cycle and combined-cycle, fuel cell, PV and BESS mixes, with a 4-stage BESS sizing;
6. resilient dispatch: SCUC with generator contingencies, reserve, CFE, and normal and emergency modes;
7. dynamics: PSS/E and PSCAD packs out, results back in as constraints;
8. a consolidated PDF report.

Three scenarios run on the same framework. The RAM and dynamics findings feed back into the planning constraints until the chain settles.

**Expert** shows every knob and every intermediate artefact for each stage: the synthetic series, the smoothed series and BESS schedule, the clustered days and their fidelity error, the RBD and FMECA tables, cut history, per-mode dispatch, and the pack manifests and judgments.

**Guided** walks the same chain as a step-by-step flow. Each stage is one step in plain language, with safe generic defaults and checked answers (gate rules). Every value the user did not supply carries an "assumed" disclosure.

Both modes read and write the same project state and produce the same artefacts (ADR-0004, CONTEXT "Expert mode / Guided mode"). The acceptance test runs one reference study in both modes and asserts that the artefacts are identical (issue 39).

## 2. Study workflow design

### 2.1 Stage pipeline

| Stage | Engine (existing → new) | Artefact handed on |
|---|---|---|
| 1 Inputs | template + defaults pack, `services/dc_assumed.py`, `dc_load_profile.ledger`, `services/adequacy/run_assumptions.py`, template ledger → **CCGT and fuel-cell candidates (02, 03), BESS roles (04), data-gap summary (05)** | assumptions ledger snapshot, data-gap table |
| 2 Load + load-side BESS | `dc_load_profile`, `dc_workload_shapes`, `dynamic_envelope`, `models/envelope_floors.py`, smoothing screen → **synthetic sub-second series (06), smoothed series and BESS schedule (07), SSTI limits into sizing (08)** | hourly load at the POC (smoothed), BESS operating requirements (MW, MWh, ramp, cycles, SOC band) |
| 3 Time base | `services/time_aggregation_service.py` (tsam), `services/adequacy/stress.py` → **12 linked monthly days (10), stress bundle (11)** | time base (288 h, weights, linkage), stress set with probabilities |
| 4 RAM | `copt.py`, `mc.py`, `elcc.py`, `redundancy.py`, `critical_feeders.py`, `fmea_sweep_runner.py` → **RBD (13), BoP and protection blocks (14), common mode and maintenance (15), FMECA (16), availability exchange (17)** | availability per block and system, SPOF list, derates and constraints for planning |
| 5 Planning | extendables, `services/adequacy/sizing_loop.py`, finance, `frontier.py` (DC 01 front) → **4-stage BESS (19), firm power and availability constraints (20), mix comparison (21)** | chosen mix, capacities, CAPEX, OPEX and total cost |
| 6 Dispatch | `solver/operational.py`, `process_uc.py`, `operating_reserve.py`, `island.py`, `renewable_fraction`, `cfe_score.py` → **SCUC (22), reserve deliverability (23), CFE constraint (24), the loop honours UC (25), normal and emergency co-optimisation (26)** | per-mode dispatch, contingency outcomes, lifecycle cost, availability |
| 7 Dynamics | `gridspine/static/*` screens, `gridspine/handoff/psse_pack.py`, `emt_pack.py`, `dgs_writer.py`, `gridspine/readback/*` → **case builder (28), read-back into cuts (29)** | judged cases, cuts |
| 8 Report | `services/reports/*` (DOCX → `pdf.py`) → **chapters (33, 34)** | PDF |

**Time-base fidelity (10).** On the data-centre template, tiled to a calendar year with seasonal factors, the 12 linked days (288 h) keep the annual cost within ±3 % and the storage throughput within ±10 % of the 8760 h solve (`tests/test_linked_periods.py`; GK A accepted up to ±5 % and ±15 %). Measured (8760 h → 288 h, medoid days, linkage on): template as is, annual cost 37.59 → 37.14 M (−1.2 %), throughput 0 → 0 MWh (the battery idles in both); with an 80 MW connection, 32.09 → 31.83 M (−0.8 %), throughput 3467.5 → 3467.5 MWh (0.0 %). A seasonal store on a synthetic year: 3157 → 3167 (+0.3 %) linked, 5812 (+84 %) with linkage off.

### 2.2 The hand-off object: the stage record

Issue 01 adds a **stage record** per stage, stored on the project meta next to the template ledger. It is the one governed object passed between stages, and each record holds:

- `stage`, `status` (not run, running, done, out of date, failed, skipped with reason) and `ran_at`;
- `inputs`: the fingerprints of the upstream stage records and of the ledger rows it read, reusing the fingerprint helpers (`fingerprint-stability`);
- `artefacts`: typed references (series id, table id, run id, pack id), never copies;
- `assumptions`: the ledger rows this stage introduced or relied on, each with provenance (library, user, imported, measured, assumed) and a "moves the result" flag;
- `constraints_out`: constraints this stage hands to planning or dispatch, which are sizing-loop cut keys (`CUT_DIRECTIONS`) or derates, each with source and direction.

"Out of date" follows from fingerprints, as `ResultState` already words it. Changing an upstream input marks every downstream record out of date and never deletes its artefacts. Guided and Expert render the same records.

### 2.3 Scenarios

A scenario is a fork of the base DC project (`services/study/forks.py`) that shares the base's assumptions ledger. It overrides only the scenario keys (stress member, load growth, fuel price, availability target). Issue 31 adds a **scenario bundle**: three forks (by default best, average and worst from issue 11), each running the full chain, plus a comparison read by `option_ranking.py`. A ledger edit on the base propagates to all three and marks them out of date. It never edits a fork's own override.

### 2.4 Feedback loops

- **RAM → planning.** Issue 17 turns the RBD availability and SPOF findings into `constraints_out` rows: a firm-capacity floor (N-k on the largest units), per-block availability derates, and a minimum BESS availability-stage energy. The sizing loop (`run_sizing_loop`) takes them as cuts. Issue 32 drives the outer loop: planning, then RAM on the fixed capacities, then new cuts, then re-plan, until no cut moves or the round budget ends. It reuses the loop's "never loosen" rule and its cost-monotonicity warning.
- **Dynamics → cuts.** Issue 29 maps each judged read-back case (GC-27 PSS/E, GC-30 EMT upload) to a cut key, for example a GFM BESS MVA floor, a minimum online inertia or headroom, a ramp limit at the POC, or a filter requirement. Each cut carries the provenance "external tool result, <pack id>, <case>". A failed case without a mapped lever is listed as unresolved and never silently passes.
- **SSTI → load-side BESS.** Issue 08 feeds the SSTI and sub-synchronous screens' band limits into the smoothing filter and adds a loop check with a cut.

### 2.5 Guided flow and Expert surfaces

A new harness workflow `harness/workflows/dc-study-chain.md` (issue 35, `when: [guided, expert]`) follows the `hub-design.md` pattern: front-matter steps with `done_when` and gate rules, profile gates under `harness/workflows/profiles/eh_datacenter/`, and one body section per step. The `hub-design` flow stays the short path. The study chain is offered on the DC template's start menu as the full study. Per owner decision UX-flow, each stage has one entry point, and a finished step shows a visible "next" action.

| Step | Guided (plain words, defaults, checks) | Expert (every knob and artefact) | Reused components |
|---|---|---|---|
| 1 Inputs | "What we know and what we assumed": the data-gap card, candidate picks (gas SC/CC, fuel cell, PV, BESS) | Ledger table, candidate catalogue at Full detail, BESS role per unit | `SiteCard`, `DcSetupFields`, `AssumptionsBehindResult`, `ProvenanceChip` |
| 2 Load | "How the load moves": a raw vs smoothed chart for one zoom window, BESS requirement rows | Workload mix, resolution, seed, filter and ramp settings, full series download | `DcLoadForm`, energy chart kit (UI-MODERN-1 02) |
| 3 Time base | "How the year is represented": 12 days, fidelity score, stress cases | Clustering method, linkage, error per metric, extremes | RP-12 compare view |
| 4 Reliability | "Where it can fail": availability vs target, SPOFs in sentences | RBD editor, FMECA worksheet, CCF groups, maintenance calendar | FMEA view, `IslandRequirementsCard` |
| 5 Plan | "Which mix": 3 mixes compared, chosen mix | Sizing loop rounds, cuts, 4-stage BESS table, front | `GoalCard`, DC 01 front, sizing-loop UI (AS-10) |
| 6 Operate | "Normal day, bad day": dispatch per mode, contingency verdicts | SCUC settings, reserve, CFE target, per-scenario dispatch | `ResultsCard`, `ResultsHeadline` |
| 7 Dynamics | "Checks in PSS/E and PSCAD": download, upload, verdict, or "not run yet" disclosed | Case list, manifests, channels, judgments, cut mapping | GC-09 compliance UI, GC-30 upload |
| 8 Report | "Your report": generate the PDF and list what it cannot claim | Chapter selection, template, numbers audit | report job, `number_audit.py` |

## 3. Issues

One PR each. Each issue file holds What, Acceptance, Files and the Guided and Expert surfaces. Reused open issues are cited by path in `Blocked by`, not re-filed: DC 05c, DC 10, DC 13, DC 11 (human validation), GC-04e, GC-08d, GC-27, GC-30. Cross-folder blockers are free text for `frontier.py`, so the coordinator checks them by hand before opening an issue.

| # | Issue | Wave | Tier | Review | Size | Blocked by |
|---|---|---|---|---|---|---|
| 01 | [Stage record and chain spine](issues/01-stage-record-and-chain-spine.md) | W0 | opus | GK A + GK B | M | none |
| 02 | [Combined-cycle gas turbine candidate](issues/02-combined-cycle-gas-turbine-candidate.md) | W0 | opus | GK A | M | none |
| 03 | [Fuel-cell candidate](issues/03-fuel-cell-candidate.md) | W1 | opus | GK A | M | 02 (same pack files; merge after) |
| 04 | [BESS roles: load-side and generation-side](issues/04-bess-roles-load-side-and-generation-side.md) | W1 | opus | GK A + UX | M | none |
| 05 | [Data-gap and assumptions summary](issues/05-data-gap-and-assumptions-summary.md) | W1 | sonnet | GK B + UX | M | 01 |
| 06 | [Synthetic sub-second DC load](issues/06-synthetic-sub-second-dc-load.md) | W1 | opus | GK A | L | DC 05c |
| 07 | [Smoothing controller, smoothed series and BESS schedule](issues/07-smoothing-controller-smoothed-series-and-bess-sche.md) | W2 | opus | GK A | L | 06, 04 |
| 08 | [SSTI and sub-synchronous limits feed load-side sizing](issues/08-ssti-and-sub-synchronous-limits-feed-load-side-siz.md) | W3 | opus | GK A | M | 07, GC-08d |
| 09 | [Load and smoothing views](issues/09-load-and-smoothing-views.md) | W3 | sonnet | UX + GK B | M | 07 |
| 10 | [Twelve linked representative days](issues/10-twelve-linked-representative-days.md) | W0 | opus | GK A | L | none |
| 11 | [Stress bundle: best, average and worst](issues/11-stress-bundle-best-average-and-worst.md) | W1 | opus | GK A | M | 10 |
| 12 | [Time-base fidelity view](issues/12-time-base-fidelity-view.md) | W3 | sonnet | UX | M | 10, 11 |
| 13 | [Reliability-block diagram engine](issues/13-reliability-block-diagram-engine.md) | W0 | opus | GK A | L | none |
| 14 | [Balance of plant and protection blocks](issues/14-balance-of-plant-and-protection-blocks.md) | W1 | opus | GK A | M | 13 |
| 15 | [Common-mode failures and maintenance scenarios](issues/15-common-mode-failures-and-maintenance-scenarios.md) | W2 | opus | GK A | L | 13 |
| 16 | [FMECA worksheet](issues/16-fmeca-worksheet.md) | W2 | opus | GK A + UX | M | 13 |
| 17 | [Availability exchange with planning and dispatch](issues/17-availability-exchange-with-planning-and-dispatch.md) | W2 | opus | GK A | M | 13, 01 |
| 18 | [RAM views](issues/18-ram-views.md) | W4 | sonnet | UX | M | 14, 15, 16 |
| 19 | [Four-stage BESS sizing](issues/19-four-stage-bess-sizing.md) | W3 | opus | GK A | L | 04, 07, 17 |
| 20 | [Firm power and availability constraints in planning](issues/20-firm-power-and-availability-constraints-in-plannin.md) | W3 | opus | GK A | M | 02, 03, 17 |
| 21 | [Mix comparison](issues/21-mix-comparison.md) | W4 | opus | GK A + UX | M | 19, 20 |
| 22 | [Generator-contingency SCUC](issues/22-generator-contingency-scuc.md) | W1 | opus | GK A | L | 02 |
| 23 | [Spinning reserve deliverability](issues/23-spinning-reserve-deliverability.md) | W2 | opus | GK A | M | 22, 04 |
| 24 | [CFE constraint](issues/24-cfe-constraint.md) | W1 | opus | GK A + UX | M | none |
| 25 | [Sizing loop honours UC and SCUC settings](issues/25-sizing-loop-honours-uc-and-scuc-settings.md) | W2 | opus | GK A | M | 22 |
| 26 | [Normal and emergency co-optimisation](issues/26-normal-and-emergency-co-optimisation.md) | W3 | opus | GK A | L | 22, 23 |
| 27 | [Dispatch mode views](issues/27-dispatch-mode-views.md) | W4 | sonnet | UX | M | 26 |
| 28 | [Dynamic case builder from the chain](issues/28-dynamic-case-builder-from-the-chain.md) | W5 | opus | GK A | M | 07, 26, 47, 48, 50, GC-04e |
| 29 | [Read-back results become planning cuts](issues/29-read-back-results-become-planning-cuts.md) | W6 | opus | GK A | L | GC-27, GC-30, 28, 32, 49 |
| 30 | [Dynamics step views](issues/30-dynamics-step-views.md) | W7 | sonnet | UX | M | 29, DC 10 |
| 31 | [Scenario bundle](issues/31-scenario-bundle.md) | W4 | opus | GK A + GK B | L | 01, 11 |
| 32 | [Chain feedback driver](issues/32-chain-feedback-driver.md) | W3 | opus | GK A + GK B | L | 01, 17, 25 |
| 33 | [Report chapters: method, inputs, load and RAM](issues/33-report-chapters-method-inputs-load-and-ram.md) | W4 | sonnet | GK B + GK A (numbers) | L | 01, 05, 07, 16 |
| 34 | [Report chapters: planning, dispatch, dynamics and scenarios](issues/34-report-chapters-planning-dispatch-dynamics-and-sce.md) | W7 | sonnet | GK B + GK A | L | 21, 26, 29, 31 |
| 35 | [Guided workflow `dc-study-chain`](issues/35-guided-workflow-dc-study-chain.md) | W2 | opus | GK B | M | 01 |
| 36 | [Guided stage cards and stepper](issues/36-guided-stage-cards-and-stepper.md) | W5 | sonnet | UX | L | 35, 09, 12, 18 |
| 37 | [Expert study-chain workspace](issues/37-expert-study-chain-workspace.md) | W4 | sonnet | UX | L | 01, 09, 12 |
| 38 | [Chat tools for the study chain](issues/38-chat-tools-for-the-study-chain.md) | W4 | opus | GK B | M | 01, 35 |
| 39 | [Reference study, end to end, in both modes](issues/39-reference-study-end-to-end-in-both-modes.md) | W8 | opus | GK A + GK B + UX | L | 30, 34, 36, 37, 38, 51 |
| 40 | [Study-basis record: system boundary and criteria](issues/40-study-basis-record-boundary-and-criteria.md) | W0 | opus | GK B | M | none |
| 41 | [Data-request workbook per asset class](issues/41-data-request-workbook-per-asset-class.md) | W2 | sonnet | GK B + UX | M | 05 |
| 42 | [Simple-cycle gas turbine candidate](issues/42-simple-cycle-gas-turbine-candidate.md) | W1 | opus | GK A | S | 02 (same pack files; merge after) |
| 43 | [RAM metric set and the agreed availability metric](issues/43-ram-metric-set-and-agreed-availability-metric.md) | W1 | opus | GK A | M | 13 |
| 44 | [One lifecycle-cost metric](issues/44-one-lifecycle-cost-metric.md) | W0 | opus | GK A | M | none |
| 45 | [BESS degradation and cycling into lifecycle cost](issues/45-bess-degradation-and-cycling-into-lifecycle-cost.md) | W1 | opus | GK A | S | 44 |
| 46 | [DC-load power-quality emissions and check](issues/46-dc-load-power-quality-emissions-and-check.md) | W2 | opus | GK A | M | 40, 06 |
| 47 | [PSS/E system-event cases and channels](issues/47-psse-system-event-cases-and-channels.md) | W4 | opus | GK A | L | 07, 26 |
| 48 | [Dynamic models in the PSS/E pack](issues/48-dynamic-models-in-the-psse-pack.md) | W2 | opus | GK A | L | 02, 42 |
| 49 | [Read-back judgments for system events](issues/49-read-back-judgments-for-system-events.md) | W5 | opus | GK A | M | 47, GC-27 (merged) |
| 50 | [PSCAD/EMT export: network, load playback and control sheets](issues/50-pscad-emt-export-network-load-playback-and-control-sheets.md) | W4 | opus | GK A | L | 07, 26 |
| 51 | [Report: RAM basis, recommendations and deliverable-safe check](issues/51-report-ram-basis-recommendations-and-deliverable-safe-check.md) | W5 | sonnet | GK B | M | 33 |
| 52 | [Measured-trace input for the high-resolution load](issues/52-measured-trace-input-for-the-high-resolution-load.md) | W2 | sonnet | GK B | S | 06 |

## 4. Sequencing

The cap is 8 builders. Reused issues count against it. Each wave starts as the issues blocking its members merge, so a wave is a dependency layer, not a fixed time box.

| Wave | Issues (≤ 8) | Notes |
|---|---|---|
| W0 | 01, 02, 10, 13, 40, 44, DC 05c, GC-27, GC-08d, GC-04e | no blockers; foundation and long engine items first |
| W1 | 03, 04, 05, 06, 11, 14, 22, 24, 42, 43, 45 | 03 and 42 merge after 02 (pack files) |
| W2 | 07, 15, 16, 17, 23, 25, 35, GC-30, 41, 46, 48, 52 | |
| W3 | 08, 09, 12, 19, 20, 26, 32, DC 10 | |
| W4 | 18, 21, 27, 31, 33, 37, 38, 47, 50 | dynamics cases (47, 50) land before 28 |
| W5 | 28, 36, 49, 51, DC 13 | slots free for review fixes; DC 13 replaces the PUE cooling path in 06 |
| W6 | 29 | |
| W7 | 30, 34 | |
| W8 | 39 | then DC 11 (human) validates the packs in licensed tools |

**Critical path:** 02 → 22 → 23 → 26 → 47 → 28 → 29 → 34 → 39, nine layers. A second near-critical path runs DC 05c → 06 → 07 → 19 → 21 → 34.

**Parallelism:** the RAM workstream (13–18), the time base (10–12) and CFE (24) are off the critical path and can absorb slack. Frontend (09, 12, 18, 27, 36, 37) runs on Sonnet in parallel with the engine.

**Total:** 52 new PRs (19 L, 30 M, 3 S) plus 7 reused ready issues (DC 05c, DC 10, DC 13, GC-04e, GC-08d, GC-27, GC-30), so about 59 PRs, plus one human validation run (DC 11).

**File conflicts to sequence:**

- `sizing_loop.py`: 08, 19, 25, 29, 32. 25 lands before 32, and 32 before 29.
- defaults pack: 02, 03, 14, 42. Merge in that order.
- `gridspine/handoff/` pack writers: 28, 47, 48, 50.
- `gridspine/readback/judge.py`: 29, 49.
- `operating_reserve.py`: 04, 23.
- `services/reports/chapters.py`: 33, 34, 51.
- `harness/catalogue.py`: 38, which regenerates the inventory with `--write`.
- Check `docs/agents/outsourced.md` before each wave.

## 5. Risks

- **Solve time.** SCUC + contingency co-optimisation + MILP UC on 288 h × 3 scenarios × loop rounds can be slow. Mitigations: a relaxed-UC inner path (25), a round budget, durable tasks with progress, and runtime recorded in 39.
- **Fidelity of 12 linked days.** Seasonal storage and extremes are under-represented. Mitigations: the stress bundle (11), extremes kept, the fidelity score shown (12), and the final check on 8760 h available in Expert.
- **Synthetic load credibility.** The sub-second shape is parametric, not measured. It is disclosed as assumed everywhere, and a measured-trace upload path is left as a follow-up.
- **Read-back depends on outside tools.** No licence is in CI (DC 11 needs a human). Until a pack is judged, stage 7 is "not run" and the report says so. Cuts are never guessed.
- **RAM data.** Generic failure rates drive the SPOF ranking. Every rate is an assumed row with a source, and the data-gap summary ranks them by impact.
- **Scope creep in the template.** The new candidates and BESS split change today's template results. The issues require before/after tables in PRs (as MONEY-YR-SEED-1 did).
- **Confidentiality.** The reference study and the issue texts use only template numbers and public sources (SAGC-1, GC-TEXT-1).

## 6. Owner decisions (2026-12-03)

The owner answered "accept all": every recommended option below is decided.

| Id | Decision |
|---|---|
| DC-CHAIN-D1 | Dynamics: export to PSS/E and PSCAD plus read-back only. No in-tool positive-sequence or EMT model. |
| DC-CHAIN-D2 | RAM: series, parallel, k-of-n and standby blocks with beta-factor common cause; the closed form is cross-checked by sequential Monte Carlo. |
| DC-CHAIN-D3 | Sub-second load: 100 ms event windows (configurable 20 ms to 1 s) around the worst steps, plus the hourly year. |
| DC-CHAIN-D4 | CCGT: one committable unit with min stable load, start cost, hot/warm/cold start times, ramp and a two-segment part-load heat rate. |
| DC-CHAIN-D5 | Representative days: one per month, chained with inter-day SOC linkage and intra-day superposition. |
| DC-CHAIN-D6 | CFE: an hourly-matched share as an LP constraint, with the same definition as `cfe_score`. |
| DC-CHAIN-D7 | Scenarios: three forks, each running the whole chain, sharing one assumptions ledger. |
| DC-CHAIN-D8 | Guided covers stage 7 as download, upload and verdict, with "not run yet" disclosed when skipped. |
| DC-CHAIN-ADD-1 | All 13 additional features from the gap assessment are filed as issues 40–52. Issue 28 is rewired onto 47, 48 and 50; 29 waits on 49; 39 waits on 51. |
| DC-CHAIN-SCGT | "Simple-cycle gas" means a gas turbine: a simple-cycle GT candidate (42) and gas-turbine governors (48). |
| DC-CHAIN-D4-RAMP | Ship the CCGT without ramp limits (PyPSA 1.1.2 ramp-row bug for committable units next to an extendable generator, #2310). Disclose it in the ledger and file a follow-up to work around the ramp row. |

## What this plan skipped

- No code was run or tested for this plan.
- The issue sizes and the near-critical path are estimates.
- DC 05b (hall/PDU breakdown), DC 08 (harmonic filter design) and DC 12 (grid-connected control design, needs-info) are not on the chain's path. They stay in their own queue. A study that needs them will show that as a limitation in the report.
- A measured-trace upload for the high-resolution load is issue 52.
