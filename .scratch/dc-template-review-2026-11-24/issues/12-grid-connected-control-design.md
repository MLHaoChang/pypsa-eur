<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 Design the grid-connected control strategy (GFM vs GFL from grid strength), not only the island

Status: done (slices 12a, 12b (#2685) and 12c (#2686) merged; follow-ups 22 and 23)
Blocked by: none (walkthrough cs/02 adds the Controls block to the asset form; this fills it with a design)
Source: DC template review 2026-11-24 (`../README.md`). Stage 8.
Severity: major
Model: opus. Review: GK A + UX.

## Problem

The control design that exists is for the island:

- `gridspine/static/gfm_tuning.py` (`recommend_gfm_settings`, `:190`) bisects one droop and one equivalent H per GFM converter on a one-bus frequency model (`gridspine/static/frequency.py:325`); served by `services/campus_island_tuning.py` and `/island/gfm-settings`.
- `gridspine/static/voltage_control.py` gives steady-state Q modes (q_fixed, pf, v_control, q_of_v) and the PoC P–Q chart (gc/02, done).
- The template's `island_config.json` fixes each unit's mode (BESS `gfm_droop`, PV `gfl_qu`).

Nothing decides, for the grid-connected case, which converters must be grid-forming and with what settings from the connection's strength: the SCR/ESCR study (DC 11) and the SSTI/UIF screens produce numbers, but no rule turns a low SCR (or a required inertia/fast-frequency service in the profile) into "these units GFM, these GFL, this current headroom, this PLL bandwidth bound", and no Guided step shows the choice.

## Acceptance criteria

- [ ] A control-strategy step reads SCR/ESCR at the PoC and per converter bus, the profile's required services (`_FREQUENCY_SERVICES`) and the island plan, and proposes per converter: mode (GFM/GFL), Q mode and droop, GFM droop/H range, current headroom, with each rule's source (generic engineering or the profile clause) shown.
- [ ] The proposal is applied with one action and written to the same place the island tuning writes; the exports carry it (10).
- [ ] Guided shows the proposal under Controls with plain words; Expert edits it (parity test).
- [ ] Dynamic confirmation stays in the external tools (GC-SCOPE-1); every row says "confirm in EMT/RMS".

## Likely files

`gridspine/static/gfm_tuning.py`, `voltage_control.py`, `pypsa-gui/backend/services/campus_island_tuning.py`, `services/adequacy/grid_readiness.py`, `frontend/src/pages/CampusIslandGfmSection.tsx`.

## Comments

Triage 2026-12-01: the SCR/ESCR-to-grid-forming/grid-following rule and thresholds are unspecified; needs a design-first spec before an agent can build.

**2026-12-08** Owner decision DC12-CONTROL-1: design-first. The agent drafts a spec with generic engineering thresholds and sends it to the owner; nothing is built until the owner signs off the thresholds.

**2026-12-08** Draft spec below (design only; nothing is built until the owner signs off the thresholds in "Owner questions").

**2026-12-09** Slice 12a plan: GK A gave GO with conditions A12-1 to A12-6.
- **GK A ruling (refines R5):** the rerun credits each GFM unit at its guaranteed minimum fault current `k_gfm_min`, not at `i_max`. This is the repo's min-case convention (`schema/island.py`, `island_sc.converter_k`). A unit without one is credited at 1.0 pu (ledgered as assumed). `i_max` (Q3) stays the proposed setting (R9) and does not drive the credit.
- **Build finding:** pandapower's IEC 60909 minimum case adds no sgen current-source term (IEC 60909-0 neglects converter infeed there). The credit is therefore the Type-A current-source term, solved on a max-case probe copy with the external grids' minimum short-circuit power, and added to the min-case S_k''. A same-bus unit credits exactly k·S_n. A remote one credits |Z_fj/Z_ff| of that, slightly optimistic because the probe uses max-case impedances (ledgered).
- A12-1: DC 11 is unchanged. `outage_fault_levels` with no `judged` and no `current_sources` returns the master output (digest test).
- A12-2: the credit probe works on its own copy, and the caller's net is unchanged (test).
- A12-3: a same-bus credit equals k·S_n to 1e-6. A remote credit is strictly between 0 and k·S_n and matches a hand-computed impedance ratio on a three-bus fixture.
- A12-4 (spec clarification of R5): the target is ESCR_eff >= 3 × 1.1 = 3.3, the 3 edge cleared by R1's near-edge margin, also with the largest GFM unit out. Tests run at 3.29 (GFM added) and 3.31 (none added).
- A12-5: the top-up adds one BESS at a time, largest first with ties broken by id. When all BESS are used without reaching the target, the row says "not reachable". The number of reruns is bounded (test).
- A12-6: with no rerun, only same-bus GFM is credited, and every row says "remote GFM not credited (no rerun)".
- **GK A review of #2460 (N1, N2):** the N-1 check takes the minimum ESCR_eff over each single GFM unit out, not only the largest unit. A small same-bus unit can matter more than a large remote one. R1's upper near-edge test is strict (value < edge × 1.1), so a bus at exactly ESCR_TARGET is met and not near the edge.

**2026-12-09** Slice 12b plan: GK B gave GO with conditions P1 to P7. Two named follow-ups:
- **12b-2 (GK A): the R5 rerun on a campus run.** 12b calls `propose(rerun=None)`, so only same-bus GFM is credited and every row says "remote GFM not credited (no rerun)" (A12-6). Wiring `control_strategy.strength_rerun` needs a driver beside `campus_study._gc03_strength`, which drops every sgen, while the rerun needs the GFM units in.
- **DC 10: the mode in DGS and the EMT pack.** The applied modes reach the PSS/E bundle (`campus_bundle`, `psse_pack.grid_following`) and the EMT workbook through the campus file's island blocks. `dgs_writer` and `emt_pack` carry no mode until DC 10 is built.
- **Required services.** No shipped grid-code profile states its required frequency services in machine-readable form, so 12b passes none and the ledger says R6 forces no GFM unit. A profile key for them is gridspine schema work (GK A).

- **12b-3 (GK B, non-blocking at its OK @509edfb9):**
  - add a test that changing `profile_sha256` changes the binding;
  - hold the edit lock across `require_current` and `apply`;
  - `_stale` fails open when there is no manifest; make it fail closed or say why it can't;
  - unreadable inputs give a 500 rather than a 422;
  - the remote-credit ledger line is pinned only by substrings; pin the whole line.
**2026-12-12** Slice 12b-2 plan: GK A (53) gave GO with conditions S1 to S9.
- S1: `_gc03_fault_net(keep_sgens=False)` leaves DC 11 byte-identical; the `campus_strength.csv` digest computed on master is pinned, naming that master commit.
- S2: with sgens kept, a GFL or other non-credited sgen at or near a judged bus adds exactly 0 to the rerun credit (test with a GFL sgen next to the BESS; a credit-every-sgen mutant fails).
- S3: period-min; the ledger line appears only when there is more than one period; a 2-period case pins hand-checked per-bus values; max or last-period mutants fail.
- S4: fall back to `rerun=None` only on the driver's `ContractError`; anything else and unreadable inputs give 422; the fallback note and ledger line appear only on that path; a catch-`Exception` mutant fails.
- S5: the rerun reads the same run the proposal is built from, under `_unchanged_project`, and the proposal records that run's basis; a missing manifest fails closed; freshness is three-valued (missing reads unknown).
- S6: the rerun count is pinned as a literal for the top-up fixture (<= #BESS + N-1); the top-up stops at the first unit reaching 3.3 including the worst single-GFM-out.
- S7: no mutation of the caller's campus, net or run_dir files (digests before and after).
- S8: every new test fails when its code is reverted; driver and service mutants in the PR body, each survivor with a reason.
- S9: GK B OKs the 12b-3 service lines. Public SAGC (May 2026) and generic fixtures only.
- Follow-ups from GK B (96)'s review of #2685 (non-blocking): the GFM-settings apply (`cit.apply_settings`, the island GFM route and its chat path) writes the same sidecar without `ce._lock`, so the control-strategy apply lock does not exclude it; the lock is a plain unbounded `threading.Lock`, so a sidecar PUT or PATCH waits out an uncached rerun inside an apply (the route's `preview` warms the per-run rerun cache before the lock, so in practice the apply reuses it).
- GK B (96), #2685 @aff45ddf, not blocking: `campus_island_tuning.card_readback`'s `except (OSError, ValueError, KeyError, TypeError): return [None]*n` logs nothing. It predates 12b and is left as it is.
- **2026-12-12** Slice 12c (#2686) done. GK B (96)'s two follow-ups are filed as issue 22 (the GFM-settings apply writes the sidecar outside the lock) and issue 23 (the sidecar lock is unbounded across a rerun). UX (48), not blocking: the Expert ledger's wording, and PV1's vendor note repeating its summary line. GK B (96), not blocking: `campus_island_tuning._card_refusal`'s dict branch runs before its 409 check (unreachable today). The panel's note words (`controlStrategyWords.ts` NOTE_WORDS) copy gridspine's NOTE_* strings; a reworded engine note falls back to the raw text.
## Spec (owner signed off 2026-12-08)

Scope: a static, rule-based **screening proposal**. It decides, per converter, grid-forming (GFM) or grid-following (GFL), the Q mode and droop, a GFM droop/H range and a current headroom. It never claims dynamic stability: every row carries "screening; confirm in EMT/RMS" (GC-SCOPE-1). The thresholds are generic engineering, cited by source. A profile clause, when the profile states one, overrides the generic value and is cited instead.

### Inputs

| Input | From | Notes |
|---|---|---|
| ESCR per converter bus and at the PoC, **worst credible case** (min 60909 case, worst N-1 outage) | DC 11 strength study (`gridspine/static/strength.py` `escr`, `strength_outages.py`) | Plain SCR when ESCR is missing, with a row note "ESCR not run; SCR used, filters' Q_c not deducted". The weak-grid convention is to screen on the minimum case (already in `SCR_LEDGER`). |
| Required services | profile, `_FREQUENCY_SERVICES` (`services/adequacy/grid_readiness.py:83`) | `grid_forming`, `synthetic_inertia`, `frequency_containment`, `fast_frequency_response`. |
| Island plan | template `island_config.json` modes, `gfm_applied.json` (`services/campus_island_tuning.py`) | Units that form the island, and their tuned droop/H. |
| Converter units | campus registry: kind, rated MVA, bus | Kinds as `ssti_uif.CONVERTER_KINDS`. |
| Q(V) droop | profile (`voltage_control.droop_from`) | Generic band when the profile is silent (R8). |

### Rules

- **R1 Strength band.** The band of each converter bus is read from its worst-case ESCR on the repo's existing edges `strength.SCR_BANDS`: `< 2` very weak, `2–3` weak, `3–5` moderate, `>= 5` strong. The `2` and `3` edges are the IEEE Std 1204-1997 low/very-low short-circuit-capacity bands, which CIGRE TB 671 and the NERC 2017 guideline reuse for inverter plants. The `5` edge is the repo's ledgered reporting convention, where a GFL plant needs no special attention. A value within 10 % of an edge is shown as "near edge", and the weaker band applies.
- **R2 GFM-capable units.** By default these are BESS only, because GFM needs stored energy behind the converter to answer an inertial or phase-jump event. PV, wind and fuel-cell units are listed as "GFM possible with headroom/vendor option" and are never proposed automatically. A data-centre UPS counts as a load converter, not a grid-forming source (it does not export).
- **R3 Strong (`>= 5`).** GFL is allowed everywhere. GFM is proposed only when R6 or R7 asks for it.
- **R4 Moderate (`3–5`).** GFL is allowed. Each GFL row flags "PLL and current-loop tuning must be stable at this ESCR; vendor to confirm" (NERC 2017, section on PLL and controller interactions at low strength). No numeric PLL bandwidth is given (see Q4).
- **R5 Weak and very weak (`< 3`).** GFM capacity is added until every GFL bus sees an effective ESCR `>= 3`. The rule takes BESS units largest first, then recomputes and stops once the target holds.
  - **Credit by rerun, not by sum (GK A A1).** The DC 11 strength run removes only the judged plant's own converters, so converters at other buses are already inside that bus's `S_k''`. Adding `k * sum(S_GFM)` would count them twice and ignore the impedance between a GFM unit and the GFL bus. Instead, the credit is a worst-case IEC 60909 rerun (min case, worst N-1) with each proposed GFM unit modelled at its own bus as a current-limited source at `k = i_max` pu (R9). The result is `ESCR_eff = (S_k''_rerun - Q_c) / P_GFL` at each GFL bus. A strength-producer limitation that prevents the rerun falls back to crediting only same-bus GFM units at `i_max`, with that limitation ledgered on the row. This credit treats GFM as a current-limited voltage source, as in CIGRE TB 671, the NERC 2023 GFM BESS white paper and the ENTSO-E 2020 GFM report.
  - **N-1 on the GFM units (A2).** The target must still hold with any single proposed GFM unit out of service. This is the worst loss, not only the largest unit's, because the credit depends on location (GK A ruling, 2026-12-09).
  - **P_GFL (A3).** `P_GFL` is the installed MVA of the GFL generating and storage units at the bus, GFM units excluded (installed rating, not dispatch, as in `SCR_LEDGER`). Converter loads, such as UPS and rectifier front ends, are not screened by this rule. Every weak or very weak row carries the note "converter loads not screened; their PLL/current-loop stability at this ESCR is for the vendor and EMT study".
  - **Unreachable target.** If all BESS together cannot reach 3, the row says "not reachable with storage alone: synchronous condenser, GFM PV/wind with headroom, or a stronger connection; EMT study decides".
  - **Very weak (`< 2`).** Every row at that bus also carries "EMT study required before any GFL connection", and its GFL units must use `v_control` or `q_of_v`, never `pf` or `q_fixed`.
- **R6 Services.** When the profile requires `grid_forming` or `synthetic_inertia`, at least one GFM unit is proposed regardless of strength, as `gfm_vsm` when inertia is required and `gfm_droop` otherwise. `frequency_containment` or `fast_frequency_response` alone does not force GFM: GFL with frequency-watt (`gfl_fw`) meets them. The profile clause is the cited source.
- **R7 Island plan.** A unit that forms the island stays GFM when grid-connected (no mode switch at the islanding instant, which gives a seamless transfer). It keeps its tuned droop/H from `gfm_applied.json`. The rule adds GFM units and never removes an island-forming one.
- **R8 Q mode and droop.** For GFL units at weak or very weak buses, the mode is `q_of_v` with the profile droop (`droop_from`). When the profile is silent, the droop is 4 % inside the 2–7 % slope band of EU 2016/631 RfG Art. 21(3)(d), used only as a generic reference band (a campus may connect as a demand facility under the DCC, where RfG does not apply). At moderate or strong buses, the profile's Q mode is kept unchanged. GFM units report their inherent Q–V droop with the same value.
- **R9 GFM settings.** P–f droop and H: the island-tuned value when R7 applies. Otherwise the range is the profile's frequency droop range intersected with `gfm_tuning.GFM_BOUNDS`. When the profile is silent, it is the generic 2–12 % LFSM droop band (RfG Art. 13(2)/15(2)(d)) intersected with `GFM_BOUNDS` (1–10 %), which gives 2–10 %, and H 0.5–10 s. The narrowing to one value stays with `recommend_gfm_settings`. Current headroom: the default proposal is `i_max = 1.2 pu`, in a range of 1.1–1.5 pu (capped at `GFM_BOUNDS.i_max_pu_max`). This follows the GFM current-limit discussion in the NERC 2023 white paper and the UNIFI 2024 specification (see Q3).
- **R10 Every row** shows its band, the rule ids that fired, the source of each value (generic citation or profile clause) and "screening; confirm in EMT/RMS".

### Output and apply

One row per converter: `unit, bus, escr_worst, band, near_edge, mode (gfm_vsm|gfm_droop|gfl_fw|gfl_qu), q_mode, q_droop_pct, gfm_droop_pct_range, h_s_range, i_max_pu, rules, sources, note`, plus a PoC summary row (`ESCR_eff` before and after the proposal). "Apply" writes the modes into the island plan's unit modes and the GFM settings into the same `gfm_applied.json` that island tuning writes. That makes it one source, read by the DC 10 exports (PSCAD/PowerFactory control choice).

### Options considered

1. **Band table on worst-case ESCR plus a GFM top-up to ESCR_eff >= 3 (recommended, above).** It is deterministic, cites public sources and reuses `SCR_BANDS`, `escr` and `GFM_BOUNDS`.
2. **All BESS GFM whenever any bus is below 3.** It is simpler but oversizes GFM at mildly weak buses and says nothing about how much GFM is enough.
3. **A fixed GFM share of IBR MVA** (for example, a set percentage). This is common in operator roadmaps but has no single public number that fits a campus PoC, so it would be the agent's guess.
4. **An impedance-based or small-signal stability margin.** This is the dynamic study GC-SCOPE-1 keeps in the external tools, so it is out of scope.

### Sources (public, generic)

- IEEE Std 1204-1997, *Guide for Planning DC Links Terminating at AC Locations Having Low Short-Circuit Capacities*: SCR bands (> 3 high, 2–3 low, < 2 very low).
- CIGRE TB 671 (2016), *Connection of Wind Farms to Weak AC Networks*: SCR/ESCR/WSCR, weak-grid converter issues.
- NERC Reliability Guideline, *Integrating Inverter-Based Resources into Low Short Circuit Strength Systems* (Dec 2017): ESCR/WSCR, PLL and control interactions, when detailed EMT studies are needed.
- NERC White Paper, *Grid Forming Functional Specifications for BPS-Connected Battery Energy Storage Systems* (Sep 2023): GFM behaviour, current limiting.
- ENTSO-E Technical Report, *High Penetration of Power Electronic Interfaced Power Sources and the Potential Contribution of Grid Forming Converters* (2020).
- AEMO, *Voluntary Specification for Grid-forming Inverters* (May 2023); UNIFI Consortium, *Specifications for Grid-Forming Inverter-Based Resources* v2 (2024).
- EU Regulation 2016/631 (RfG): Art. 21(3)(d) voltage-control slope 2–7 %, Art. 13(2)/15(2)(d) LFSM droop 2–12 %.
- The project profile (for example the public SAGC, May 2026): required services and droop clauses override the generic values above.

### Build slices

| Slice | Area / review | Files | Done when |
|---|---|---|---|
| **12a** Rule engine | GK A | new `gridspine/static/control_strategy.py` (pure `propose(...)`, `LABEL`, ledger), tests | R1–R10 unit-tested per band, exact edge, service and island case; the R5 rerun credits GFM at its own bus (a remote GFM unit credits less than a same-bus one) and holds with the largest GFM unit out; mutants listed. GK A condition: `strength_outages.py:139-142` takes every sgen on the judged bus out of service, but the R5 rerun takes out only the judged GFL units and keeps the proposed GFM units in service, same bus included; a test shows that a same-bus GFM raises ESCR_eff. |
| **12b** Service, apply, exports | GK B | `services/control_strategy.py`, route and chat-tool fragment pair, `campus_island_tuning` apply path, DC 10 export read | Apply writes `gfm_applied.json` and island modes; the exports carry the modes; route parity. |
| **12c** Guided and Expert UI | UX + GK B | `CampusIslandGfmSection.tsx` / asset-form Controls block (cs/02) | Guided shows the proposal in plain words with the "confirm in EMT/RMS" line; Expert edits; parity test. |

12b depends on 12a; 12c depends on 12b and cs/02.

### Owner questions

- **Q1 Band edges.** (a) Worst-case ESCR on 2/3/5 (`SCR_BANDS`) (recommended: reuses the DC 11 bands and IEEE 1204's 2/3); (b) only 2/3, with no "moderate" band (fewer PLL flags); (c) the profile's thresholds only (nothing proposed when the profile is silent).
- **Q2 How much GFM at weak buses.** (a) Top up until ESCR_eff >= 3 by a 60909 rerun with the GFM units at their own buses, holding with the largest GFM unit out (recommended: sized, location-aware, cited); (b) all BESS GFM below 3 (simple, oversizes); (c) a fixed GFM share of IBR MVA (no public number fits).
- **Q3 GFM current headroom.** (a) 1.2 pu default, 1.1–1.5 range (recommended: within `GFM_BOUNDS`, typical vendor oversizing); (b) 1.5 pu (more strength, costlier inverters); (c) 1.0 pu (no oversizing, the weakest GFM support).
- **Q4 PLL bandwidth bound for GFL.** (a) A qualitative flag at moderate, weak and very weak buses (recommended: public bounds are vendor-specific, so EMT decides); (b) a numeric ceiling per band (an agent assumption the owner would sign); (c) no PLL mention.

### Owner answers (2026-12-08, all the recommended options)

- **Q1** Band edges: worst-case ESCR on 2/3/5; the moderate 3–5 band adds a PLL flag.
- **Q2** GFM at a weak bus: top up BESS GFM until each GFL bus sees effective ESCR >= 3, computed by a short-circuit rerun with the GFM units at their own buses, holding with the largest GFM unit out.
- **Q3** GFM current headroom: 1.2 pu default, range 1.1–1.5 pu.
- **Q4** GFL PLL bound: a qualitative flag at moderate, weak and very weak buses; no numeric ceiling.

The R4, R5, R8 and R9 values above stand as written.

- Status sweep 2026-12-12: Partial: 12a (#2460) and 12b service, apply and chat tools (#2477) landed. Left: 12b-2 campus rerun and 12c Guided/Expert proposal UI with parity test.
