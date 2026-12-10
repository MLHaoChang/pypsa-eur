<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Data-centre template coherence review (2026-12-10)

**Question (owner).** "Review the data center template e2e and assess if all features integrate seamlessly with each other and that they make sense (it is better to have a coherent set of features rather than things that are split apart). In addition, make sure that the process to parametrize the data center simulation is easily understandable in guided mode and provide structured details in expert mode."

**Scope.** `eh_datacenter` ("Data Center Energy Hub") and `eh_datacenter_staged` ("… (staged growth)") on master `0178359e`, in the running app (API :8000, Vite :5173, dev admin). This review builds on the engine-chain review [`../dc-template-review-2026-11-24/README.md`](../dc-template-review-2026-11-24/README.md) (cited as **R#nn**), the study-chain spec [`../dc-template-study-chain/spec.md`](../dc-template-study-chain/spec.md) (**SC#nn**), grid readiness [`../datacenter-grid-readiness/spec.md`](../datacenter-grid-readiness/spec.md) (**GR#nn**) and the business case [`../dc-business-case/spec.md`](../dc-business-case/spec.md) (**BC#nn**). Their open issues are known and are cited, not re-filed. New issues are **C#nn** in [`issues/`](issues/), all `needs-triage`.

**Confidentiality (SAGC-1).** Grid-code references are to the public SAGC (May 2026) and generic engineering only. Template figures are not quoted; comparisons say "differs from" instead.

**How it was checked.**
- One project per template, created from the new-project dialog with the defaults and a site location. Each was walked in Guided (all 10 sections plus Improve), then in Expert (sidebar, panels and all Results tabs), with Playwright reading the page text.
- Solves that were run:
  - the Guided study (both templates);
  - the plain solve, the grid checks and the investment case (single-year template);
  - the cost, reliability and CO₂ front (both templates);
  - "Three futures" (staged template).
- Code map of where each DC feature is set, shown and read (file:line references below are relative to `pypsa-gui/`; FE is `frontend/src/`).
- Shots: 60 downscaled light and dark shots in [`shots/`](shots/); `dc-*` is the single-year template, `st-*` the staged one.
- Not walked: island cost study, Sequential Monte Carlo, planning loops, FMEA editing, the .docx report contents and every assistant path, because the dock needs an API key.

## Verdict

| # | Area | State | Main split | Severity | Issues |
|---|---|---|---|---|---|
| 1 | DC inputs (IT, workload, PUE/cooling, critical share, site) | Asked once in the create form, then scattered | After create, IT/PUE/critical share live only on the `it_load` properties drawer; workload, compute, ambient, candidates and layout cannot be changed in any GUI; the form says "change them in the build plan", which no screen is called | **blocker** for "easily understandable" | C#05, C#06, C#12, D1 |
| 2 | Backup, UPS and power architecture | Built, set in three places | Create form, Guided §5 (Assets & sizing) and Expert §8 Grid study; backup requirements show in four places | major | D2 |
| 3 | Grid connection, readiness, grid checks, compliance, study basis | Built, five surfaces | Three different readiness counts; SCR given as two different numbers; per-period connection limit ignored by the Guided design line; limits for PQ, voltage and frequency held twice (grid-code profile and study basis) | major | C#07, C#13, D3 |
| 4 | Reliability: goal, verdict, front | Built, contradicts itself | Verdict "could be cut off up to … h/yr" sits above "Expected shortfall 0.x h/yr: under goal"; the goal reads differently on the chart axis; the front fails on both templates (`island_refused`) and can only be started in Expert | **blocker** | C#02, C#03, C#11 |
| 5 | Study chain (staged template) | Cannot run | "Three futures", the only writer of stage records, fails 3 of 3 on the multi-period template; no stage view; stage names differ between the workflow and the records | **blocker** | C#01, SC#01c, SC#36, SC#37, D4 |
| 6 | One Run (W4) | Broken across panels | After the Guided study, "Run grid checks" and "Run the investment case" still say the hour-by-hour solve has not run (409/422); a second "Run the solve" is needed | major | C#04 |
| 7 | Money and time basis | Four totals | The same design's cost reads as four different figures across Guided, Summary, Capacity expansion and the status bar, mixing window, year and horizon; emissions show no basis | major | C#08 |
| 8 | Commercial section | Works, unclear units | Discount rate in %, WACC and escalation as fractions on one page; two inflation fields | minor | C#09 |
| 9 | Words | Drifts | Process-plant words (tonnes, process units) on a data centre; "diesel" in the intent comparison on a gas fleet; TRGC rows under EU RfG; "PQ" with two meanings; "bundle" with three | minor | C#10 |
| 10 | Business case | Built, Expert-only | Guided Results says "Business case: not set › Open in Expert"; the preset exists but nothing in Guided §7 starts it | minor | C#11, D5 |
| 11 | Exports and hand-off | Built | One Hand-off tab in Expert, "Export…" in Guided. No issue beyond R#10 (control mode) and R#11 (validation) | ok | R#10, R#11 |

**Overall.** The features exist and most of them run, but a first-time user meets them as separate tools. The DC concept is set once at creation and then disappears into generic components. Reliability, grid readiness and cost each show two to four answers that disagree. The staged template's study chain cannot run at all. The fix is mostly **consolidation, not new features**: one DC load card, one backup home, one grid-connection study surface with one count, one reliability verdict, one cost figure per basis. See the [proposed shape](#proposed-consolidated-shape).

**Top 5, in build order:**
1. **C#01 + C#02**: make the study chain and the front run on both templates. Two engine refusals block every downstream view.
2. **C#03**: one reliability verdict that agrees with its own tiles.
3. **C#04**: one Run feeds the grid checks and the investment case.
4. **D1 → C#05**: a DC load card that keeps the DC inputs editable after create, in both modes.
5. **D3 → C#07**: one grid-readiness count and one SCR figure everywhere.

## Feature map

Where each feature is **set** (S), where its result is **shown** (R) and what it **feeds**. Section numbers are the approved workflow (`.scratch/project-workflow/design.md`).

```mermaid
flowchart LR
  subgraph create["Create form, DcLoadForm"]
    cIT[IT load · workload · compute]
    cPUE[PUE · ambient]
    cBK[Backup mode · architecture]
    cLOC[Site location]
  end
  subgraph s1["§1 Project & site"]
    LOC2[3D-site coordinates]
  end
  subgraph s3["§3 Connection & grid"]
    CONN[Grid connection · limit per period]
    GC[Grid code profile]
    RDY[Readiness summary line]
  end
  subgraph s4["§4 Loads"]
    ITP[it_load properties: IT phases · PUE · critical share]
  end
  subgraph s5["§5 Assets & sizing"]
    BK2[Backup requirements · mode · architecture]
  end
  subgraph s8["§8 Scenarios & optimisation"]
    GOAL[Goal: shortfall · CO2 · CFE]
    BASIS[Study basis: PQ · V · f]
    GS["Grid study, Expert: backup · architecture · island · compliance"]
  end
  subgraph s10["§10 Results"]
    VER[Verdict + shortfall tile]
    FRONT[Front]
    GCHK[Grid checks]
    INV[Investment case]
    BC["Business case, Expert"]
    ISS["Grid readiness scorecard, Expert Issues"]
    CHAIN["Study chain records, no view"]
  end
  cIT -->|create only| ITP
  cPUE -->|create only| ITP
  cBK --> BK2
  cBK --> GS
  cLOC -.->|not synced to buses / time zone| LOC2
  ITP --> VER
  BK2 --> VER
  GOAL --> VER
  GOAL -.->|front uses reserve margin, not the goal| FRONT
  GS -.->|island config not read: island_refused| FRONT
  CONN --> ISS
  GC --> ISS
  GC -.->|second set of limits| BASIS
  ISS --> RDY
  VER -.->|study solve not seen: 409/422| GCHK
  VER -.-> INV
  BASIS --> CHAIN
  FRONT -.-> CHAIN
```

Dashed arrows are the splits: a value that does not reach its reader, or reaches it under a different name.

| Feature | Set (Guided) | Set (Expert) | Result shows | Feeds | Coherence note |
|---|---|---|---|---|---|
| Site location, ambient | Create form; §1 "3D site › Site coordinates" | Model horizon; bus table | Ambient line in the load series editor | PUE(T), cooling series | Not synced to bus coordinates or the site time zone (C#06); ambient is create-only |
| IT load, phases, critical share | Create form; §4 `it_load` "Edit ›" drawer | `it_load` properties (`layout/PropertiesPanel.tsx:2117`) | Load shape; assumptions rows | Load profile, readiness envelope, business-case IT energy | No DC card in §4; the drawer text says the IT load "is fixed when the project is created" while it edits it (C#05) |
| Workload, compute layer | Create form only | none | none | Load shape | Create-only (C#12); "Derive IT from compute" changes nothing |
| PUE, cooling | Create form; `it_load` drawer | `it_load` drawer | "Effective PUE" (Grid study), "peak PUE" (series editor) | Cooling load series | Four PUE labels; cooling is a fixed load row in §4. DC 13 S2 puts the plant in §5 (its UX GO); §4 should show PUE and cooling as derived with "Set by the cooling plant in Assets & sizing ›" (see in-flight) |
| Backup mode, architecture | Create form; §5 | §8 Grid study | Backup proof (Grid study); island requirements | Backup sizing, island rows | Three homes (D2) |
| Backup requirements (ride-through, UPS bridge, fuel, N+k) | §5; again in §8 island card | Capacity bounds header; Grid study | Sized design | Sizing | Four places, two word sets |
| Candidates (CCGT, SCGT, fuel cell) | none | none | Sized design | LP sizing | API-only (C#12) |
| Grid connection, limit per period, energization | §3 | Grid connection › Connection limits | Demand-vs-energization chart; time to power | Readiness, gate `eh.energization.min_mw` | Limit and energization listed twice in §3 with different confirmed/assumed states; Guided design line checks one period only (C#07) |
| Fault level, SCR | §3 assumed list | Grid connection; Grid study ("Short-circuit power") | Readiness SCR row; §3 "Grid strength" | SCR gate, readiness | Two SCR numbers on screen; source tag differs (C#07) |
| Grid code profile | §3 select | Grid connection › Grid codes | Readiness scorecard; grid checks; compliance (SAGC/TRGC only) | Readiness, PCC check, compliance tracker | Profile limits and study-basis limits are two sources (C#13) |
| Study basis | §8 card "What this study must meet" | Solver settings › Study basis | Stage freshness | Chain stages | Fits; read-only today (#2533 adds writes) |
| Goal: shortfall, CO₂, CFE | §8 Goal | Solver settings › Reliability goal | Verdict, shortfall tile, front | LP cap, MC, front | Three framings of reliability (h/yr, %, reserve margin) (C#03) |
| Front | none (link to Expert) | Results › Reliability | Front tile | Apply a point | Fails on both templates (C#02); Guided cannot start it (C#11) |
| Grid readiness | §3 one line | Issues | Summary tile; Guided §10 grid checks | Run gate | Three counts (C#07) |
| Grid compliance (TRGC) | none | Grid study › Grid compliance | same | Deliverable tracker | Empty unless the grid code is SAGC; fine, but TRGC rows still appear in readiness under EU RfG (C#10) |
| Study chain | none | none (bundle text only) | none | Report | Cannot run on the staged template (C#01); views open as SC#36/#37 |
| Sub-second load, smoothing, PQ emission check | none | none | placeholder "Load smoothing" | Sizing floors | Engine only, known: SC#06b, SC#07, SC#09, SC#46b |
| Data gaps, data request | §10 "What we assumed" | Results › Reliability assumptions; Issues | four assumption lists | Ledger | Known: R#15, R#16 |
| Deployment units, island tables | none | none (layout is create-only) | Campus draft | Campus net | Known: R#14, R#14b |
| Equipment schedule | none | Results › Equipment schedule | same | Excel | Fits |
| Investment case | §10 button | Results › Commercial & finance | NPV tile | Report | Needs a second solve (C#04); "Out of date" with nothing edited (C#04) |
| Business case | none | Results › Investment › Business case | none | Report | Preset exists; no Guided path (C#11, D5) |
| Exports | §10 "Export…", "Download report" | Results › Hand-off; Grid study packs | Hand-off | External tools | Fits; R#10, R#11 |

## Guided journey and stall points

The journey a first-time user takes from an empty template to a solve. **S** marks a stall: the user would stall, guess or leave Guided.

| Step | What the user sees | Stall points |
|---|---|---|
| Create form | IT load, PUE at design, backup mode, power architecture (good plain help on each option), workload, "Derive IT from compute (optional)", latitude/longitude, "Ambient temperature (advanced)" | **S1** The template card's description gives a campus size that differs from the IT default and from the §4 peak; nothing says why (C#10). **S2** Workload has no help (C#05). **S3** "Derive IT from compute" says it changes nothing; why is it there? (C#12). **S4** Location is "needed before the first run" but not required, so the project opens blocked (C#06). **S5** Staged: "change them in the build plan"; no screen has that name (C#05). Defaults are not marked "assumed" here, unlike in the sections (C#05) |
| Tour | "Design a hub, section by section · 1/9" over a 10-section rail | Minor: count mismatch (C#10) |
| §1 Project & site | Location blocker "Open here ›" | **S6** The link opens a drawer that covers the fix, which is a "3D site" field; after confirming, buses still read 0/0 and the time zone stays UTC (C#06) |
| §2 Carriers | Five carriers, nothing to decide | Noise for a DC user; fine by W1, but could fold (D1 option) |
| §3 Connection & grid | Grid connection type, connection limit per period, grid code, "Assumed · n not yet confirmed" | **S7** "Grid strength: data missing … a solve sizes it" with "Fix with the assistant": not fixable before a run, and the assistant needs a key (C#07). **S8** Connection limit and energization schedule appear as two rows, one confirmed and one assumed; import losses appear twice (C#07). **S9** Outage rate in raw scientific notation (C#10). "Next: Goal" jumps over §4–§7 while the footer offers "Continue anyway: Loads & demand" (C#10) |
| §4 Loads & demand | it_load, cooling, offices as plain loads with peak MW | **S10** The DC inputs from the create form are not on this card; the user must find "Edit ›" on it_load. Cooling is a fixed row, not derived from PUE (C#05, D1) |
| §5 Assets & sizing | Assets list, backup requirements, backup mode and architecture again | **S11** Backup asked twice (create and here) and a third time in Expert §8 (D2). UPS battery shown as MW here and MWh on the canvas (C#08) |
| §6 Time series | Five read-only series | Minor: no line saying the model sees one representative July week per period |
| §7 Commercial | Tariff, finance, tax | **S12** Discount rate in % beside WACC as a fraction; two inflation fields; depreciation class codes without words (C#09) |
| §8 Scenarios & optimisation | Goal (shortfall, CO₂, CFE), "What this study must meet", island requirements | **S13** "Also set: rate-of-change window, grid-forming margin, pickup blocks 5,5,5,…" is jargon with no help, and the staged list runs past 20 entries (C#10). **S14** "See the full study basis ›" switches to Expert (cross-mode link; Back pill unconfirmed) (C#11) |
| §9 Readiness and run | "Ready to run", "Calculation steps" with its default | **S15** "Calculation steps" not explained (C#10) |
| §10 Results | Verdict, shortfall tile, assumptions, cost, sized design, risks, front, grid checks, investment case, business case | **S16** The verdict and the tile under it disagree (C#03). **S17** "Front: Run the study in Expert ›" and "Business case: not set › Open in Expert" leave Guided (C#11). **S18** "Grid checks: not run yet" beside "Hour-by-hour operation: Solved"; the investment case refuses with 409 until a second solve (C#04). **S19** Staged: the design line checks the grid limit of the last period only (C#07) |
| Improve | Two FMEA items, "Three futures ›" | **S20** Staged: "Three futures" fails 3 of 3 with "internal error" (C#01) |

**Order.** The approved workflow fixes one order for every template (site → carriers → connection → loads → assets → profiles → commercial → scenarios). Inside it the DC order is not site → IT → cooling → backup → grid → economics: the IT load and PUE are asked before §1 (in the create form) and then vanish, and the grid connection comes before the load it serves. Reordering sections would break the one-order rule, so the fix is inside the sections: a DC load card in §4 that carries IT, workload and PUE, with cooling shown as derived (D1), the cooling plant and backup in §5 (DC 13 S2, D2), and the reliability goal summarised on the §5 backup card because it drives backup sizing.

**Can a first-time user reach a meaningful solve without help?** On the single-year template, yes, after finding the location fix (S6); about 15 minutes with three guesses. The result then contradicts itself (S16), and two of its five panels need Expert or a second run. On the staged template the solve runs, but the study chain the template exists for does not.

**Assumed defaults.** Inside sections 3–8 every default is tagged "Assumed" with a "Keep all defaults" action: good, and consistent. The create form shows the same defaults untagged, and the Results "What we assumed" list names them "template value". Use one word, "Assumed".

## Expert structure

**Hierarchy.** The sidebar numbers mirror Guided 1:1 (SET-UP §1–2, MODEL §3–7, QUESTION & RUN §8–9, RESULTS & HAND-OFF §10). That is the right spine. The contents do not mirror Guided:

| DC concept | Guided home | Expert home | Mirrors? |
|---|---|---|---|
| IT, PUE, critical share | §4 it_load drawer | §4 it_load drawer (canvas click; not under "Loads") | partly: no DC entry in the §4 sidebar |
| Backup, architecture | §5 | §8 Grid study | **no** |
| Backup requirements | §5 and §8 | §5 Capacity bounds header and §8 Grid study | **no** |
| Grid connection type, grid code | §3 | §3 Grid connection | yes |
| Fault level | §3 assumed list | §3 Grid connection and §8 Grid study | partly |
| Island scenarios | §8 | §8 Grid study | yes |
| Study basis | §8 card | §8 Solver settings | yes |
| Grid readiness | §3 line | §9 Issues | partly: different section |
| Grid compliance | none | §8 Grid study | Expert-only, fine (input-side deliverables) |

**Labels and units.** The Expert labels are the long forms of the Guided ones ("Sustained ride-through (h)" for "ride-through 24 h"), which is acceptable. The real drift is between panels, not modes:
- PUE: "PUE at design", "PUE", "peak PUE", "Effective PUE".
- Critical load: "Critical share (%)" (fraction stored), "Critical load share", "Critical load (MW)".
- Fault level: four labels and two source tags for one value (C#07).
- Grid study: "DC Grid study" (Results tab) and "Grid study" (panel).
- Sidebar title case ("Model Horizon", "Capacity Bounds") against panel sentence case.
- Stage names: the workflow says Plan, Operate, Reliability, Load; the records say "Capacity planning", "Resilient dispatch", "Reliability (RAM)", "Load and load-side BESS" (C#10).

**Sources.** Good. Expert grid fields have a Source selector (grid code, datasheet, measured, assumed). The study basis cites DCC, IEC TR 61000-3-6/-3-7 and EN 50160. The library names its cost sources. Keep this as the model for the DC load card.

**Links from Results back to inputs.** Assumption rows have "Edit ›", readiness rows "Go to field ›", the study basis "Set in Goal ›". Gaps:
- the verdict's "Why this number" opens Reliability results, not the goal;
- the front's lever (reserve margin) has no link to the goal it should use;
- the canvas still says "Results · Run a simulation to enable" after two solves (C#08).

**Expert never shows less than Guided.** Upheld, except that workload, compute, ambient and candidates are in neither mode after create (C#12).

## Overlapping panels

Grid readiness, grid checks, grid compliance, study basis, study chain and Results today answer one question, "will this connection be accepted and hold?", from five places:

| Panel | Where | Shows | Count or figure it gives |
|---|---|---|---|
| Grid readiness scorecard | Expert §9 Issues; one line in Guided §3 | ~30 rule rows, red flags, unknowns | "n red flags · n unknown · n assumed" |
| Readiness summary | Guided §3 | one sentence | "n things to look at, n not yet known" |
| Results summary tile | Expert Results › Summary | one tile | "n of N grid-readiness checks pass · n red flags" |
| Grid checks (PCC) | Guided §10, Expert Grid study results | PCC table, harmonic scan, PSS/E cases | "n of n checks pass · n without a limit" |
| Grid compliance (TRGC) | Expert §8 Grid study | deliverable tracker | only with SAGC |
| Study basis | §8 | criteria and limits | limits that differ from the profile's |
| Study chain | none | stage records | n/a |

Three counts never agree because each counts a different set (scorecard rules, PCC checks, and a filtered scorecard). A user reads them as one number.

## In-flight work: fit and conflicts

| Work | Planned shape | Fit | Conflict to flag |
|---|---|---|---|
| DC 13 S1 cooling plant (#2511), then S2 UI | S1 engine: `CoolingPlantSpec` on `dc_load.cooling`, per-phase override, hourly PUE and WUE outputs, ledger. S2 adds the read route, editable fields and UI | Good engine shape: cooling becomes derived from IT heat, which ends the fixed cooling row | None with D1 (a): S2's approved shape (UX GO) puts the plant in §5 Assets & sizing, with its own Cooling plant section in Expert, and disables §4 PUE with "Set by the cooling plant in Assets & sizing ›". The §4 Data centre card then shows PUE and cooling as derived, read-only, with that link. S2 should show hourly PUE and WUE in Results › Load shape and add no new PUE label or create-only field. D1 does not need to land before S2 |
| DC 10 converter control (#2536) | `converter_controls.csv` in the EMT and DGS packs: mode and tuned parameters per converter | Good: closes R#10 | None in the UI. Name the control mode with the same words as the Control results tab |
| DC 10a control-settings sheet | Sheet download with its input fingerprint, marked out of date by name | Good | Put the download in Results › Hand-off beside the PSS/E and DGS packs, not in a new Grid study pane: one place for hand-off files |
| DC 14b island readers | Engine: split units sum back to the lumped row | Fits | None; note the DU layout stays create-only (C#12) |
| DC 40b S2 study-basis writes (#2533) | Override route and Expert edit rows; goal, CO₂, CFE and cost follow Goal and settings (DC40B-BASIS-1) | Good: one basis, both modes, overrides visible in Guided | **Conflict:** the PQ, voltage and frequency criteria become editable in the basis while the selected grid-code profile also holds limits for them (flicker, voltage band, frequency range). The two already disagree on screen. Apply DC40B-BASIS-1's own rule: criteria the grid code profile states should follow the profile, as the goal criteria follow Goal (C#13) |

## Proposed consolidated shape

One design, one run, one answer per question. Sections keep the approved order; the DC features move into them.

1. **§1 Project & site.** Location set once, and it feeds bus coordinates, the site time zone and the ambient. The create form keeps only the template and the location (D1).
2. **§3 Connection & grid.** One "Grid connection" card: connection type, limit per period (one row, energization folded in), fault level (one label), grid code. It carries the one readiness count with "Open the scorecard ›". The scorecard stays the deep view in Expert (D3).
3. **§4 Loads & demand: a "Data centre" card.** IT load per phase, workload, critical share and PUE at design. Each field is tagged "Assumed" with a source. Cooling shows as derived; once DC 13 S2 is on, PUE and cooling are read-only here with "Set by the cooling plant in Assets & sizing ›", since the plant is sized in §5. The same card serves both modes (Expert shows every field) (D1).
4. **§5 Assets & sizing: one "Backup and power" card.** Backup mode, architecture, backup requirements, the candidates (CCGT, SCGT, fuel cell) and the reliability goal as a read-only reminder with "Set in Goal ›". Expert §8 Grid study keeps only the assessments: backup proof and intent comparison (D2).
5. **§8 Scenarios & optimisation.** Goal and the study basis, where the basis takes grid-code limits from the profile. Grid compliance (TRGC) is shown only when SAGC is chosen.
6. **§9 Readiness and run.** One Run: it solves, then runs the grid checks and the investment case on that solve (C#04).
7. **§10 Results.** One verdict that agrees with its tiles. One cost figure per stated basis. The front and the business case can be started from Guided with defaults. The study chain becomes a stage stepper at the head of Results for the staged template, reading §1–§9 (D4).

## Owner decisions (2026-12-10)

The owner took the recommended option on all five (relayed by the coordinator, 2026-12-10):

| Id | Decision | Issues |
|---|---|---|
| **DC-COH-D1** | (a) A "Data centre" card in §4 Loads, in both modes; the create form keeps only template and location. Recorded with the cooling plant in §5 as DC 13 S2's UX GO has it, and the card showing PUE and cooling as derived and read-only with "Set by the cooling plant in Assets & sizing ›". The relay read "DC 13 S2 lands in that card": that reading went back to the owner through the coordinator, and a ruling that moves the plant fields into §4 re-plans S2 and amends 05 | 05a, 05, 12 |
| **DC-COH-D2** | (a) One home for backup and power architecture: §5 Assets & sizing; Grid study keeps the assessments with "Set in Assets & sizing ›" | 16, 12 |
| **DC-COH-D3** | (a) One "Grid connection" verdict with one count: inputs in §3, the scorecard as the deep view, the PCC checks as its after-run rows, TRGC as a tab shown only with SAGC | 07, 07b |
| **DC-COH-D4** | (a) The study chain as a stage stepper at the head of §10 Results; the study basis stays in §8 | 01, 17 |
| **DC-COH-D5** | (a) The front and the business case start from Guided: the front from its §10 tile, the business case from a revenue-model choice in §7 (DCBC-SCOPE-1) | 02, 11, 11b |

The options as they were put to the owner follow.

**D1. Where do the data-centre inputs live after creation?** Today they are asked in the create form, then are only on the it_load drawer, and some cannot be changed at all.
- **(a) A "Data centre" card in §4 Loads, in both modes (Recommended).** It holds IT per phase, workload, critical share and PUE, and shows cooling as derived. With the DC 13 S2 cooling plant on, PUE and cooling are read-only there with "Set by the cooling plant in Assets & sizing ›", as S2's approved shape has it: the plant stays in §5. The create form shrinks to template and location. One home for the load, editable any time, mirroring Expert, with no re-plan of S2.
- (b) Keep the create form as the editor and add "Edit data-centre set-up" in §4 that reopens it. Less work; the form stays a modal outside the section flow.
- (c) Leave as is and only add help text. Cheapest; the inputs stay create-only and scattered.

**D2. One home for backup and power architecture?** Today: create form, Guided §5, Expert §8 Grid study.
- **(a) §5 Assets & sizing in both modes (Recommended).** Backup is what gets sized. Grid study keeps only the assessments (backup proof, intent comparison) with "Set in Assets & sizing ›".
- (b) §8 Grid study in both modes. Groups backup with the island study; Guided §5 then shows a read-only line.
- (c) Leave the three homes, synced. No move; users still meet it three times.

**D3. Grid readiness, grid checks, grid compliance: one surface or three?**
- **(a) One "Grid connection" verdict with one count (Recommended).** Inputs in §3. The scorecard is the deep view, the PCC grid checks become its "after the run" rows, and TRGC compliance is a tab shown only with SAGC. Every summary (Guided §3, Results Summary, §10 grid checks) reads the same count.
- (b) Keep three panels but one shared count and one word map. Smaller change; the user still opens three places.
- (c) Leave as is. Three counts keep disagreeing.

**D4. How does the study chain sit in the workflow for the staged template?**
- **(a) A stage stepper at the head of §10 Results that reads §1–§9 (Recommended).** The study basis stays in §8. SC#36 and SC#37 build into it. One design, one set of inputs; the chain is how the results are produced and reported.
- (b) A separate Guided flow (`dc-study-chain`) that replaces the 10-section rail for this template. Matches the harness flow but breaks the one-order rule, and inputs get a second home.
- (c) Expert-only workspace (SC#37), with Guided keeping hub-design. Simplest; Guided users never see the chain the template is for.

**D5. Front and business case in Guided?** Both are "Open in Expert" today.
- **(a) Start both from Guided §10 with defaults (Recommended).** The front from its tile; the business case from a "Pick a revenue model" choice in §7 (preset GPU cloud or colocation), per DCBC-SCOPE-1. No forced mode switch.
- (b) Keep them Expert-only, with a cross-mode link that sets the Back pill. Honest; Guided stops short of the owner's core ask.
- (c) Front in Guided, business case Expert-only.

## Issues and build order

Every issue is `ready-for-agent`; a "·" names what blocks it. Each is one feature and one PR within PR-SIZE-1. C#01, C#02 and C#14 are GK A engine bugs.

```mermaid
flowchart LR
  i01[01 chain on multi-period] --> i17[17 chain stepper in Results]
  i02[02 front island_refused] --> i11[11 front from Guided]
  i04[04 one Run] --> i11b[11b business case in §7]
  i05a[05a DC load patch keys] --> i05[05 Data centre card §4]
  i05 --> i12[12 create-only fields]
  i16[16 Backup and power card §5] --> i12
  i07[07 one count · SCR · limit rows] --> i07b[07b Grid connection surface]
  pr2533[#2533 basis writes] --> i13[13 basis limits follow grid code]
```

**Waves.**
1. Engine first, in parallel: 01 and 02 (GK A), 04 (GK B), 14 (GK A). They unblock the views that read their results.
2. Independent, in parallel: 05a, 06, 07, 16, 03, 08, 09, 15. File overlap to watch: 03 and 08 both touch `ResultsCard.tsx`; build them one after the other.
3. After their blockers: 05, 07b, 11, 11b, 17, then 12 (it touches the create form after 05 and the §5 card after 16), and 13 once #2533 merges.
4. Last: 10, the wording sweep, so it covers the text the other issues add.


| # | Title | Status · blocked by | Review | Size |
|---|---|---|---|---|
| [01](issues/01-stress-bundle-refuses-multi-period.md) | Study chain and "Three futures" fail on the staged template | ready | GK A | M |
| [02](issues/02-front-island-refused.md) | The front fails on both DC templates (`island_refused`) | ready | GK A | S |
| [03](issues/03-one-reliability-verdict.md) | One reliability verdict that agrees with its tiles | ready | GK B + UX | M |
| [04](issues/04-one-run-feeds-grid-checks-and-investment.md) | The Guided study solve is not seen by the grid checks or the investment case | ready | GK B | M |
| [05a](issues/05a-dc-load-patch-keys-and-read-route.md) | Data centre card backend: patch keys and read route | ready | GK B | M |
| [05](issues/05-dc-load-card.md) | A Data centre card in §4 | ready · 05a | UX | M |
| [06](issues/06-one-site-location.md) | One site location feeds buses, time zone and ambient | ready | GK B + UX | S |
| [07](issues/07-one-grid-connection-count.md) | One grid-readiness count, one SCR, one connection-limit row | ready | GK B + UX | M |
| [07b](issues/07b-grid-connection-verdict-surface.md) | One "Grid connection" verdict surface | ready · 07 | UX | M |
| [08](issues/08-one-cost-per-basis.md) | One cost figure per stated basis; canvas results overlay | ready | UX | M |
| [09](issues/09-commercial-units.md) | Commercial section: one unit for rates, one inflation | ready | UX | S |
| [10](issues/10-dc-wording.md) | Data-centre wording sweep | ready | UX | S |
| [11](issues/11-guided-dead-ends.md) | Guided dead ends: the front, the study-basis link, assistant buttons | ready · 02 | UX | M |
| [11b](issues/11b-business-case-in-guided.md) | Business case from Guided: a revenue model in §7 | ready · 04 | GK B + UX | M |
| [12](issues/12-create-only-dc-fields.md) | Create-only DC fields: compute, candidates, layout | ready · 05, 16 | GK B + UX | M |
| [13](issues/13-basis-limits-follow-grid-code.md) | Study-basis grid limits follow the grid-code profile | ready · #2533 merged | GK A | S |
| [14](issues/14-fmea-delta-eue-scale.md) | FMEA ΔEUE larger than the year's energy | ready | GK A | S |
| [15](issues/15-dc-route-noise.md) | 409/404 on every load of a DC project | ready | GK B | S |
| [16](issues/16-backup-and-power-card.md) | One "Backup and power" card in §5 | ready | UX | M |
| [17](issues/17-study-chain-stepper-in-results.md) | Study chain: a stage stepper at the head of §10 Results | ready · 01 | UX + GK B | M |

Known and cited, not re-filed: R#01a/b/c (front in chat), R#05b/e, R#06 (demand-vs-energization; the chart exists in Expert and §3), R#07, R#08, R#10, R#11, R#12, R#13, R#14b, R#15, R#16; SC#01c, SC#06b, SC#07, SC#09, SC#18, SC#27, SC#30, SC#36, SC#37, SC#46b, SC#64 (DC CO₂ goal infeasible); BC#02–07 are superseded by `.scratch/business-case`.

## Skipped and risk

- Not run: island cost study, Sequential Monte Carlo, planning loops, intent comparison, the .docx report and the export files. Their own failures are unknown; the front and the chain were blocked before they could reach them.
- The campus draft 422 during "Run grid checks" was not traced to a cause; C#04 asks for it.
- No input was edited after a solve, so whether each panel turns "Out of date" correctly is untested beyond the investment case's false "Out of date".
- The assistant paths ("Fix with the assistant", "Let the assistant do this") were not walked: no API key.
- The walkers' projects and three "-future-N" forks remain in the local dev workspace only.
- Shots are light for every step and dark for the key ones (create form, connection, assets, goal, results, grid checks, readiness, front, futures, study basis), not dark for all.
