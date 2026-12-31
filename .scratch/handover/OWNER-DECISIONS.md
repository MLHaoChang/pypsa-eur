# Owner decisions

The full text of each row is in `docs/agents/owner-decisions.md`. The newest 59 rows are still in #3623: `git fetch origin claude/coordinator-v101-1797883957`, then `git show 60c4a92d:docs/agents/owner-decisions.md | grep -F '| KEY |'`. Rows marked † are newer still and get into the next documents PR; their text here is what counts until then. **If this page and the row differ, the row counts.**

906 rows exist on that version, 3 later. Below are the ones that bind the work now, by subject; at the end the older ones by key.

## Open: waits for the owner

- **The new page design is NOT approved.** Three readers must approve first (DESIGN-SEND-1): a beginner in Guided, an engineer in Expert, a first-click test with at least 9 of 10. In the third round none of them approved. Tasks 13 to 17 and part of 24 must not start before the owner's yes.
- The other decisions that are coming, each with what it needs first: `MASTER-STATUS.md`.
- IRR-NOTE-1 has a limit chosen overnight that the owner has not confirmed yet.

## What nobody may do without the owner

- change who drives the work, start another tool as driver, or stop the running sessions
- let a result move for users of a template without a before and after table the owner has seen
- merge a change to merge rules, build files or agent instructions without a yes to its exact version
- start pages before the design is approved; drop a function or an input (NOTHING-LEFT-OUT-1)
- spend money, use or create a key, change permissions or settings, delete what others made, send anything outside
- put restricted figures, client names, private data or open security faults into this public repository
- write new code to repair old projects (OLD-PROJECTS-1), report faults to other projects (UPSTREAM-1)

## Priorities, in this order

1. Serious calculation errors and checks that can pass wrongly.
2. Finish and land open changes (FINISH-FIRST-1).
3. The integrated design for all templates, in the order of `../integrated-tool-2026-12-31/plan.md` (ONE-PLAN-1).
4. The new pages, once approved. 5. New templates, assistant's larger features, proof. 6. The owner's own review of all inputs (PARAM-REVIEW-1).

## The main idea and how exact the tool must be

| Row | Decision in short |
|---|---|
| INTEGRATED-DESIGN-1 | The same chain everywhere: reliability without upgrades, then the investment that reaches the goal within the limits, then grid checks of exactly that design |
| ALL-TEMPLATES-1, GENERIC-1 | Every template follows it, with the same generic code |
| ACCURACY-FIRST-1, RUNTIME-24H-1 | Correct before fast; simplify only when data are missing or the run would take over 24 hours. Up to 24 hours for the whole chain is fine |
| INTEGRATED-GOAL-1, GOAL-COST-CO2-1, RELIABILITY-OPT-1 | The goal is set in Guided or Expert; cheapest purchase by default, lifetime cost as an option; technology costs that fall over time and CO2 targets belong to it |
| BASELINE-1 | 'Without upgrades' = what the site has, plus what it needs to serve the load when nothing fails |
| RELIABILITY-NETWORK-1, REL-NET-DATA-1, REL-NET-UNJUDGED-1, REL-NET-NOMODEL-1, REL-NET-REDISPATCH-1 | Each outage state is judged by load flow: acceptable, not acceptable, not judged. Not judged raises the bad end; no current electrical model means never 'validated' |
| VALIDATED-1, GOAL-REACHED-1 | 'Reliability goal reached' for the reliability part; 'validated' only for the full integrated run, with the leftover effects named beside it |
| SWITCHING-1, SWITCHING-2, SWITCHING-3 | Switching to spare parts counts; switches can fail; switching time counts for load without a UPS |
| STAGE-GOAL-1 | Every stage of a project must reach the goal |
| PRODUCT-GOAL-1, LATE-DELIVERY-1, HYBRID-GOAL-1 | Product sites: 99 % of the contracted yearly amount, made up within a month; hybrid plant 97 % of its energy; both marked assumed |
| ZERO-SHORTFALL-1, LOOP-MET-1, LOOP-SIZE-DOWN-1 | A pass only if proven; a met goal changes nothing, a cheaper plan is offered |
| BATTERY-RELIEF-1, BATTERY-RELIEF-2, BATTERY-RELIEF-3 | A battery relieves an overload only with a stated automatic control |
| BOARD-SPLIT-1, UNIT-TRIP-1, IMPORT-AFTER-LOSS-1, FIXED-RESERVES-1 | Split switchboards for any site; the loss of one unit decides; after a loss the rating limits the import |
| STAGED-AC-1 | Load flow on every stage (task 26) |
| FUEL-TANK-1, FUEL-TANK-2, FUEL-TANK-3, FUEL-HOURS-1, FUEL-DELIVERY-1 | Tank size is an input; an assumed tank is named in the result; 72 h delivery on grid sites, off-grid sites must enter it |
| DC-GAS-SOURCE-1, DC-GAS-SOURCE-2, GAS-TANK-PRICE-1, GAS-TANK-LIFE-1, GAS-CONTRACT-1 | Gas by pipeline (default) or tank; gas that may be cut is no backup |

## Years, time and the check before a run

| Row | Decision in short |
|---|---|
| SOLVE-YEARS-1, SOLVE-YEARS-2, SOLVE-YEARS-3 † | The user chooses: all years together, stage by stage, or stage by stage with a look ahead; the aim is that all engines work with each. All years together stays the default until the owner has seen time, memory and cost of the three |
| PRE-RUN-CHECK-1, PRE-RUN-CHECK-2 † | One check of all engines before a run: missing stops, unusual warns. One button confirms all unusual values; the result names them |
| FINAL-SETTINGS-1 | One page 'Calculation settings' before Calculate, in both modes |
| FULL-YEAR-1 | A full year wherever the run stays under 24 hours; fewer hours only as a marked preview |
| GROWTH-PATH-1, GROWTH-STEP-1, LOAD-SPLIT-1 | Growth between the years: steady, slower, faster or in steps; a yearly total is split over the loads, with a picture |
| STEP-1, STEP-AVERAGE-1 | Series hourly to yearly or flat; averaging keeps uploads unchanged and gives peaks a note |
| SCENARIO-TREE-1, SCENARIOS-1 † | A tree of scenarios; all filled in once, calculated together and compared (tasks 104 to 112) |
| LEGACY-1, EXISTING-SITE-1 | Existing equipment is modelled truly: retire, replace, convert; every template can start from a site that exists |
| CARRIER-FLEX-1 | Any energy type and product in every template |
| SITE-AREA-LIMIT-1, AREA-FOLLOWS-1, ASSET-SPACE-1 | Site area is a soft limit with a margin; space per unit from default data, changeable |

## Money

| Row | Decision in short |
|---|---|
| REAL-RATE-1 to REAL-RATE-4, MONEY-YEAR-2, MONEY-YEAR-3 | Sizing and finance use the same real rate; costs of different money years are converted, marked assumed |
| END-VALUE-1 | Remaining years count at the real rate; the value without end value always beside it |
| AGEING-COST-1, AGEING-COST-2, AGEING-COST-3 | Ageing of solar and wind = difference of a second solve with aged output on both sides. New figures seen and approved (#3560; now reworked for speed) |
| CASE-EXISTING-1, CABLE-NEW-1, CABLE-NEW-2, HUB-FC-1 | Only added size is charged; an overloaded cable without a statement: its replacement is charged, and the line says so |
| STUDY-LCOE-1 to STUDY-LCOE-3, BC-LCOE-1, BC-LCOE-2, REAL-LCOE-1 | How cost per MWh is counted and when it says 'not established' |
| CO2-TOTAL-1, CO2-REMOVAL-1 | CO2 cost inside the total; removed CO2 earns nothing by default |
| DEMAND-YEAR-1, FUEL-RATE-1, GRID-PRICE-1, CONTRACT-ONCE-1, CONTRACT-START-1, CLOSE-YEAR-1 | Demand charges scaled to 12 months; fuel growth; contracts counted once and from the plant's year |
| SIZE-CONTINGENCY-1, SIZE-TAX-1, LIFETIME-LINE-1, IRR-NOTE-1, OPEX-ONE-1 | Sizing before tax with reserve; one operating cost; note on a very high return |
| FAILURE-COST-1, MISSED-HYDROGEN-1 | Cost of a failure asked in the user's unit; a missed kg of hydrogen costs the bought price with CO2 plus a fifth |
| HYBRID-FIGURES-1 | Inputs of the hybrid example stay as they are |

## Grid checks

| Row | Decision in short |
|---|---|
| ISLAND-FREQ-1, ISLAND-HOURS-1, ISLAND-IDLE-1, OFFGRID-DIESEL-1, GRID-DIESEL-RUNNING-1 | Every hour is judged; only running diesels count |
| RESERVE-TIME-1, MG-REPAIR-1, MG-REPAIR-2, ROCOF-WINDOW-1 | Battery reserve time and the repaired microgrid examples |
| LOAD-PF-1 to LOAD-PF-5 | Power factor by kind of load, assumed until typed; the load's card wins |
| MOTOR-RANGE-1, MOTOR-RANGE-2, CABLE-TEMP-1, CABLE-80-1 | Fault current with a low and a high end; cables at 80 % |
| BAY-1, BAY-GRID-1, BAY-RATING-1, BAY-RATING-2, SWITCHGEAR-FIGURES-1 | One switchgear bay per feeder, 1,250 A changeable; new figures approved |
| CAP-RESERVE-1, CAP-RESERVE-2, REACT-ROW-1, FILTER-LEVEL-1, FILTER-LIMITS-1 | Reactive power and filters: judged on the site's own study; unknown fault level = not judged |
| INPUT-ASSUMED-1, SAGC-ASSUMED-1, SOURCE-FLAG-1 | A pass on assumed values says so; every value shows where it comes from |
| GOVERNOR-1 | PSS/E files hold a governor only from a published, tested source |
| CUTS-CHEAPEST-1, CUTS-OLD-1, ONE-TRAFO-1, APPLY-LOSS-1 | Load cuts: cheapest set, old ones marked |

## Library and sources

| Row | Decision in short |
|---|---|
| LIBRARY-DATA-1, LIBRARY-REGION-1, LIBRARY-FALLBACK-1 | Review for accuracy and completeness; US and Europe first; a worldwide value where a region has none, named on the page |
| LIBRARY-CITE-1, LIBRARY-INTERNAL-1 | Single figures from public reports with source and year. Restricted sources never in the public repository |
| LIBRARY-FAILURES-1 | Newer failure data; the breaker and cable figures of the grid operators only in the private organisation library. Never add them to Git |
| OUTAGE-DATA-1 to OUTAGE-DATA-7, ASSUMED-RANGE-1 | Published failure data with a good and a bad case. -5 replaces the single transformer figure of -2 and -4; -6: the worst reported case decides |
| LIBRARY-PRICE-PATH-1, LIBRARY-YEARS-1, LIBRARY-SOURCES-1, LIBRARY-SOURCES-2 | Prices over the years as pictures, several projections to choose from |
| LIBRARY-ENERGY-PRICES-1, LIBRARY-OUTLOOK-1 to LIBRARY-OUTLOOK-4, LIBRARY-DANISH-1 | Gas, CO2, power: futures to 2029, Danish value 2030, TYNDP mainly after; CO2 and power after 2030 = middle of both |
| LIBRARY-BATTERY-1 to LIBRARY-BATTERY-3, LIBRARY-ELECTROLYSER-1, LIBRARY-GAS-ENGINE-1, LIBRARY-TRAFO-1, LIBRARY-THREE-VALUES-1, TRAFO-PRICE-1, TRAFO-PRICE-2, ENGINE-PRICE-1 | The agreed values; read the row before you change one |
| LIBRARY-US-CO2-1, LIBRARY-US-DUTY-1 | US grid CO2 without the 2024 plant rule; solar duty counted, battery duty not |
| LIBRARY-DESIGN-1 | The library gets the new design, with the assistant |

## Pages and design

| Row | Decision in short |
|---|---|
| SIMPLE-UI-1, EXPERT-WORKBENCH-1, ONE-STYLE-1 | Guided simple with details on demand; Expert an engineering workbench; one style. Replaces the dense look DENSITY-1 |
| NOTHING-LEFT-OUT-1, MODES-CHECK-1, FUNCTION-LIST-2, REVIEW-FIRST-1 | No function or input that changes a result may be lost; each has its place in Guided and in Expert |
| DESIGN-SEND-1 | The owner gets the clickable design only after three readers approved it |
| PERSONAS-1, PERSONA-EXPERT-1, PERSONA-GUIDED-2 | The two readers: an expert of their own industry (Guided), a power system modeller (Expert) |
| GUIDED-PATH-1, STEP-ORDER-1, PROGRESS-1 | Guided leads through all steps in a fixed order; progress in the side list only |
| STRUCTURE-1, EXPERT-TERMS-1, LANGUAGE-1, PHONE-1, THEME-FIRST-1 | Plain words, term in brackets in Expert; English, ready for more; phone only reads results |
| SITE-BUILD-1, SITE-VIEWS-1, VIEW-ROLES-1, ONE-SITE-1, ASSET-CARD-1, ASSET-EDIT-1, SERIES-FROM-VIEWS-1, SITE-MOVE-1 | Diagram, map, site plan and 3D are four views of one site; click a unit to see and change it |
| MODELS-3D-1, MAP-PARTS-2 | Realistic models first, then own models, clear view, cables, results in the picture |
| TIME-SERIES-1, LOAD-CURVE-1, VISUAL-INPUT-1, INPUT-PURPOSE-1, IMPORT-1 | Every series can be generated or uploaded; inputs of many values are pictures; the page says why it asks |
| STAY-ON-PER-LOAD-1, GUIDED-NETWORK-1, ARRIVALS-1, MICROGRID-START-1 | Must-stay-on per load; busbars in Guided; needs made from arrivals; one microgrid card |
| RESULT-REDESIGN-1, RESULT-PAGE-1, GOAL-CURVE-1, UX-CLEAR-WAY-1, UX-EASIER-1, DESIGN-NEXT-1, DESIGN-ADD-1 | Answer first, then site, then details; red only for actions |
| NAME-1 | The tool is called GridSpine everywhere |
| HINT-CUSTOM-1 | Wording of one hint in the assistant's settings |

## Templates

| Row | Decision in short |
|---|---|
| TEMPLATE-MERGE-1 to TEMPLATE-MERGE-3 | One template per kind of site, one calculation path for all; a template is only a changeable starting point |
| NEW-TEMPLATES-1, PORT-TEMPLATE-1, PORT-TEMPLATE-2, NEW-PLACES-1 | New: port, industrial plant, truck charging; sourced figures first (tasks 69 to 71) |
| SITE-EXAMPLE-1 to SITE-EXAMPLE-3, TEMPLATE-PICTURES-1, TEMPLATE-PICTURES-2, H2-PICTURE-1, TEMPLATE-LINK-1 | Realistic example sites and pictures |

## Assistant

| Row | Decision in short |
|---|---|
| ASSIST-EVERY-STEP-1, ASSIST-LOOK-1 | Help in every step, both modes; own look |
| AI-EXPLAIN-1, AI-REACH-1, AI-BRIEF-1, AI-SECOND-LOOK-1 | Explain a result, ways to the goal, start from a brief, second look (tasks 66 to 68) |
| RUN-MODEL-1, RUN-COST-1, MEMORY-MODEL-1, PROFILE-DELETED-1 | Background runs use the chat's model and stop without a known price |
| ASSISTANT-TEST-1 | Tests with a paid model are allowed within a limit the owner knows. Ask before spending |

## Reviews, tests, batches

| Row | Decision in short |
|---|---|
| GATE-FILES-1, GATE-FILES-2, TEST-REVIEW-1, SECURITY-ASK-1 | Which reviews a change needs |
| APPROVAL-CARRY-1 | When an approval stays good. Replaces OK-FRESH-1 |
| RENEW-PART-1 | Was tried and **is not in use** (owner, same day: keep it aside) |
| MERGE-ONCE-1 | Take master or a batch in once, just before landing |
| BATCH-TEST-1, BATCH-SIZE-2, BATCH-FRESH-1, SAME-TREE-1, CI-FULL-1, OWN-RUNS-1, MASTER-RUN-1, RUN-CANCEL-1 | Batches and full tests |
| TEST-WORKERS-1 | #3603 exactly at a4c3cfba is approved |
| FINISH-FIRST-1 | Finish open changes before new packages |
| ORG-MERGE-LEAD-1 | The merge lead merges, under the coordinator |
| OUTSIDE-CHECK-1, OUTSIDE-CHECK-2 | Comparison with outside tools: two packages now, the rest later |

## Way of working and handover

| Row | Decision in short |
|---|---|
| ONE-PLAN-1, START-EARLY-1 | One plan, nothing twice, nothing reverted |
| HANDOVER-1, HANDOVER-2, HANDOVER-3 | All context in Git, kept current; held-back notes in a private repository; another tool drives only when the owner says so, one leader at a time |
| CODEX-OFF-1 | 18 December: the two tasks then with Codex were taken back. HANDOVER-1 opens the way for a takeover, it doesn't give those two out again |
| OLD-PROJECTS-1 | No users yet: no new code to repair old projects; old results are still marked out of date |
| PARAM-REVIEW-1 | The owner reviews every input after the engines and the design are live |
| OLD-PRS-1, UPSTREAM-1 | Old PRs: check, then close, keep the branches. Don't report faults to HiGHS or PyPSA for now |
| NIGHT-1, AWAY-1 | 23:00 to 10:00 the owner's time (UTC+8): go on with the recommendation if a critical reviewer agrees; the rest waits |
| PERM-1 | New permissions and denied actions always go to the owner |
| SAGC-1 | A confidentiality rule: cite only public grid code and generic engineering, never a client |
| PACE-1, USAGE-FULL-1, FABLE-LOW-1, SONNET-NEXT-1, COMPACT-ALL-1, QUIET-NEWS-1, ARCHIVE-AUTO-2, ORCHESTRATE-ONLY-1, FILL-PLACES-1 | About Claude's sessions only |

## Replaced

| Old row | Replaced by |
|---|---|
| DENSITY-1 | SIMPLE-UI-1 (the dense look stays on today's pages until each is rebuilt) |
| OK-FRESH-1 | APPROVAL-CARRY-1 |
| RENEW-PART-1 | nothing: tried and set aside |
| MAP-PARTS-1 | MAP-PARTS-2 |
| ISLAND-DATA-1 | ISLAND-DATA-2 |
| OUTAGE-DATA-2, OUTAGE-DATA-4 (transformer figure) | OUTAGE-DATA-5 |
| TRAFO-PRICE-1 (63 and 80 MVA wait) | LIBRARY-TRAFO-1 |
| LIBRARY-ENERGY-PRICES-1 (one outlook for all) | LIBRARY-OUTLOOK-1 to -4 |
| LIBRARY-OUTLOOK-1 for CO2 and power after 2030 | LIBRARY-OUTLOOK-3, -4 |
| ASSUMED-RANGE-DOCCAP | DOCCAP-6000 |
| USAGE-PRIO-1 and START-EARLY-1 (stop at 80 %) | USAGE-FULL-1 |
| BUILDERS-…, CAP-… (all) | BUILDERS-OPEN-1 |
| FABLE-NEVER-1 | suspended by FABLE-OK-1, narrowed by FABLE-LOW-1; SONNET-BUILD-1 replaced for new sessions |
| ARCHIVE-AUTO-1 | ARCHIVE-AUTO-2 |
| COORD-CTX-1 | COORD-PERM-1, COMPACT-ALL-1 |
| IEEE-SAVED-1, WEAR-OLD-1, CRIT-LOAD-1 (parts not built) | OLD-PROJECTS-1 |
| TEMPLATE-MERGE-2, DESIGN-NEXT-1 (dates after 5 January) | ONE-PLAN-1, START-EARLY-1 |

## All other rows, by month

Details of single features, mostly built. Look the key up before you change what it names. Rows about the number of builders, dashboards or permissions concern Claude's sessions only.

**2026-12** (192): PERM-SHOTS-1, TL-SHOTS-ONCE, TL-SHOTS-12, SC07-ADOPT-1, TE58-ORDER-1, AA39-ROLLBACK-1, SHOTS-SMALL-1, ROUTINE-AUTO-1, RETRO-TOKENS-1, EC10-DOCCAP, CAP-8-1, DC-CHAIN-SCOPE, DC-CHAIN-D1, DC-CHAIN-D2, DC-CHAIN-D3, DC-CHAIN-D4, DC-CHAIN-D5, DC-CHAIN-D6, DC-CHAIN-D7, DC-CHAIN-D8, DC-CHAIN-ADD-1, DC-CHAIN-SCGT, DC-CHAIN-D4-RAMP, FILL-1201, TRIAGE-1201, PR2218-SQUASH, GC-32-PARITY, DC43-METRIC-1, DC45-DEGR-ON-1, PR-SIZE-1 #2361, CQ-2361, DC07-FLOORS-1, SCUC-CHAT-1, CQ-2361-DISMISSED, GR08-EXPORT-1, CAP-2-1, DASH-6H-1, CAP-5-1, GR11-ROUND-1, CAP-HOLD-CI-1, CI-TRIM-1, CAP-5-ACTIVE-1, AA37-MULTIPERIOD-1, DC14-DU-1, THEME-SHOTS-1, BUILDERS-8-1, WALK-E2E-1, DC12-Q-1, KEY-2, GK-ROUTE-1, GRID-04, GRID-04a, GRID-04b, RPT-04, RPT-10, FP-OLD-1, BUILDERS-10-1, RPT-08, DC40B-BASIS-1, AA42-B-1, RPT-09-BTN, RPT-09-SNAP-1, DC-COH-D1..D5, DC-COH-D1-COOL, GRID-04-ARCH, THREE-FUTURES-WEEK-1, KEPT-EXPORT-ROWS-1, DCBC-REV-PRICE-1, DC-STUDY-RUN-1, COH19-SPLIT-1, YAML-DEP-1, TE52-RARE-1, PRICE-TILE-1, BUILDERS-6-1, TZ-DEP-1, DCCOH19B-Q7-1, TZ-PIP-1, DCCOH03-Q3-1, RETRO-1215-1, UXRULES-BPBR-1, DC72-POINTER-1, 17D-COPY-1, K6-PARTIES-1, EH29-FEEDER-1, 17D-COPY-2, K6C-LEASE-1, DC40C-RAMP, LG01-R1, LG20-CLEAR, LG05-NBS109, LG08-PILOT, LG14-COMSTOCK, LG05-SIMBENCH, LG04-NEXT, LG08-LIANDER, LG13A-GRIDRATE, LG11-CAISO, LG11-CAISO-CLEAR, LG12-LBL, LG09-LIPA, SCU05-TEXT, LG15-DEA, REGISTER-OVERLAP-1, SCU15D-SCOPE-1, LV10-COMM-1, LV10-RELIAB-1, LG21-DEFAULT-1, SCU05-CTKWH-1, DC27-SCOPE-1, RETRO-1222-1, BUILDERS-16-1, MODEL-SPLIT-1, E2E-AUDIT-1, PLAN-REVIEW-1, GRIDSPINE-REVIEW-1, ARCHIVE-CLEAN-1, COORD-TOP-1, COORD-PERM-1, ROLE-TITLES-1, REVIEWER-PER-PR-1, CLEANUP-SCRIPT-1, BUILDERS-20-2, FIX-FIRST-1, EQUIP-SCHED-1, CAMPUS-DEPR-1, IPP-BATT-1, RERUN-3044-1, EXPERIENCE-1, STAGED-OUTAGE-1, REAL-GRID-DYN-1, GRID-FEEDBACK-1, FABLE-NEVER-1, MEMBER-LOCK-1, BUILDERS-25-1, CHAT-COPY-1, REVIEW-EFFORT-1, REVIEWERS-OPEN-1, OK-FRESH-1, ONE-PROCESS-1, FINGERPRINT-1, POLL-1, BUILDERS-OPEN-1, ARCHIVE-AUTO-1, SERVER-GROW-1, DATA-ANSWER-1, DC-FORM-1, OWN-CHARTS-1, EXT-TOOLS-1, CAMPUS-NEW-UNIT-1, CAMPUS-NEW-UNIT-2, CAMPUS-RATING-1, ENGINE-CHECK-1, ISLAND-DATA-1, ISLAND-DATA-2, STAY-OPEN-1, CAMPUS-DEPR-2, WEAR-OLD-1, CRIT-LOAD-1, MILP-FRESH-2, IEEE-SAVED-1, CFE-H2-1, CFE-BATTERY-1, DESIGN-QUEUE-1, DATA-SOURCE-1, BATTERY-FAIL-1, COOLING-CRIT-1, OUTAGE-SPREAD-1, PROOF-SPARE-1, MG-TEMPLATE-FAIL-1, CASE-TARGETS-1, BATTERY-RESOLVE-1, ASSUMED-RANGE-DOCCAP, SECOND-ENGINE-1, SECOND-ENGINE-LEAD, SECOND-ENGINE-SHORT, GAS-PRICE-ANCHOR-1, MARGIN-HOUR-1, STACK-RUN-1, SONNET-BUILD-1, STACK-RUN-2, OK-3303-1, FEW-MESSAGES-1, COMPACT-TRIAL-1, DOCCAP-6000, SEA-CABLE-1, USAGE-LAST-1, USAGE-PRIO-1, TEST-TIME-1, USAGE-ORDER-1, MAP-PARTS-1, END-TO-END-1, FABLE-OK-1

**2026-11** (267): RESUME-1, AS10-SPLIT-1, SUPERAGENT-1, PACE-FULL-1, FILL-10-1, AS11B-RVC-1, AS10-AUTONOMY-2, STRAY-ARCHIVE-1, FILL-10-2, FILL-10-3, FILL-10-4, SPLIT-COST-1, SC03-D07-1, SHOTS-1040-1, D07-ACCEPT-1, CLEAR-SETTINGS-1, LC40-SPEC-1, SITE3D-FOLLOW-1, LC40B-SCOPE-1, FILL-10-5, HARNESS-970-1, SH04-OPEN-1, CHAT-DATA-SPEC-1, SH21-ACCEPT-1, LOAD-SHAPE-1, LC40C-OPEN-1, FILL-10-6, MAX-BUILDERS-1, SH-TOOL-COSTS-1, SH21-SPLIT-1, RUFF-GUARD-1, CQ-1100, GK-DOCS-1, AS19-POINTER-1, FILL-10-7, AA-V1-CHANGE-1, AA-A04-REVIEW-1, AA02-SCOPE-1, SH21C-DESTRUCTIVE-1, FILL-11-5, AA12-CODE-1, FILL-11-6, SH21D-NOTICE-1, FILL-11-7, FILL-11-8, G2P-15-DOCCAP, SOLVE-PKG-1, AA-FILL-1, AA-FILL-2, AA04-FREEZE-1, AA03-FREEZE-1, AA12-KIND-1, SH24-CAP-1, RP04-UNDO-1, Q-CL-1, Q-GS-1, Q-SS-1, FLAKE-WAIVER-1154, Q-RP-14, Q-RP-15, Q-RP-16, Q-TC-2, GK-RULES-1106, ARCHIVE-PERM-1, RETRO-SPEED-1, PR-SIZE-1, UX-RULES-1107, DC07-S4-1, AA05-FREEZE-1, UX-RULES-1107B, FILL-1107, G2P25-1, DC20-POINTER-1, LV14-OWNER-1, TCU06-AC-1, AA05-A46-SCOPE-1, GLE04-TRIAGE-1, SH07C-DRAFT-1, TCU04-REWORD-1, TCU07-TRIAGE-1, DC25-POINTER-1, WRAP-1, REVIEW-VERIFY-1, COPILOT-1, VISUALS-1, DASHBOARD-1, UI-MODERN-1, MEMORY-1, MEMORY-DREAM-1, COORD-DREAM-1, C1C9-FILE-1, DCBC-SCOPE-1, BC-ALL-1, BCA-SCOPE-1, LC14-R-1, FABLE-1, BUILDERS-13, UI-MODERN-2, AL8-H2-1, RETRO-1110, BUILDERS-15, TTP-1, START-TRIM-1, STRIP-GATE-1, GK-RULES-1363, 07F-OPEN-1, DOCS-CONN-OFF-1, GB-TAKEBACK-1, MODEL-MIX-1, LC43-COVER-1, CL02-RESEARCH-1, TRIAGE-3, HOLD-1111, FABLE-OUT-1, RP20-CHAT-1, LC43-ROWS-1, FABLE-NONE-1, SH12C-G6-DC-1, UM07-KIND-1, HOMER-GAPS-1, HOMER-LOADGROWTH-1, RENFRAC-ALL-1, AL04-FLIP-1, DC27-TTP-1, SH40-FREQ-1, SH41-OFFGRID-1, UM10-UNDO-1, LC48-SPLIT-1, SH44-EGRESS-1, UM04-PROGRESS-1, UM08-CHROME-1, HOMER-02A-DOCCAP, LC40-COUNTER-2, LV01-PROBE-LATER-1, CQ-695, RETRO-1113-1, LV01B-F1-1, SH40-BRIDGE, CLG03-SOURCE-1, SH40-BRIDGE-2, CLG03-SOURCE-2, Q-SS-2, HOMER-02B-DOCCAP, LC48C-ROLE-1, LC48D-REPAIR-1, LC48D-APPROVAL-1, LC48D-GOAL-1, LC48A-TTL-1, LC48B-STALE-1, LC48B-RESUME-1, CODEQL695-FIX-1, PERM-BLENDER-1, PACE-1117-1, LC48E-SURFACE-1, LC48F-REFUSE-1, SC06-CI-1, GC-SCOPE-1, GC-TEXT-1, GC-PACE-1, SH15-PF-1, SH15-SCOPE, BUILDERS-20-1, BURN-MAX-1, GKB2-1, BC15-BUILD-1, HOLD-1111-LIFT, RETRO-PAR-1, RETRO-FRAG-1, THEME-LIGHT-1, GC09-CHAT-1, THEME-SQUASH-1, GC04-CITE-1, TE2E-27-RUN-1, DASH-TASK-MOVE-1, TE2E-17-RUN-1, TE2E-20-EDIT-1, TE2E-16-PLAIN-1, PARALLEL-MAX-1, ISLAND-LINK-1, RETRO-CI-1, CI-SLOTS-1, TRIGGER-1, GR04-SHORTFALL-1, TE2E-10-OFFGRID-1, DGS-EXTRAS-DOCCAP, PERM-2, CI-PACE-1, CODEQL-ON-PRS-1, CREATE-TRIGGER-OK, TARIFF-1711-1, TE30-WORKBOOK-1, TE31-CI-1, AO02-LINK-1, SCU03-K1-1, BC20-TORNADO-1, GR08-BILL-1, PIO05-RULES-1, MAXIMIZE-1, E2E-DONE-1, SCU06-PLAN-1, SCU05-L15-1, SCU04-K4K5-1, PWS5-TE23-1, BC19-NPV-1, AO03-PAGE-1, CREATE-TRIGGER-OK-2, CI-1771-WAIVE-1, ROUTE-LEAK-WAIVE-1, ENTSOE-TOKEN-1, BRANCH-PROT-1, CREATE-TRIGGER-OK-3, PROBE-KEY-1, IMPORT-05-SCOPE-1, CODEQL-PATH-1, IMPORT-ZERO-RATING-1, TONNE-ASSETS-POINTER-1, E2E-WAIVE-1844, EXCEL-06-READY-1, SCU06-S2-HOME-1, PSSE-ZERO-COST-1, SCU06-CHAT-1, SCU06-K8-1..4, CAPACITY-RL-1, SWEEP-RECREATE-1, SHOTS-HOME-1, UX-RULES-1122, SWEEP-MOVE-1, RAW-NAMES-SRC-1, HOLD-NEW-1, IDLE-PAUSE-1, ROTATE-IDLE-1, HOLD-LIFT-1, IBA-02-QUEUE-1, RESERVE-SHOW-1, DRAW-FLOOR-1, AC3-FOLD-1, REFILL-7-1, TE2E-30-1, GR07-CHECK-1, DASH-ROUTINE-REBIND-1, TE2E-30-2, DC-REVIEW-PICK-1, DC-CAPACITY-1, DC-CAPACITY-2, DC03-GRIDCO2-1, PG13-STALE-1, DC09-HANDOFF-1, DC01-OUTAGE-1, GC03-SCORECARD-1, GKB2-RULINGS-1, GK-PREDECESSOR-RULES-1, AA10-PLAUSIBILITY-1, AA10-DOMAINS-1, STUDY-GATE-1, STUDY-GATE-1 scope, TE46-VERDICT-1, GC09-HARMONICS-1, LCOE-CAVEAT-1, TE0912-HORIZON-1, SH07G-POINTER-1, PVR05-OWNER-EMAIL-1, ARCHIVE-1, ROUTINE-REBIND-1, RP06-START-1, CAP-6-1, RETRO-2026-11-30, LV18-BOOT-1

**2026-10** (162): Q1–Q7, Q17, Q18, F1, macOS, CQ-466, W-kinds, W-readme, G1, G2, G3, G4, CER, T1, EU, Q-IPP6, R-1021, E1-stages, R-relay, Q-GS4, PACE, P2d-peak, GS-EU-pace, W3a-fu, RB-titles, RLR-527, PACE-2, UX-flow, SAVE-1, AMM-RETUNE, PM-558, RES-CARDS, CARD-WS, AI-558, RC1–RC4, AI-567, AI-567b, COP-1, USE-1, KEY-1, LIFE-CO2, PACE-3, PROF-II, SEC-599, ACPF-BUG, NAMING, RETURN-1, ROT-1, VERDICT-PR, OWN-PR, DSKILL-1, DENSITY-1, DSKILL-2, DSKILL-3, DSKILL-4, COORD-CTX-1, TARIFF-LABEL-1, SHOTS-KEEP, SHOTS-2, SHOTS-PUSH-1, BUDGET-1, MONEY-YEAR-1, D3-KEEP, G2P-Q15, G2P-Q16, G2P-Q17, DC13-SCOPE, G2P-17A-DOCCAP, DASH-ROTATE, USAGE-99, DRAFT-READY-1, LG-PLAN-1, DRAFT-711, ROTATE-DEPTH, MAX-OUTPUT-1, MERGE-AUTH-1, GK-SPLIT-1, VOICE-ORDER-1, E1D-IPP-1, MONEY-YR-01-OWNER, MONEY-YR-SEED-1, CODEX-711-OWN, 711-READY, SITE3D-NAME-1, MONEY-YR-01-APPROVE, USE-2, LC16-C-GO, VOICE-ORDER-2, USAGE-FREEZE-1, DC-SURFACE-1, SCORECARD-STALE-1, LV08-B-SPLIT-1, Q3-CARDS-1, USAGE-REVIVE-1, TOOLSEL-1, RATE-NO-PAUSE-1, RETRO-QUIET-1, RETRO-FRONTIER-1, DASH-2H-1, TOKENS-DAILY-1, RETRO-COST-1, TOKEN-MEASURE-1, PARALLEL-1, SITE3D-START-1, GRIDCODE-CHAT-1, TRIAGE-2, POLISH-P4P6, G2P-12-SPLIT, G2P-14-NOW, TSG-03-DONE, SH-1, SH-ENVELOPE-1, SH-RESEARCH-1, SH-PILOT-1, SH-FOLD-1, SH-RESEARCH-CAP-1, G2P-YEAR-PLAIN-LP-1, CODEX-S-R-1, CODEX-HOLD-1, CODEX-SCOPE-1, EFFORT-1, G2P-14-DOCCAP, RW-CHARTS-1, RW-TABS-1, RW-KPI-1, RW-PLAN-1, RW-SCEN-1, TSG05-OPEN-1, LC03-SCOPE-1, G2P-10-BUDGET-1, G2P-10-SUGGEST-1, RW-SCEN-2, LC03-ACCESS-1, G2P-10-E2E-1, LC-TRIAGE-2629, LV08-HOLD-1, LV08-SHRINK-1, RETRO-1029-1, CODEX-GB-SCHEMA-1, LC32-OPEN-1, POLISH-PW-1, EXPORT-INJECT-1, POLISH-PW-2, LC-VARIANTS-1, LC32-CLOSE-1, LC33-ROWS-1, AS-PROTO-1, AS-AUTONOMY-1, AS-NOUPS-1, AS-BUILD-1, ROTATE-TAIL-1, RW04-CRASH-1, SWISS-2025-1, ASK-CARDS-1, CAPACITY-FILL-1, LC40-COUNTER-1, AS02-WINDOW-1, AS11-SLICE-1, AS14-MAX-1, SWISS-SNAPSHOT-1, WRAP-UP-1, WRAP-AS14-1
