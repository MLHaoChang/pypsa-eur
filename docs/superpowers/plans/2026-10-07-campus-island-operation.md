# Campus island operation and converter control: a first pass

This plan was written before the code, as every gridspine increment is. It
will be amended wherever building it proves it wrong. It was amended once
already, after an independent review on 2026-10-07; see
[Review and resolution](#review-2026-10-07-and-resolution).

It **partly reverses** the decision of 2026-10-05 that there would be "no
dynamic modelling for now" (`2026-10-05-gridspine-campus-electrical.md:4-6`).
On 2026-10-07 the owner asked for two things:

- a **first-pass frequency and RoCoF check**, built from aggregated inertia
  and droop;
- **converter control strategies** as a first-class part of the model. They
  are to be exercised in the steady-state load flow, in the short-circuit
  analysis, and partly in that frequency check.

Multi-bus RMS (I8) waits on a legal check (Q4). EMT stays a flag.

## The goal

A client asks for a data centre that can **island**: when the grid is lost,
the site carries its critical load on its own gensets, BESS and UPS. Five
questions follow, and each has to be answered for the control strategy each
converter actually runs.

1. **Ride-through (sizing).** Is the site sized to carry its critical load
   for the required outage duration, with its genset redundancy? This covers
   energy, fuel, and the BESS and UPS charge kept in reserve.
2. **The instant of islanding (sizing and frequency).** Can the units that
   are online absorb the power step the moment the grid goes, whether it is
   an import step or an export step? Three things decide this: power
   headroom, inertia (which sets RoCoF) and droop (which sets the frequency
   it settles at).
3. **Is the island viable in steady state?**
   - Some unit must form the voltage and frequency.
   - The voltages must stay in their bands.
   - Reactive power must be shared between units.
   - No unit or branch may be overloaded.
4. **Does protection still work in the island?**
   - On the minimum side, the relays must still see a fault with only
     on-site sources, at their operating time, for both phase and earth
     faults.
   - On the maximum side, the switchgear must still withstand the fault
     current with the grid connected (C4c today).
5. **Frequency, first pass.** For each event, compute RoCoF, the nadir, the
   quasi-steady-state deviation and the recovery time, at the hours where
   islanding is hardest.

Every verdict is a **screening**, and the report says so on each table. Each
table names the model behind it: steady-state load flow, converter-aware
fault current, or single-bus aggregate frequency. None of them is a
certificate.

**Scope note.** "Support island operation" can also mean that the site acts
as grid-forming at its PCC to support the utility grid (GB GC0137, the RfG
revision). This plan covers **site islanding**. Grid support at the PCC
reuses the control-mode schema of I1 and the models of I4–I6 and I8, but its
grid-code checks are a follow-up (see Out of scope).

## Owner decisions (2026-10-07)

| question | decision |
|---|---|
| Dynamics | A **first-pass, aggregated** frequency/RoCoF check from inertia and droop (I6). Multi-bus RMS is a later, gated increment (I8). EMT stays a flag. |
| Converter control | Control strategies become a **unit attribute** (I1). They are implemented and tested in the steady-state load flow (I4), the short-circuit analysis (I5, I5b), and the frequency check (I6), and later in RMS (I8). |
| Steps | 1 sizing, 2 island critical hours, 3 island steady state and short circuit, 4 frequency. |
| Review findings (2026-10-07, third round) | **All** blocking, should-fix and nit findings are folded in, and a focused re-review follows before coding starts. |
| Re-review findings (2026-10-07, fourth round) | **All** N1–N14 and nit findings are folded in. **I1 starts without a third review**; each increment's PR keeps its own gates. |
| Storage weighting (N12) | The hub templates weight storage by 52.14 h per snapshot today. That is fixed in **its own PR before I2a** (S0, below). |
| UPS re-rate (2026-10-07, fifth round) | The Data Center template's UPS (15 MW against about 36 MW of IT) is re-rated **in the S0 PR**. Both change the template's storage results, so the fixtures are updated and explained once. |
| Pull requests (2026-10-07, fifth round) | **Two PRs:** the plan to master, and I1 stacked on the plan branch so its diff is code only. |

### Owner decisions (2026-10-07, second round)

All nine were answered on 2026-10-07. Each took the recommended answer.

| # | question | decision |
|---|---|---|
| Q1 | How the outage ride-through is specified | **Two durations.** A **bridge** time in seconds to minutes (UPS/BESS until the gensets are online) is reserved in I2a and checked in I6 (E4). A **sustained** time in hours (gensets, fuel, BESS) is an I2a constraint, from every start hour. Fuel autonomy is its own input. The template ships 24 h sustained, tagged `assumed`, and the panel asks for it. Critical load = IT plus the cooling the IT needs, tagged per Load; offices are not critical. |
| Q2 | Where the frequency limits come from | **From the most sensitive island equipment, with defaults.** The equipment is the UPS input window, the chiller and drive trips, and the genset ISO 8528-5 class. The class limits are user-entered, because the standard is not freely available (the same treatment as VDE). Until entered, the defaults are tagged `assumed`: a 47.5 Hz lowest frequency, ±1 Hz quasi-steady-state, and 1 Hz/s RoCoF over 500 ms. 47.5 Hz is the bottom of the RfG Continental Europe 30-minute band (47.5–48.5 Hz); the unlimited band is 49.0–51.0 Hz. The limits for the transition and for steady island operation are kept separate. The report names the binding limit. |
| Q3 | Which islanding scenarios are studied | **All three:** `ups_bridged`, `seamless` and `planned`. `ups_bridged` and `seamless` are compared side by side, which gives the client the cost of seamless islanding. In `seamless`, the gensets start and join the BESS-formed island after their start delay. |
| Q4 | Multi-bus RMS, given ANDES is GPL-3.0-or-later (confirmed from the wheel metadata) | **ANDES as an optional engine in its own process**, exchanging files as the gridspine stages do. It is not bundled in the desktop app. The **PSS/E/PowerFactory export** is built as the client-grade route. A short legal check comes before I8. **Held (2026-10-13): PSS/E export only for now; the ANDES path is parked, Q4 open** (see "Q4 open" under I8). |
| Q5 | Island constraints in the hub LP | **Opt-in** per project; the template ships them enabled. A regression test guards that results are unchanged when they are off. |
| Q6 | Frequency failures fed back into sizing (I7) | **Manual, with a preview.** The panel shows the failed hours, the proposed cut and its estimated cost, and the user applies it with "apply cuts". It becomes automatic only once a project's parameters are mostly datasheet-backed. |
| Q7 | Gensets running in parallel with the grid | **Cold standby by default**, a per-genset `spinning` flag, and **optional linearised unit commitment** for fixed-size gensets (I2c), so the LP can buy spinning capacity at the fuel cost of its minimum load. A full unit-commitment MILP stays out of scope. |
| Q8 | GFM short-time current limit | **1.2 pu, tagged `assumed`**, with a request for the datasheet value, and a **report sensitivity at 1.2 / 1.5 / 2.0 pu** (I5, I6). |
| Q9 | Unbalanced faults | **Their own increment, I5b, straight after I5.** |

## What exists today (surveyed 2026-10-07)

**The hub LP** (pypsa-gui; PyPSA 1.1.2 + linopy):
- The *Data Center Energy Hub* template is one representative 168 h week.
  Each snapshot is weighted 8760/168 = 52.14
  (`project_templates/eh_templates.py:18-30,94-174`).
- It has:
  - gensets: 4×10 MW fixed (`p_min_pu` 0), plus a candidate `genset_new`
    up to 40 MW;
  - a 4 h BESS candidate, `bess_new`;
  - a 15 MW / 1 h `ups_battery`, a plain StorageUnit, against about 36 MW
    of IT load (`:125,143-145`);
  - PV;
  - a 40 MW import Link;
  - `cyclic_state_of_charge=True`.
- The gensets are Generators with no fuel bus.
- Custom constraints are composed through `extra_functionality` wrappers
  (`services/solver/adequacy.py:61-222`, `objective.py:189`). I2 follows
  that pattern and its documented lessons (`adequacy.py:85-120`):
  - the `get_active_assets(P)` mask;
  - coordinate membership before `.sel`;
  - excluding the slack generators.
- `linearized_unit_commitment` exists in PyPSA 1.1.2. It is not passed
  through `services/solver_service.py` (`:1072`).
- PyPSA 1.1.2 models committable *extendable* units with big-M
  (`pypsa/optimization/constraints.py:295-330`).
- Islanding today is the DtC stress (`services/adequacy/dtc.py:75-105`).
  - The import Link goes to `p_max_pu = 0` for **the whole horizon**.
  - There is no duration, headroom, inertia or droop.
  - Its critical tags promote a whole bus; `per_load` `critical_load_ids`
    exist (P16).
- There is no UPS model.
- No component carries H, a droop, a control mode, or a GFM/GFL flag.

**gridspine campus**
- The units are `load`, `bess`, `pv`, `wind`, `genset`
  (`ingest/campus.py:126-158`).
- Every generator is a PQ `sgen`. A genset is a current source of 1/x''d,
  which is ledgered (`ingest/campus.py:168-170,401-405`).
- There is always an `ext_grid` at the PCC.
- Short circuit uses IEC 60909 max/min through pandapower `calc_sc`, bus
  results only (`static/campus_sc.py:46-73`).
- The MILP treats inverter Q as a free dispatch variable inside an octagon
  (`static/campus_milp.py:26-33`). No control law is applied.
- **The hourly contract** is `HOURLY_COLUMNS = (unit_id, period, hour, p_mw,
  status)` (`schema/campus.py:25`).
  - `status` means the asset exists in the period. It is not commitment.
  - There is no state of charge, no online status, no UPS load and no
    headroom.
- `select_campus_hours` sorts descending and skips a criterion whose values
  are nowhere > 0 (`ranking/campus.py:126-136`).
- Inertia exists only as a case39 ranking metric (`ranking/metrics.py:146-169`).
- `dyr_writer` emits GENROU/GENSAL and REGCA1+REECA1 only. It has **no
  governors and no exciters**, and the campus track exports nothing.

### Spikes (2026-10-07, pandapower 3.1.2, scratch scripts not committed)

The review re-ran these and added the facts marked *(review)*.

1. **An islanded load flow with droop-weighted distributed slack works.**
   - Setup: two `gen` units with `slack=True`, `slack_weight = P_n / R`, and
     `runpp(distributed_slack=True)`.
   - The 2.03 MW deficit split 1 : 2 in proportion to the weights.
   - *(review)* The distributed slack **ignores `max_p_mw`**: a gen with
     `max_p_mw=3` was dispatched at 8.67 MW. P limits need their own loop
     (I4).
   - *(review)* A naive Q–V droop outer loop V_set ← V0 − k_q·Q **diverges**
     on short ties. With 4 % and 8 % droop on 10 MVA units:
     - tie X = 0.001 pu: Newton–Raphson fails at iteration 3;
     - X = 0.01 pu: it fails at iteration 5;
     - X = 0.05 pu: it oscillates;
     - X = 0.2 pu: it converges.

     Campus ties are short, so I4 models the droop as a virtual reactance
     instead.
2. **An island short circuit with a genset works once the genset is a real
   `gen`.**
   - Setup: no `ext_grid`; at 33 kV, Sn 12.5 MVA, x''d 0.15, cos φ_r 0.8,
     `rdss_ohm` 0.01, `vn_kv` 33.
   - pandapower: 1.589 kA. By hand, c·Sn/(√3·Un·x''d) gives 1.604 kA
     without K_G.
   - *(review)* With K_G = 1.0261 at R_G = 0 the hand value is 1.563 kA,
     and pandapower reproduces 1.563 kA exactly at R_G = 0. The 1.589 kA
     result is therefore **not yet explained** by the hand oracle. The I5
     test must explain it before pinning it.
   - *(review)* `calc_sc` raises `AttributeError: rdss_ohm` when the gen has
     no `rdss_ohm`. Both `rdss_ohm` and `cos_phi` are required.
3. **pandapower's min case leaves out current-source sgens.**
   - With the genset plus a 10 MVA GFL inverter, Ik''max rose from 1.589 to
     1.799 kA (the difference is k·In), but Ik''min stayed at 1.445 kA
     (= 1.589/1.1).
   - This **follows IEC 60909-0:2016**, which lets full-converter sources be
     neglected in the minimum case. It is not a pandapower defect.
   - So the island minimum used for protection needs a converter-aware
     method of its own (I5). That method is labelled "not IEC 60909".
4. **An inverter-only island crashes `calc_sc`** with a `ZeroDivisionError`:
   there is no voltage source.
5. **pandapower ships `DERController`.**
   - It has `QModelQVCurve`, `QModelCosphiVCurve`, `QModelCosphiPCurve` and
     PQV capability areas.
   - *(review)* **`QModelCosphiP` is a fixed cos φ, and it computes
     q = sin φ·p**, as its own docstring says (tan φ is right). That is
     10 % low at cos φ 0.9. I4 pin-tests every QModel it uses, and
     implements a fixed power factor itself.
6. *(review)* **pandapower's `fault="1ph"` cannot be used as-is for I5b.**
   - It adds current-source sgen contributions even with no zero-sequence
     path: an unearthed delta side gave 0.315 kA with a sgen, against
     0.0 kA without one.
   - It gives every `gen` a fixed 1 kΩ + j1 kΩ zero-sequence shunt
     (`pd2ppc_zero.py:374-388`), so genset neutral earthing cannot be
     expressed.
7. **ANDES 2.0.0 is on PyPI.** It has:
   - `REGF1` (GFM droop), `REGF2` (GFM VSM), `REGF3` (dVOC);
   - `REGCV1/2` (VSG);
   - `REGCA1`/`REECA1`/`REPCA1` (GFL);
   - the governors `TGOV1`, `GAST`, `IEEEG1`;
   - the exciters `SEXS`, `ESST4B`, `AC8B` and others;
   - a pandapower importer (`andes.interop.pandapower`).

   I8 is therefore feasible, as a separate-process engine (Q4).

## The control strategies

Each converter unit gets a `control` value. Each genset gets a governor mode.
The table is the contract that I4, I5, I6 and I8 implement.

| `control` | grid-connected load flow | island load flow (I4) | short circuit (I5) | frequency check (I6) | RMS (I8: ANDES / .dyr) |
|---|---|---|---|---|---|
| `gfl_pq` | PQ sgen at its setpoint (today) | PQ. **Cannot be the reference.** | current source k·In; IEC max case only; island min: kept or dropped by `gfl_min_case` | no P response | REGCA1 + REECA1 |
| `gfl_qu` | Q(U) curve (`QModelQVCurve`, pin-tested) | same | same | none | REECA1 with Kqv |
| `gfl_pf` | fixed cos φ, own law Q = P·tan φ; or a cos φ(P) curve (`QModelCosphiPCurve`, pin-tested) | same | same | none | REECA1 (pf flag) |
| `gfl_fw` (frequency-watt, FFR) | PQ | PQ, plus ΔP = −K_fw·sign(Δf)·max(0, \|Δf\| − db), capped at `fw_p_limit`, in an outer loop | same | deadband, delay, ramp, limit | REGCA1 + REECA1 + REPCA1 (freq) |
| `gfm_droop` | `gen` at V0 behind a virtual reactance x_v = k_q (the Q–V droop); P at its setpoint | **reference**, slack weight P_n/R; Q–V droop through x_v; P and current limits in an outer loop | voltage source until its current limit, so a current source at `i_max_pu`·In; IEC 60909 current source in the max case; island min: own method at `k_gfm_min` | native droop with a filtered measured P: P = P0 − (P_n/R)(Δf + τ_f·dΔf/dt)/f0. Its τ_f term acts as inertia, H·S = τ_f·P_n/(2R), until it saturates; then it becomes a constant-P current source | REGF1 / REGFM_A1 |
| `gfm_vsm` | as `gfm_droop` | as `gfm_droop` (tested identical) | as `gfm_droop` | virtual inertia H_v on S_n, with a steady-state gain 1/R about ω0 (that damping *is* the droop) | REGF2 / REGFM_B1 |
| genset `droop` | power-factor control (today) | `gen` behind x_v, slack weight P_n/R, P limit in an outer loop | synchronous machine x''d (`gen` with `vn_kv`, `xdss_pu`, `rdss_ohm`, `cos_phi`); K_G, or K_S behind a unit transformer (`power_station_trafo`); decrement to Ik for time-delayed relays | inertia H on S_n, governor lag T_g, droop R, load-acceptance step limit, ramp, start and sync delay when cold | GENROU + GAST (ANDES) / DEGOV1 (.dyr) + SEXS |
| genset `isochronous` | as above | the **only** slack (every other weight 0), so Δf = 0 until its limit | as above | integral governor | as above |
| `ups` (new kind) | rectifier load, constant P | load: IT load (or recharge plus walk-in, after a transfer). Not a source. | none (rectifier) | stays on line unless `transfers_on_islanding`. If it transfers, it walks back in over `walk_in_s`. It drops off if f leaves its input window. | constant-P load with a ramp (no ANDES model; ledgered) |

Principles the tests pin:
- **One base for droop and one for inertia.**
  - `droop_pct` R is on the unit's rated active power P_n, so
    K = P_n/(R·f0) and the slack weight is P_n/R, in I2b, I3a, I4 and I6
    alike.
  - H and H_v are on the rated apparent power S_n.
  - With the template's power factors (0.95 inverters, 0.8 gensets),
    mixing the two bases would move Δf_qss by 5–25 %.
- **Droop and VSM are the same model in steady state.**
  - A droop GFM with power-filter time constant τ_f equals a VSM with
    H_v·S_n = τ_f·P_n/(2R) and a steady-state gain 1/R about ω0 (D'Arco &
    Suul, IEEE Trans. Smart Grid, 2014). In that VSM the damping about ω0
    *is* the droop. A VSM has no separate damping term here.
  - So the two differ only when H_v·S_n ≠ τ_f·P_n/(2R). I4 tests that they
    are identical at equilibrium.
  - I6 tests the dynamic equivalence with two independently coded models.
  - Damping against the measured grid frequency does nothing in a
    single-bus model. It is a multi-bus effect, left to I8 (REGF2
    parameters).
- **GFL and GFM differ in steady state.**
  - In the island load flow, a GFL unit can never be the reference. An
    island with no unsaturated GFM unit or genset is refused, with a reason.
  - In short circuit, a GFM unit stays energised and forming in the minimum
    case, while a GFL unit may trip on the voltage dip (`gfl_min_case`,
    ledgered).
  - The frequency response differs, as the table shows.
- **Limits turn a source into a fixed injection.** A GFM at its current
  limit, or a slack unit at its P limit, is no longer a reference.
  - I4 fixes it at its limit and re-solves.
  - I5 caps its fault current at `i_max_pu`·In.
  - I6 turns it into a constant-P source, and its inertia contribution goes.

## Increments

Each increment is its own PR, with the campus discipline:
- tests first, worked by hand or against an independent oracle;
- mutations;
- full gates;
- a browser run for anything the user sees.

Sizes are relative: S, M, L.

### I1: control modes, island data and the UPS unit (M)

**One source of island data: a hub sidecar `island_config.json`.**
- It follows the pattern of `dtc_config.json`.
- **Its schema lives in gridspine** (`gridspine/schema/island.py`), because
  gridspine's `draft_campus` and the I3a producer read it. pypsa-gui imports
  gridspine (`services/gridspine_service.py`), never the reverse, so
  pypsa-gui's `models/energy_hub.py` wraps the gridspine validator. It does
  not define its own.
- It is keyed by PyPSA component name.
- Every value is tagged `measured | datasheet | assumed`.

**Bases** (see the principles above):
- `droop_pct` and `q_droop_pct` are on P_n;
- H and H_v are on S_n;
- k_q is in pu on the unit base.

**Per converter unit:**
- `control`;
- `pf_rated`, which gives the hub's s_nom = p_nom / pf_rated;
- `droop_pct` and `q_droop_pct`;
- `tau_f_s` (droop GFM);
- `H_v_s` (VSM);
- `i_max_pu` (the GFM fault and overload current limit) and `k_gfm_min`
  (I5);
- `k_sc` (the GFL fault current, as today);
- Q-law parameters:
  - `qu_points`, the Q(U) curve;
  - `cos_phi`, a fixed power factor;
  - `cosphi_p_points`, a cos φ(P) curve;
- frequency-watt: `fw_k_mw_per_hz`, `fw_deadband_hz`, `fw_delay_s`,
  `fw_ramp_mw_per_s`, `fw_p_limit_mw`;
- `neg_seq`: GFM negative-sequence capability, default none (I5b).

**Per genset:**
- `governor` (`droop` | `isochronous`), `droop_pct`, `q_droop_pct`;
- `H_s`, `T_g_s`;
- `ramp_pu_per_s`;
- `start_s` and `sync_s`;
- `spinning` (Q7) and `p_min_pu`. `p_min_pu` must be > 0 when `spinning`
  is set or UC is on, and it is written to `Generator.p_min_pu` before the
  solve;
- `load_step_max_pct` (the ISO 8528-5 class, user-entered);
- short-circuit data:
  - `xd_pp`;
  - `cos_phi_r` (default 0.8 = `GENSET_PF`);
  - `rdss_ohm`, derived from the existing `rx_sc` and `xd_pp`;
  - `xd_sat` and `excitation` (`avr_pmg` | `avr_shunt` | `none`), which
    the λ factor needs (I5);
- `unit_mw`: the unit size of an extendable genset, for N+k (I2a);
- `neutral_earthing` (`solid` | `resistance` + R_N | `isolated`; I5b);
- `unit_transformer`. When true, IEC K_S (`power_station_trafo`) replaces
  K_G (I5).

**Per UPS** (a new `ups` kind):
- `it_load`: the Loads it protects;
- `walk_in_s`;
- `f_window_hz`;
- `transfers_on_islanding`, default false (I2b).
- Its energy, power and efficiency stay on the StorageUnit (`max_hours`,
  `p_nom`, `efficiency_dispatch`). The UPS autonomy is that StorageUnit's
  e(t−1) from I3a, one source of truth. A standalone campus file uses the
  unit's `e_mwh`.

**Per Load:**
- `critical`. This uses the DtC `per_load` `critical_load_ids`, not bus
  tags, so offices on `dc_mv` are not made critical.
- Optional `f_trip_hz` for chillers and drives (Q2).

**Per transformer** (campus YAML): `neutral_earthing` per winding, and
optional earthing transformers as elements (I5b).

**Study requirements:**
- `bridge_s`, `sustained_h` and `fuel_autonomy_h` (Q1);
- `genset_redundancy_n`: the genset N+k for ride-through, default 1,
  tagged `assumed`;
- `ride_through_storage`: the StorageUnits that may carry the sustained
  outage. The default is BESS only. The UPS is reserved for the bridge.
- `scenarios` (Q3);
- `pickup_blocks`: the MW blocks the gensets pick up under `ups_bridged`;
- `linearised_uc` (Q7, I2c);
- the frequency limits (Q2), as two sets, `transition` and `steady_island`.
  Each set holds RoCoF, the lowest and highest frequency, and the
  quasi-steady-state band.
- `rocof_window_ms`;
- `gfm_margin`;
- `gfl_min_case` (`keep` | `drop`, default `drop`);
- `i_max_sensitivity_pu` (Q8), default `[1.2, 1.5, 2.0]`.

**The campus YAML gains the same fields.**
- `ingest/campus.py`: `control` on bess/pv/wind; governor and earthing
  fields on genset; a new `ups` kind; transformer earthing.
- `draft_campus` copies them from the sidecar, so the hub and the campus
  never disagree.
- Defaults live in `producers/campus.py`, tagged `assumed`:
  - BESS: `gfm_droop`, R 4 %, τ_f 0.1 s, i_max 1.2 pu (Q8), k_gfm_min 1.0,
    pf 0.95;
  - PV: `gfl_qu`;
  - genset: `droop`, R 4 %, H 1.5 s, T_g 0.5 s, ramp 0.2 pu/s, start 10 s,
    sync 5 s, `p_min_pu` 0.3, excitation `avr_pmg`.

**Physics and consistency checks**, in the style of
`templates/unit_params.py:199-303`:
- droop > 0;
- H > 0 where required;
- i_max ≥ k_gfm_min ≥ 0;
- a GFM must have `s_mva`;
- a UPS must name Loads that exist;
- `spinning` or UC requires `p_min_pu` > 0;
- `sustained_h` ≤ the period's snapshot span (I2a);
- `genset_redundancy_n` < the number of genset units, so G(τ) cannot go
  negative (I2a);
- Σ `pickup_blocks` ≥ the peak critical load, so the blocks cover the
  load;
- each control mode has its parameters, e.g. `gfl_qu` needs `qu_points`;
- an unknown `control` is refused with the allowed list.

**The Data Center template gains:**
- `island_config.json`;
- `bess_new` marked `gfm_droop` (it already exists);
- the UPS as a `ups` unit, **re-rated to carry the IT load** (about 36 MW
  plus margin, tagged `assumed`), not today's 15 MW;
- genset governor and earthing data, tagged `assumed`;
- per-Load critical tags.

**Tests:**
- each refusal;
- draft round trip (sidecar to YAML to built net);
- pypsa-gui validates through the gridspine schema;
- the defaults are tagged `assumed`;
- the re-rated UPS still solves the template;
- every field is read by some later increment, checked against the field
  table in the test docstring (no orphan fields);
- mutations.

### I1 as built (2026-10-07)

**gridspine**
- **`gridspine/schema/island.py`** is the one schema:
  - `validate_unit_island` checks one unit's block by kind;
  - `validate_requirements` checks the study requirements and fills the
    defaults (N+1, `gfl_min_case` drop, the 1.2 / 1.5 / 2.0 sensitivity),
    tagged `assumed`;
  - `check_cross` checks the names a UPS or the requirements point at;
  - `check_island` checks Σ `pickup_blocks` against the peak critical load;
  - `check_horizon` checks `sustained_h` against the period, for I2a;
  - `validate_island_config` validates the whole sidecar.
- **`FIELD_USERS`** maps every field to the increments that read it, and a
  test refuses a field nobody reads.
- **`ingest/campus.py`:**
  - a unit may carry an `island` block;
  - the campus may carry `island` requirements;
  - a transformer may carry `earthing_hv` / `earthing_lv` (with
    `r_n_*_ohm` when it is `resistance`);
  - the new `ups` kind is a storage unit built as an `sgen` with
    `UPS_K = 0`, so it feeds no fault (ledgered, and tested against IEC
    60909 with and without it). It must carry its island block.
  - Island numbers join the tagged `params` table.
  - **A campus without island data builds exactly as before.**
- **`producers/campus.py`:** `draft_campus(n, island=cfg)` copies the
  validated sidecar.
  - A StorageUnit the sidecar calls a `ups` becomes a `ups`.
  - Names are translated to campus ids. A name the draft skipped is listed
    in `skipped`, and an emptied list is dropped so its default applies.
  - A sidecar `xd_pp` replaces the drafted typical value.
  - A sidecar name the project lacks, or a kind it contradicts, is refused.
  - Unnamed converters and gensets get `DEFAULT_ISLAND` blocks, every value
    tagged `assumed`.
  - Without a sidecar, the draft is unchanged. The hourly producer maps a
    `ups` like a `bess`.
- **A consequence worth knowing:** with requirements present, the default
  N+1 refuses a campus with a single genset. That is the rule working; set
  `genset_redundancy_n` to 0 to study N+0.

**pypsa-gui**
- **The loader is `services/adequacy/island_config.py`**
  (`SIDECAR_NAME = "island_config.json"`, `load_island_config`, `validate`),
  not `models/energy_hub.py`.
  - Placing a `SIDECAR_NAME` under `services/adequacy/` makes
    `test_bundle_sidecars` require the file in `_BUNDLE_FILES`. Bundles,
    snapshots and forks therefore carry it, which avoids the S7 sidecar loss
    that has recurred three times.
  - It is also in `_TEMPLATE_SIDECARS`.
- **The Data Center template** ships `island_config.json` from
  `ISLAND_CONFIG` in `eh_templates.py`. It is a plain mapping, because
  `_build.py` cannot import gridspine.
  - `tests/test_island_config.py` validates it through gridspine, checks
    every name against the template network, and drafts the template with
    it.
  - It checks the pickup blocks (55 MW) against the template's own peak
    critical load, and the committed JSON against the builder.
  - Critical load here is IT plus cooling (Q1). The DtC tags still mark
    only `it_bus`; the two are separate studies.

**Deferred from I1, with the reason**
- **Earthing transformers as elements:** to I5b, the only reader. I1 ships
  the winding earthing.
- **The UPS re-rate** (15 MW → about 40 MW) moves to S0, by owner
  decision (fifth round). It changes every Data Center hub result, as S0
  does.

### S0: storage weighting in the hub templates (S; owner, before I2a)

This is its own PR, from the queued task "Fix storage weighting in the
energy-hub templates".
- `_base()` in `eh_templates.py` (around lines 63–67) sets every
  `snapshot_weightings` column to 52.14.
- PyPSA 1.1.2 uses `snapshot_weightings.stores` as elapsed hours in the
  state-of-charge balance (`pypsa/optimization/constraints.py:1521-1538`).
- So every hub solve today moves 52 hours of battery energy per hourly
  dispatch. That understates BESS and UPS value, and with it the opportunity
  cost behind I2c's cost of island capability.
- **The fix:** `stores = 1.0`, keeping `objective` at 52.14. The test is
  written first, and every changed fixture is explained.
- **The UPS re-rate lands here too** (owner, fifth round). `ups_battery`
  is re-rated to carry the IT load it protects (about 40 MW, tagged
  `assumed` in the island sidecar's provenance), with a test that its
  rating covers the IT peak.
- Limited foresight (`services/solver/myopic.py`) wrote the objective-based
  representative weight into `stores` too, which would put 52.14 h back
  into the state-of-charge balance on these templates. Each column now
  scales its own step weight, which is the old behaviour when the columns
  are equal (#96, after S0 landed as #135).

### S0 as built (2026-10-07)

- `_base()` sets `objective` and `generators` to 52.14 and `stores` to 1.0.
  Annual cost and energy are unchanged; a snapshot's state-of-charge step is
  now one hour of power.
- **The UPS is 40 MW / 0.25 h (10 MWh)** (owner, sixth round): a realistic
  15-minute autonomy. It covers the 600 s bridge (about 6.3 MWh at 36 MW and
  95 %), and it does not arbitrage like a large battery.
- The SCR comment no longer counts the UPS as inverter-based: its rectifier
  feeds no fault upstream, as in I1. The `eh_ibr_mva` value is unchanged.
- **Tests:**
  - every template pins `stores == 1`, and a solved template's state of
    charge moves by exactly one hour of power per snapshot;
  - the UPS covers the IT peak and the bridge.
- Nothing else in the backend reads the `stores` weighting.

### I2a: ride-through, fuel and bridge reserve in the hub LP — step 1 (M)

New module: `services/solver/island.py`, an `extra_functionality` wrapper
composed like `adequacy.py`. It runs per investment period over that
period's snapshots, T of them. S0 must have landed first.

**Where it runs (N13).** `services/solver_service.py` has three optimise
paths: SCOPF (around `:1011`), rolling horizon (around `:1042`) and the
plain solve (`:1072`).
- The island rows attach to the plain solve only.
- Under rolling horizon and SCOPF they are **refused with a reason**,
  because cyclic windows are wrong inside a rolling window.

**Units and variables.**
- Δ is the **snapshot duration in hours** (1 h on the template). It is not
  `snapshot_weightings`, which is 52.14 there.
- e_s(t) is `StorageUnit-state_of_charge`, in physical MWh.
- A StorageUnit's net output is p_s = p_dispatch − p_store, positive when
  discharging. It has no single `p` variable.
- **Windows follow each unit's own setting.**
  - With `cyclic_state_of_charge` (the template), a window that runs past
    the last snapshot continues from the first, and e(t−1) at the first
    snapshot is the last snapshot's SoC.
  - Without it, e(t−1) at the first snapshot is `state_of_charge_initial`.
    A window that runs past the period end is truncated and flagged.
- `sustained_h` > T·Δ is refused (I1).

**(a) Sustained ride-through.** Let RT be `ride_through_storage` and L_c(τ)
the critical load.
- **Genset capacity at N+k.**
  G(τ) = Σ_g avail_g(τ)·p_nom_g − k·U_max.
  - avail_g is the genset's `p_max_pu(τ)` (1 on the template). The
    occurrence derating is not applied, because the N+k covers outages
    (ledgered).
  - k is `genset_redundancy_n`. k must be smaller than the number of units
    (I1).
  - U_max is the largest unit rating: the fixed units' p_nom and the
    extendable gensets' `unit_mw`. It is a constant, so the row stays
    linear.
  - It over-subtracts when an extendable genset is not built. That is
    conservative, and ledgered.
  - The report states "N+k".
- **The deficit, one variable per snapshot.** It does not depend on the
  start hour:
  d(τ) ≥ L_c(τ) − G(τ), d(τ) ≥ 0.
- **Power:** d(τ) ≤ Σ_{s∈RT} p_nom_s.
- **Energy, for each start hour t:**
  Σ_{s∈RT} η_dis,s · e_s(t−1) ≥ Σ_{τ=t}^{t+D−1} d(τ)·Δ + B(t).
  - e(t−1) is the state of charge at the end of hour t−1.
  - B(t) is the `seamless` GFM bridge energy of (b), for storage that is in
    both RT and the GFM set. Adding it to the same row stops the same MWh
    being counted twice.
  - The SoC is held in reserve.
- The problem adds T deficit variables and 3T rows, linear in p_nom.
- **Ledgered:**
  - PV is left out, which is conservative.
  - The site is treated as a copperplate. The hub's `site_transformer` is
    one-way (`p_min_pu` 0), so a BESS on `it_bus` cannot feed cooling on
    `dc_mv`, but I2a counts it. I4's island load flow catches this at the
    island hours.

**(b) Bridge reserve (Q1).**
- **For each UPS u, and for each t:**
  e_u(t−1)·η_dis,u ≥ P_it,u(t)·`bridge_s`/3600.
- **In `seamless`:** the GFM storage also holds energy for the time until
  the gensets have joined:
  B(t) = ΔP⁺(t)·(`start_s` + `sync_s`)/3600, with ΔP⁺ from I2b. It enters
  (a)'s row when the storage is also in RT; otherwise it is its own row.

**(c) Fuel (Q1).**
- The template's gensets have no fuel bus, so the fuel check is reported as
  **"not checked"** there.
- Where a fuel Store feeds the gensets: its `e_nom` ≥ L_c,peak ·
  `fuel_autonomy_h` / η_genset. This is the draw at the critical load,
  which is conservative.

**Tests**, each on a tiny hand network where one row binds, and each able to
fail when its row is deleted:
- **Energy row binds.** 10 MW critical load, D = 4 h, no gensets, BESS
  `max_hours` = 2. The BESS needs e ≥ 40 MWh, so p_nom = 20 MW. Without the
  energy row: 10 MW.
- **Power row binds.** The same case with `max_hours` = 8: energy needs only
  5 MW, and the power row gives 10 MW. Without the power row: 5 MW.
- **N+0:** a 6 MW genset leaves a 4 MW deficit: e 16 MWh, p_nom 8 MW at
  `max_hours` 2.
- **N+1, with the genset as 2×3 MW units:** deficit 7 MW, e 28 MWh,
  p_nom 14 MW.
- **Efficiency:** at η_dis = 0.95, e = 40/0.95 = 42.1 MWh, p_nom 21.05 MW.
- **Weighting:** the same tests with 52.14-weighted snapshots give the same
  MWh.
- **Wrap-around:** a deficit window that crosses the end of the week binds
  on the hours at its start (cyclic). Non-cyclic truncation is flagged.
- **Start time:** the row reads e(t−1), not e(t).
- **UPS bridge:** a 20 MW IT load with `bridge_s` 600 gives
  e_ups ≥ 3.33 MWh at η = 1, and 3.51 MWh at 0.95, at every hour.
- **`seamless` GFM bridge:** a 10 MW step with start + sync of 15 s gives
  B = 0.0417 MWh. When the storage is in both sets, the bridge and window
  energies add in one row; with separate rows the test fails.
- **Fuel:** "not checked" on the template; the hand value with a fuel Store.
- **Paths:** the rows are refused under rolling horizon and SCOPF.
- **Constraints off:** the solution is identical to today's, a regression
  guard over all three hub templates.
- Mutations.

### I2a as built (2026-10-12)

**`services/solver/island.py`**
- `_wrap_with_island(network, user_fn, cfg)` composes the rows into the
  solve after the reserve margin. Off (`SolverConfig.island_constraints`
  false, the default), it returns the callback it was given, so the LP is
  untouched. On, it reads the solving project's `island_config.json`. On
  with no sidecar, the solve is refused.
- **Opt-in (Q5)** is the new `island_constraints` field on `SolverConfig`
  and `SolverConfigSchema`. The Data Center template ships it on through a
  per-template `solver_config.json` (`SOLVER_CONFIG_EXTRA`).
- **Refused paths:** rolling horizon, SCOPF and **myopic** (its future
  periods are representative snapshots, so the cyclic window is wrong
  there too). Each is judged as it would actually run
  (`lp_bindings.effective_strategy`; SCOPF only with a branch selected;
  myopic only with investment periods), and a power flow passes through.
  Every refusal, a sidecar that fails validation or a period shorter than
  `sustained_h` included, is logged as `[PHASE] Refused: …` without a
  traceback.
- **Dispatch-only solves skip the rows** (owner, 2026-10-12). Found when the
  template's Class-C FMEA sweep went infeasible: its operational base pins
  capacities, and the as-built site cannot hold 24 h at N+1. The rows are a
  sizing standard, so they are skipped, logged and recorded as `skipped`
  when nothing they can size (a genset, ride-through/GFM/UPS storage, a fuel
  store) is extendable, or on an operational re-solve (`_ic_operational`,
  set by `freeze_capacities`; the sidecar is not read then).
  **Changed by the owner, 2026-12-29 (FIXED-RESERVES-1):** a normal solve
  with all sizes fixed keeps the rows where the site can hold them. If it
  can't, it runs without them as before and says so. The operational
  re-solves (outage ranking) still skip them.
- **Investment periods.** Each period counts only the gensets and storage
  active in it (`activity.active_mask`, as the reserve margin does), and
  takes U_max from those. e(t−1) follows PyPSA's own SoC linkage per unit:
  within the period when `cyclic_state_of_charge_per_period` /
  `state_of_charge_initial_per_period` say so, otherwise carried across
  periods (PyPSA's default), with `state_of_charge_initial` only at the
  horizon's start. Windows still wrap within each period (ledgered).
- **U_max** is a genset's sidecar `unit_mw` when given (a fleet modelled as
  one asset), else a fixed unit's own rating.
- **Sidecar names the network lacks** are left out, warned and recorded as
  `missing` in the facts.
- **ΔP⁺ for the `seamless` bridge** is a parameter (`delta_p_plus`: a
  number, a Series or a callable) until I2b supplies it. Without it B = 0,
  and the facts say so. B uses the slowest genset's `start_s + sync_s`.
- **Fuel** works for gensets modelled as Links from a fuel bus that has
  Stores: an extendable Store gets the row, a fixed one is reported pass or
  fail. Generator gensets give "not checked".
- An extendable genset without `unit_mw` is refused, because the N+k test
  needs the unit it takes out.
- The facts land on `n._island_facts`: N+k, the storage, Δ, window length,
  critical peak, U_max, truncation, the bridge and the fuel status.

**Tests** (`tests/test_island_rows.py`, 41): the plan's list, plus unequal
units at N+1, `unit_mw` (extendable and fixed), genset availability, two
investment periods (activity, SoC carried across), the dispatch-only skips,
the refusal paths (PF, SCOPF without branches, operational, short period),
missing names, a flat ΔP⁺ Series, and the two `run_simulation` paths.
- A code review (2026-10-12) found the multi-period, dispatch-only,
  refusal and naming gaps above; each was fixed test-first.

### I2b: the instant of islanding in the hub LP — step 1 (M)

This increment adds to the same wrapper.

**The import at the PCC, site side:** p_imp(t) = η_imp·p0_imp(t) −
p0_exp(t).
- p0 is each Link's bus0 flow, and η_imp is the import Link's efficiency.
- The export Link is subtracted when one is present.
- p_imp is positive when the site imports.

**The two steps.**
- **Import step:** ΔP⁺(t) = p_imp(t) − Σ_{u∈late} X_u(t).
  - "late" is the set of UPSs with `transfers_on_islanding` whose walk-in
    finishes after the gensets have joined
    (`walk_in_s` ≥ `start_s` + `sync_s`). An early walk-in returns its load
    before the gensets join, so it gives no relief.
  - X_u has two upper bounds, X_u ≤ L_it,u(t) and X_u ≤ p_nom_u, and
    X_u ≥ 0.
  - **X_u is used only in rows where a larger X_u loosens the row:** the
    upward headroom, the GFM bridge energy, and the import sides of (d)
    and (e). There the optimiser pushes it up to min(L_it, p_nom_u), so the
    construction is linear even for an extendable UPS.
- **Export step:** ΔP⁻(t) = −p_imp(t) + Σ_{u∈late} L_it,u(t).
  - A transferring UPS *adds* surplus, and here a larger X would tighten the
    row.
  - So the step uses the constant upper bound L_it,u ≥ min(L_it, p_nom_u),
    which is conservative.

**Which rows apply in which scenario (N14).**

| row | `seamless` | `ups_bridged` | `planned` |
|---|---|---|---|
| I2a (a) sustained ride-through | yes | yes | yes |
| I2a (b) UPS bridge | yes | yes | no |
| I2a (b) GFM bridge energy B(t) | yes | no | no |
| (b↑, b↓) headroom at t = 0⁺ | yes | — | no |
| (b■) genset pickup blocks | — | yes | no |
| (c) GFM MVA at t = 0⁺ | yes | — | no |
| (c) GFM MVA, steady island | yes | yes | yes |
| (d) RoCoF | import and export steps | largest block | no |
| (e) quasi-steady-state | import and export steps | largest block | no |
| spinning minimum load | when `spinning` | when `spinning` | when `spinning` |

**(b↑) Upward headroom at t = 0⁺.** It counts the units online at the
event: the GFM storage, plus the spinning gensets:
Σ_{s∈GFM} (p_nom_s − p_s(t)) + Σ_{g on} (p_nom_g − p_g(t)) ≥ ΔP⁺(t).

**(b↓) Downward headroom** (`seamless`):
- **Power:** Σ_{s∈GFM} (p_s(t) + p_nom_s) ≥ ΔP⁻(t).
- **SoC room**, for as long as the surplus lasts:
  Σ_{s∈GFM} (max_hours_s·p_nom_s − e_s(t−1)) ≥ ΔP⁻(t)·t_curt/3600.
  - t_curt is the time until frequency-watt PV has curtailed the surplus,
    max over the `gfl_fw` units of (`fw_delay_s` + `fw_p_limit_mw` /
    `fw_ramp_mw_per_s`).
  - With no `gfl_fw` unit, the surplus is not curtailable. Any hour with
    ΔP⁻ > 0 is then reported as "not islandable: surplus not curtailable",
    and no row is added. The remedy is frequency-watt on the PV.
- **The minimum-load row for spinning gensets** lands here, not in I2c, so
  spinning headroom is never free between the two PRs:
  p_g(t) ≥ p_min_pu·p_nom_g. It is linear for fixed and extendable gensets,
  and it is what makes spinning cost fuel.

**(b■) Pickup blocks** (`ups_bridged`). The bus goes dead, the gensets
start, and they pick up `pickup_blocks` one at a time, at N+k:
- Σ_g ls_g·p_nom_g − k·max_g(ls_g·U_g) ≥ max(`pickup_blocks`),
  where ls_g is `load_step_max_pct`.

**(c) Grid-forming MVA.** Here s_nom = p_nom / `pf_rated`, and
L_island(t) = L_c(t).
- **t = 0⁺ (`seamless`):**
  Σ_{GFM} s_nom + Σ_{g on} s_nom_g ≥ (1 + gfm_margin)·L_island(t).
  With cold gensets, this is BESS MVA alone.
- **Steady island** (all scenarios, after the gensets join):
  Σ_{GFM} s_nom + Σ_{all g} s_nom_g ≥ (1 + gfm_margin)·L_island(t).
- It is a rule of thumb, ledgered `assumed`.

**(d) RoCoF.** The inertia online at the event is
M = Σ_{g on} H_g·s_nom_g + Σ_{VSM} H_v·s_nom + Σ_{droop GFM} τ_f·p_nom/(2R).
- **`seamless`:** 2·M ≥ f0·ΔP⁺(t)/RoCoF_max, and 2·M ≥ f0·ΔP⁻(t)/RoCoF_max.
- **`ups_bridged`:** the started gensets carry the largest block.
  2·(Σ_g H_g·s_nom_g − k·H·U_max/pf) ≥ f0·max(`pickup_blocks`)/RoCoF_max.
- It is linear: H, τ_f and R are parameters, and s_nom and p_nom are
  variables.
- **Deliberately stricter than I6.** I2 limits the instantaneous RoCoF at
  0⁺; I6 judges it over the 500 ms window of Q2.

**(e) Quasi-steady-state frequency**, at the steady-island instant. It
counts the units with droop: the GFMs and the gensets once joined, less the
k largest gains:
- ΣK = Σ_i p_nom_i/(R_i·f0) − k·K_max.
- **`seamless`:** ΣK·Δf_qss,max ≥ ΔP⁺(t), and ΣK·Δf_qss,max ≥ ΔP⁻(t).
- **`ups_bridged`:** ΣK·Δf_qss,max ≥ max(`pickup_blocks`).

**The nadir is not in the LP.** I6 checks it, and I7 may feed cuts back.

**Tests**, each on a tiny hand network where one row binds:
- **(b↑):**
  - no transfer: 10 MW import, `seamless`, the UPS on line. The BESS needs
    10 MW of headroom.
  - a late-walk-in transfer of a 6 MW UPS: 4 MW. With an early walk-in:
    10 MW again.
- **(b↑), extendable UPS, both branches of min(L_it, p_nom_u):**
  - L_it 6 MW, p_nom_u 4 MW: X 4, headroom 6 MW;
  - L_it 6 MW, p_nom_u 8 MW: X 6, headroom 4 MW.
- **(b↓):**
  - −8 MW import: 8 MW of downward power;
  - with a late-transferring 6 MW UPS: 14 MW;
  - SoC room, with a fw delay of 0.5 s and 2 s of ramp (t_curt 2.5 s),
    by hand;
  - no `gfl_fw` unit: the hour is reported as not islandable.
- **(b■):** pickup blocks with N+1, by hand.
- **(c):** one case where the t = 0⁺ row binds (cold gensets) and one where
  the steady-island row binds.
- **(d):**
  - ΔP 4 MW, f0 50, RoCoF_max 1 Hz/s, a VSM with H_v 4 s gives
    s_nom ≥ 25 MVA;
  - a droop GFM instead (τ_f 0.1 s, R 0.04) gives p_nom ≥ 80 MW;
  - the export side, and the `ups_bridged` block, by hand.
- **(e):** both sides, with N+k, by hand.
- **Spinning:** the flag turns a genset's headroom on in (b↑) and costs its
  minimum-load fuel, by hand.
- Mutations.

### I2b as built (2026-10-13)

**`services/solver/island.py`**, in the same wrapper and through the same
`_wrap_with_island` path: opt-in, refused on rolling, SCOPF and myopic as
they will run, passed through for a power flow, skipped on a dispatch-only
solve. Nothing new in `solver_service.py`.
- **ΔP⁺ is a linear expression** now, and the hook kept its name.
  `delta_p_plus=None` (the default) builds it from the model; a number,
  Series or callable still overrides it, for every `seamless` row. B(t)
  takes max(ΔP⁺, 0) through a variable b ≥ ΔP⁺, b ≥ 0, which only tightens
  the energy row it enters, so it settles at the max. It stays in the same
  row as the sustained ride-through.
- **The PCC** is the Links tagged `eh_role` `grid_import` (the
  `POC_ROLES` spellings), less those tagged `grid_export`. `seamless`
  without a tagged import Link is refused with the remedy.
- **Late** is `walk_in_s` ≥ the slowest active genset's `start_s + sync_s`,
  and needs a genset in the period (with none, nothing joins and a
  transfer gives no relief). X_u is one variable per late UPS and period,
  bounded by L_it,u (as its upper bound) and p_nom_u (a row), and used only
  where it loosens.
- **ΔP⁻ (owner, 2026-10-13).** At 0⁺ every transferring UPS has dropped its
  IT load, early walk-in or late, so the 0⁺ rows (downward power, SoC room,
  RoCoF) add every transferring UPS's L_it. The plan's late-only sum is kept
  for the quasi-steady-state row, after the gensets have joined, when an
  early walk-in's load is back. This changes the plan text above, on the
  conservative side (B3).
- **Every row of the matrix** is built, per period, over the gensets, GFM
  storage and UPSs active in it. Each row is named (`Island-headroom-up`,
  `-headroom-down`, `-soc-room`, `-mva-instant`, `-mva-steady`,
  `-rocof-up/-down/-block`, `-qss-up/-down/-block`, `-pickup`,
  `-min-load-<g>`) and listed in `facts["instant"]["rows"]`. The UPS bridge
  now follows the matrix too: unplanned islanding only, none for `planned`.
- **Readings the plan left implicit:** RoCoF reads the `transition` limits,
  the qss band the `steady_island` ones. f0 is 50 Hz (the hub carries no
  nominal frequency; ledgered). A genset's s_nom is p_nom/`cos_phi_r`, a
  converter's p_nom/`pf_rated`. A Link genset counts its output
  (efficiency·p). Spinning headroom uses `p_max_pu`. The k largest gains,
  inertias and load steps are taken over genset units (k is the genset
  redundancy), with heterogeneous H or ls handled by the max of the
  product. Isochronous gensets add no droop gain (conservative). Several
  scenarios in one sidecar get the union of their rows in one solve; I2c
  splits them into separate solves.
- **"Surplus not curtailable."** With no `gfl_fw` unit the SoC-room row is
  not added, the facts say so, and `not_islandable_hours(n)` gives the
  hours whose solved ΔP⁻ > 0.
- **A row with no variable** (e.g. pickup blocks against fixed gensets in a
  solve that sizes only storage) is checked, not handed to the LP: when it
  holds it is dropped, and when it fails it is an `IslandRefusal` naming the
  row, not an infeasible LP.

**The Data Center template (owner, 2026-10-13).** With I2b, the template as
shipped was infeasible in both scenarios:
- `ups_bridged`: a 15 MW block at 1 Hz/s needs about 210 MW of H 1.5 s
  gensets against the 80 MW the fleet can reach;
- `seamless`: forming the island at 0⁺ needs about 54 MW of BESS against
  the 30 MW cap, and the droop GFM's RoCoF needs p_nom ≥ 20·ΔP⁺.

So the template ships `ups_bridged` only, with 11 × 5 MW pickup blocks
(55 MW ≥ the 51.5 MW critical peak), and keeps Q2's 1 Hz/s. The RoCoF row on
a 5 MW block binds:
- genset_new 19.1 → 36.7 MW, by hand 250/3.75 − 30;
- objective 3.882e7 → 3.981e7 (+2.6 %).

For comparison, `seamless` with the BESS cap lifted runs the site on
gensets: import about 2.7 MW, objective 6.87e7. It stays a sidecar option,
and I2c compares the two.

**Tests** (`tests/test_island_rows.py`, 80 collected, 38 of them I2b's): each row of the
matrix on its own hand network, import and export, as the plan lists:
- (b↑): no transfer, a late transfer, the walk-in exactly at the join, an
  early walk-in, both branches of min(L_it, p_nom_u) for an extendable UPS;
- spinning headroom and minimum load (in `seamless` and in `planned`);
- (b↓): power, a late and an early transfer, SoC room with t_curt 2.5 s,
  and "not curtailable" with its hours;
- (b■): N+1 with unequal units, and the refusal;
- (c): at 0⁺ with cold gensets, in the steady island, and the refusal with
  no former;
- (d): VSM 25 MVA, droop 80 MW, the export side, a spinning genset's
  inertia, the block at N+1;
- (e): both sides at N+1, the qss export step counting late transfers only,
  and the block;
- the bridge from I2b's own ΔP⁺ with relief, the matrix for `planned`, the
  refusal without an import tag, import efficiency, two investment periods,
  and the template's 36.67 MW;
- a GFM store outside RT holding B in its own row, and a VSM's inertia on
  its apparent power (both added after the mutation run, see below).

The hand value for a spinning genset's inertia was corrected while
building: its minimum load also carries part of the load, so the step
falls to 2.8 MW (15.625 MVA, not 23.125). The I2a fixtures set the I2b
limits slack (a 0 margin; RoCoF and qss at 1e6 in the two `seamless`
cases), and the UPS-bridge case moved to `ups_bridged`, as the matrix
requires.

**Mutations.** Two kinds, each run against the whole file:
- **Each named row deleted** (a pytest plugin that drops it):
  `-min-load`, `-mva-steady`, `-pickup`, `-rocof-block`, `-qss-block`,
  `-headroom-up`, `-headroom-down`, `-soc-room`, `-mva-instant`,
  `-rocof-up`, `-rocof-down`, `-qss-up`, `-qss-down`, `-step-up`,
  `-ups-relief-cap`, `-energy`, `-ups-bridge` and `-gfm-bridge`. Each was
  caught by the test written for it, except `-gfm-bridge`. I2a's tests
  never put GFM storage outside RT with a non-zero step, so a test was
  added, and it catches the deletion.
- **18 source edits:**
  - a strict `>` for "late";
  - late-only ΔP⁻ at 0⁺, and every transfer after the join;
  - X without its L_it bound;
  - min instead of max in the pickup row;
  - N+k dropped from the block RoCoF and from ΣK;
  - the import efficiency ignored;
  - f0 60 Hz;
  - the UPS bridge in `planned`;
  - t_curt as the delay only;
  - cold gensets forming at 0⁺;
  - spinning headroom ignored;
  - the droop GFM's inertia without 2R;
  - the VSM's inertia on p, not s;
  - the `seamless` rows run under `ups_bridged`;
  - the bridge without UPS relief;
  - a failing fixed row dropped instead of refused.

  All were killed except the VSM-on-p edit, because the VSM test had
  pf 1. A pf-0.8 VSM test was added, and it kills that edit.

### I2c: linearised UC, the two variants and the cost of island capability (M)

**Linearised UC (Q7)**, when `linearised_uc` is on:
- It is offered for **fixed-size gensets only**. They use PyPSA's
  `linearized_unit_commitment`, where `Generator-status` u_g(t) is
  continuous in [0, 1].
  - Their online capacity u_g(t)·p_nom_g is linear because p_nom_g is
    fixed. It replaces the spinning flag in (b↑), (d) and (e).
  - Headroom is u_g(t)·p_nom_g − p_g(t), and `p_min_pu` (from the sidecar,
    written to `Generator.p_min_pu`) makes it cost minimum-load fuel.
- Extendable gensets are refused, with a reason. PyPSA 1.1.2 uses big-M for
  committable-extendable units (`constraints.py:297-330`), so u·p_nom is
  bilinear and a fractional u relaxes the minimum load almost completely.
  They may still use `spinning` (I2b).
- The relaxation is labelled "linearised": u can be fractional.
- **Solver plumbing:** pass `linearized_unit_commitment` through the plain
  solve in `services/solver_service.py` (`:1072`). Refuse it on the SCOPF
  and rolling-horizon paths, as for the island rows.

**The two variants (Q3).**
- The study solves `ups_bridged` and `seamless` as separate solves of the
  same project.
- It reports each variant's annualised cost, and their difference as the
  **cost of seamless islanding**.

**Reported:**
- which I2 rows bind, at which hours;
- their duals;
- the **cost of island capability**: the project solved without the island
  rows, and the difference in annualised cost. That cost is the economic
  dimensioning the client asked for.
- It rests on S0's physical storage weighting; without it the reserve's
  opportunity cost is understated.

**The existing DtC stress stays.** I2 adds the duration-based requirement;
it replaces nothing.

**Tests:**
- Linearised UC buys exactly the online capacity (b↑) requires, by hand,
  with a fractional u at `p_min_pu` 0.3.
- Linearised UC on an extendable genset is refused, with a reason.
- Linearised UC on the SCOPF and rolling-horizon paths is refused.
- `ups_bridged` against `seamless` on one hand network: the reported cost
  difference equals the hand-worked cost of the extra BESS headroom.
- Mutations.

### I2c as built (2026-10-13)

**`services/solver/island.py`**, in the same wrapper.
- **Linearised UC (Q7).** It is on when the sidecar's
  `requirements.linearised_uc` is on, and it applies only where the island
  rows apply: opt-in, the plain solve, a sizing solve.
  - `linearised_uc(n, island)` is a context manager. For the solve it sets
    `committable` and the sidecar's `p_min_pu` on the fixed-size genset
    Generators and Links, restores both afterwards, and yields
    `linearized_unit_commitment=True` for `optimize`.
  - `run_simulation` calls it on the plain solve only, through
    `solve_uc(network, cfg)`. SCOPF, rolling and myopic are already refused
    by the island rows, and the refusal now names linearised UC too.
- **Extendable gensets are not committed** (owner, 2026-10-13, option A).
  PyPSA's committable-extendable unit is big-M. Such a genset keeps I2b's
  `spinning` rule, and the facts list it under `uc.not_committed` as
  "not committed: extendable (big-M bilinear)". The template's 4 × 10 MW
  fleet can therefore be committed while genset_new stays extendable.
  - **This rewords the plan's test** "Linearised UC on an extendable genset
    is refused, with a reason". `linearised_uc` is one sidecar-wide flag,
    so "refused" now means the extendable genset is never made committable
    and the reason is recorded. The solve is not refused.
- **u_g(t) replaces the spinning flag** for the committed gensets in the 0⁺
  rows that count units online:
  - (b↑) headroom, u·p_max_pu·η·p_nom − η·p;
  - (c) the GFM MVA at 0⁺;
  - (d) RoCoF, as H·u·η·p_nom/cos φ_r.

  PyPSA's own p ≥ u·p_min_pu·p_nom replaces I2b's `Island-min-load` row for
  them. (e) is unchanged, because it already counts every genset once
  joined. The facts say "linearised (u may be fractional)".
- **Refusals:**
  - a committed genset with no positive `p_min_pu` (sidecar, else the
    network's), because its online headroom would cost no fuel (review B4);
  - `linearised_uc` on with a fixed genset that was not committed for the
    solve, which is a refusal rather than a silent fall-back to `spinning`.
- **`island_study(n, island, scenarios=None, solve=None)`** solves copies
  of the network:
  - a baseline with no island rows;
  - one solve per scenario, with the sidecar narrowed to that scenario
    (`scenarios` can name one the sidecar does not ship).

  It returns each variant's status and objective, the **cost of island
  capability** (variant − baseline), the **cost of seamless islanding**
  (seamless − ups_bridged), and `binding_rows`: every `Island-` row with a
  non-zero dual, its hours (None for a static row) and its duals, in
  objective units. A refused variant is recorded with its reason and has no
  cost. The default solve is HiGHS. The endpoint, panel and copilot tools
  are I9's.

**The Data Center template.**
- With no island rows it solves at **3.754e7** and buys no genset_new.
- ups_bridged gives 3.981e7, so the cost of island capability is
  **2.27e6 (+6.1 %)**.
- I2b's "3.882e7" was the I2a rows alone, which is the `planned` variant.
- `seamless`, with bess_new's cap lifted, gives 6.87e7, so the cost of
  seamless islanding is **2.89e7**.

**Tests** (`tests/test_island_study.py`, 25 collected):
- UC buys exactly the online capacity each 0⁺ row needs, by hand:
  - (b↑) u = 1/2. Each MW of minimum load also leaves the import, so the
    step falls with it, and the row is 7 + 6u − p ≥ 10 − p.
  - with p_max_pu 0.5, u = 2/3;
  - (d) u = 8/75;
  - (c) u = 2/3;
  - a Link genset, through η.
- Without UC, the cold genset must run 3 MW to cut the step. UC is cheaper
  by 4·2.1·990.
- The minimum load comes from PyPSA, not the spinning row. `p_min_pu` and
  `committable` are restored after the solve.
- The refusals: no minimum load, an uncommitted genset, and
  rolling/SCOPF/myopic.
- An extendable genset is not committed and keeps `spinning`.
- `run_simulation` passes UC through and restores the network.
- The cost of seamless equals the hand-worked 10 MW of BESS at 100/MW. The
  cost of island capability equals the I2a reserve (2000).
- The binding rows: the headroom duals sum to the BESS capital cost, and the
  pickup row's dual is 1/ls. The LP may put a degenerate dual on one hour.
- A refused variant; a scenario the sidecar does not ship; both template
  figures.

**Mutations.** 19 source edits, each run against the file:
- UC ignored in the headroom, the MVA at 0⁺ and the RoCoF rows;
- a committed genset counted at its full p_nom;
- p_max_pu dropped, and a Link genset's η dropped;
- I2b's spinning minimum-load row kept for a committed genset;
- an extendable genset committed;
- the refusals removed: no minimum load, an uncommitted genset, and the
  strategy refusal's UC note;
- `committable` and `p_min_pu` not restored, and the sidecar `p_min_pu`
  not written;
- `run_simulation` dropping the UC keyword;
- the baseline keeping the rows, the variants not split, the seamless cost
  reversed;
- zero duals kept, and a static row given hours.

All were killed except "zero duals kept", because no test had a built but
slack row. The binding test now checks the slack steady-island MVA row,
and it kills that edit.

The first hand values for UC (u = 5/7, 8/15) left out that the committed
genset's minimum load displaces import, the same correction I2b recorded for
spinning inertia. The LP was right and the tests were corrected.

### I3a: the hourly island contract (S–M)

I3b and I6 need data the hourly table does not carry. This increment adds
two contracts in `schema/campus.py`, so the existing `HOURLY_COLUMNS` and its
consumers are untouched. Each has fixed columns, validated like the others.

**`island_unit_hourly`**, long, keyed by (period, hour, unit_id):
- `soc_start_mwh`: e(t−1), the stored energy at the start of hour t, which
  is the energy available at a loss during that hour. It is not the
  end-of-hour `state_of_charge`.
- `online`. With UC on, this is u_g(t). Otherwise it is the `spinning` flag,
  so the column does not wait on I2c.
- `headroom_up_mw` and `headroom_down_mw`;
- `p_ups_it_mw`, on UPS rows, otherwise empty.

**`island_hourly`**, keyed by (period, hour, scenario):
- `dp_up_mw` and `dp_down_mw`: ΔP⁺ and ΔP⁻ from I2b;
- `inertia_mws`: M from I2b (d);
- `k_mw_per_hz`: ΣK from I2b (e);
- `critical_load_mw`.

**The producer** is `producers/campus.py`. It stays duck-typed on the
network object, as `producers/campus.py:44-47` requires. It receives the
solved network and the sidecar; `producers/pypsa_nodal.py` stays the only
module that loads a network file. Names are mapped by `pypsa_name`.

**Tests:**
- hand values on a two-hour network, including e(t−1) at the first hour
  (cyclic and not);
- each column's source;
- each contract refuses a missing or extra column;
- the producer never imports pypsa;
- mutations.

### I3a as built (2026-10-13)

**Where it lives (owner, 2026-10-13, option A).** gridspine owns the
contracts and pypsa-gui produces the values. This departs from the plan,
which put the producer in `producers/campus.py`. The values are the I2b/I2c
definitions (late relief, ΔP⁻ at 0⁺, N+k on ΣK, the committed u), which live
in pypsa-gui. gridspine cannot import pypsa-gui, so a gridspine producer
would have had to code every rule a second time.

**`gridspine/schema/island.py`** (additive):
- `ISLAND_UNIT_HOURLY_COLUMNS`, `ISLAND_HOURLY_COLUMNS` and their CSV
  names;
- `validate_island_unit_hourly` and `validate_island_hourly`. They are
  pandas-free, like the module, and refuse:
  - a missing or extra column;
  - a duplicate key;
  - a non-integral or negative period/hour;
  - an unknown scenario;
  - a non-finite value;
  - `online` outside [0, 1];
  - empty headroom on any row but a UPS's (the rows that carry
    `p_ups_it_mw`).
- `period` and `hour` are keyed as in `schema/campus.py`: the investment
  period, or the first snapshot's year, and the position in the period.

**`services/solver/island.py`: `island_hourly(n, island, unit_ids=None)`.**
- **Reads the saved, solved project, not the LP.** The campus study reads
  the network file, where the model is gone. The values therefore come from
  the stored dispatch, `p_nom_opt`, `Generator`/`Link` `status` and state of
  charge. X_u is free in the LP wherever its row does not bind, so it is
  taken at its physical value, min(L_it, p_nom_u).
- **Per scenario:**
  - ΔP⁺ and ΔP⁻ use the same definition in every scenario: the step at the
    PCC at 0⁺. Under `ups_bridged` the gensets then see the pickup blocks
    (I6b's E4), and under `planned` the ramp removes the step (E6).
  - M is the units online at 0⁺ under `seamless` and `planned`, and the
    started gensets at N+k under `ups_bridged`, as I2b (d).
  - ΣK is the same in every scenario.
- **Per unit:**
  - `soc_start_mwh` is e(t−1), with the LP's linkage: cyclic, initial, and
    carried across periods.
  - `online` is u under linearised UC, else the spinning flag. A bess is 1;
    a UPS is empty.
  - Headroom up is u·p_max_pu·η·p_nom − η·p for a genset, and p_nom − p_s
    for a bess.
  - Headroom down is η·p − u·p_min_pu·η·p_nom for an online genset, and
    p_s + p_nom for a bess.
  - `p_ups_it_mw` is set on UPS rows only.
- Unit ids are mapped by `pypsa_name` to the campus ids. A unit the campus
  lacks keeps its PyPSA name.

**`services/campus_electrical_service.run`** writes `island_unit_hourly.csv`
and `island_hourly.csv` into the run directory, beside `campus_hourly.csv`.
It does so only when the project has an island sidecar. Without one, an
earlier run's tables are removed. A sidecar that fails validation is a 422
with the reason. The panel and report reading is I9's.

**Tests:**
- `tests/gridspine/test_island_hourly_contract.py` (18): each refusal.
- `tests/test_island_hourly.py` (23), with hand values on a two-hour
  network whose results are set by hand:
  - ΔP⁺ 6/−7 with the late relief, 10/−3 with an early walk-in;
  - ΔP⁻ −4/9;
  - M 30.625/43.75 with the committed shares, 11.25 under `ups_bridged`,
    and 36.25 with the spinning flag;
  - ΣK 13;
  - e(t−1) cyclic, from the initial SoC, and across two periods;
  - headroom both ways for the bess and the committed gensets;
  - the UPS row, the id mapping, and the unsolved refusal.
- A real solve through a NetCDF round trip gives the same tables.
- The Data Center template's `ups_bridged` M is 125 MW·s. That is exactly
  the 2M = 250 its binding RoCoF block row asks of a 5 MW block, which
  cross-checks the producer against the LP.
- `tests/test_campus_island_tables.py` (3): the run writes the tables keyed
  like `campus_hourly.csv`, removes stale ones, and refuses a bad sidecar.

**Mutations.** 25 source edits:
- the late relief dropped, or taken as L_it;
- a strict `>` for "late";
- ΔP⁻ over late UPSs only;
- the import efficiency ignored;
- the export not subtracted;
- u ignored, and the spinning flag ignored;
- the droop GFM's inertia without 2R;
- the VSM's inertia on p;
- N+k dropped from the `ups_bridged` M and from ΣK;
- the GFMs dropped from ΣK;
- e(t−1) from the wrong end, cyclic and not, and always within a period;
- the bess headroom sign;
- the genset's p_min_pu and availability ignored;
- the id mapping ignored;
- stale tables kept;
- four validator relaxations.

The first run counted collection errors as kills. The backend and the repo
root both have a `tests` package, so the gridspine contract test cannot be
collected in the backend's run. The runner was fixed to run the two
separately, checked against a clean baseline, and moved to a scratch git
worktree. On the honest run 21 were killed and 4 survived:
- the walk-in at the join;
- the import efficiency;
- the VSM on p;
- the availability.

The fixture had pf 1, η 1 and p_max_pu 1, and no walk-in at the boundary.
A test was added for each, and each now kills its edit.

### I3b: island critical hours — step 2 (S)

New `ISLAND_CRITERIA` in `ranking/campus.py`, used when the study has
island scenarios. They read the I3a tables:
- maximum ΔP⁺(t), the import step, and ΔP⁻(t), the export step, for
  over-frequency;
- minimum island inertia, `inertia_mws`;
- minimum GFM headroom;
- maximum island load;
- maximum GFL renewable share at low load (voltage rise and over-frequency);
- minimum stored energy at loss.

**Minimum criteria are transformed to (max_x − x)** before ranking.
`select_campus_hours` sorts descending and skips a criterion whose values
are nowhere > 0. The transformation keeps the values ≥ 0, and keeps "no
variation" meaning "nothing to rank". Plain negation would make every value
≤ 0, and the criterion would be skipped silently.

The top-k union and tie-spreading are as today (k = 3), adding about 10–18
hours per period.

**Tests:**
- hand series where each criterion picks a known hour, including each
  minimum criterion;
- a constant series picks nothing;
- ties;
- an empty island config adds nothing;
- mutations.

### I3b as built (2026-10-13)

**Where it lives.** It is in gridspine, as the plan says (coordinator,
2026-10-13; additive edits to `ranking/campus.py` and
`drivers/campus_study.py`). Under I3a's option A the criteria read the I3a
CSVs, so no formula is coded twice.

**`gridspine/ranking/campus.py`.**
- `island_metrics(hourly, unit, island, campus)` gives one row per (period,
  hour):
  - the worst ΔP⁺ and ΔP⁻ over the scenarios;
  - `island_inertia_short_mws`, (max − M) of the lowest M over the
    scenarios;
  - `island_gfm_headroom_short_mw`, (max − x) of the upward headroom summed
    over the bess whose campus `island.control` is GFM;
  - `island_load_mw`;
  - `island_gfl_share`, grid-following PV and wind over the campus
    consumption, which is highest at low load;
  - `island_energy_short_mwh`, (max − x) of e(t−1) summed over every bess.
- `ISLAND_CRITERIA` names these seven criteria. `select_campus_hours` ranks
  them with the base criteria when the columns are present: one top-k
  union, with ties spread as before.
- **(max − x) is per period.** Within a period a global max would only add a
  constant, which leaves the ranking unchanged. A flat period would then be
  positive and pick hours, though. Per period it is 0 and picks nothing.
- **The module's cage is kept.** Its engine-free test allows only the
  campus schema. `island_metrics` therefore takes tables already validated,
  and the driver validates them.

**`gridspine/drivers/campus_study.py`.**
- `rank_campus` reads `island_unit_hourly.csv` and `island_hourly.csv`
  when the run has them, validates them, and joins `island_metrics` into
  the metrics. One table without the other is refused.
- `prepare_campus` drops an earlier solve's island tables. pypsa-gui writes
  them after it, so a gridspine-only re-prepare cannot rank stale ones.
- Without island tables the metrics and the selection are exactly as
  before (regression test).

**Tests** (`tests/gridspine/test_campus_island_ranking.py`, 21):
- each maximum and each minimum criterion picks its hand-worked hour;
- the GFL share at low load, with a GFM PV not counted;
- only GFM bess count for headroom, and every bess counts for energy;
- the worst scenario, for the steps and for M;
- the (max − x) values, per period, and a flat period picks nothing;
- a constant series picks nothing;
- ties;
- the base selection unchanged without island columns;
- through the driver: island hours join the base ones, a run without
  tables is unchanged, a half pair is refused, and a re-prepare drops the
  tables.

**Mutations.** 14 edits:
- the steps taken as a mean, or dropped;
- the load dropped;
- M taken as a max, or negated;
- the global (max − x);
- GFM headroom over every bess, and energy over GFM bess only;
- the share counting a GFM PV, or not normalised;
- the criteria not added;
- the driver ignoring the tables, allowing a half pair, or keeping stale
  ones.

12 were killed on the first run. The mean survived because both scenarios
carried the same series. The global transform survived because no test had
a flat period beside a varying one. Two tests were added, and both edits
are now killed.

### I4: island steady state by control mode — step 3a (M)

**New module: `static/island_flow.py`.** The hand fixture campus from I1 lets
it be built and tested before I3b exists. Wiring it to the island hours
waits for I3b.

**Building the island net.**
- Start from `Campus.net`. Take the `ext_grid` out of service and open the
  PCC.
- Each unit is built by its `control` (see the table).
  - **GFM units and gensets:** a `gen` at V0 on an auxiliary bus, behind a
    virtual reactance x_v = k_q (pu on the unit base) to its terminal bus.
    The Q–V droop is then part of the network, and Newton–Raphson solves it
    directly. The naive outer loop diverged on short ties (spike 1).
    - x_v exists only in the load flow. I5 does not use it.
    - **x_v gives V = V0 − k_q·Q only to first order.** The x·P² term and
      the reactive power x_v itself consumes bias it. In the re-review's
      one-bus case (k_q 0.04 and 0.08), the Q-sharing ratio was 2.000 at
      P = 0, 2.173 at 0.6 pu and 2.422 at 0.9 pu, and V_t was off by up to
      0.003 pu. The bias is ledgered and reported. An optional P-only outer
      step corrects V0 per unit by (x_v·P)²/2.
  - **Slack weights:** `slack=True`, `slack_weight = P_n/R`. An isochronous
    genset is the **only** slack, and every other unit gets weight 0.
  - **GFL units:** `sgen` with their Q law (pin-tested QModels, or the own
    fixed-cos φ law).
  - **UPS units:** loads at the IT load, or at recharge plus walk-in after a
    transfer.
- The dispatch comes from the critical hour, with ΔP⁺ or ΔP⁻ redistributed by
  the distributed slack.

**Outer loops**, to a fixed point with a stated tolerance and an iteration
cap:
- **P limits:** a slack unit beyond its `max_p_mw` or its current limit is
  fixed at the limit with weight 0, and the flow is re-solved. pandapower's
  distributed slack ignores `max_p_mw` (spike 1).
  - When no unsaturated reference remains, the island is "not viable: every
    grid-forming source at its limit".
- **GFL frequency-watt:** ΔP_i = −K_fw,i·sign(Δf)·max(0, |Δf| − db),
  capped at `fw_p_limit_mw`. Inside the deadband there is no response.
- **The common frequency** Δf is solved as a fixed point that includes the
  frequency-watt response ΔP_fw(Δf). pandapower's distributed slack shares
  the residual by weight.

**One definition of ΔP, shared with I6.** ΔP_AC is the AC-measured change
in total slack P between the pre-event dispatch and the island solution. It
includes the losses and the UPS state after the event.

**Results per hour:**
- Δf_qss, the common fixed-point frequency;
- every bus voltage against its band;
- Q sharing;
- the loading of units, transformers and cables;
- saturated units;
- the static resynchronisation inputs (Δf, ΔV at the PCC);
- a verdict, labelled "steady-state screening": `viable` |
  `not viable: <reason>`.
- The reasons are: no reference, every GFM saturated, voltage out of band,
  overload, non-convergence. Non-convergence is returned, not raised, as in
  `campus_flow.py:122-128`.

**Sub-step I4b: grid-connected control-law check.**
- At the existing critical hours, run each unit's actual Q law in place of
  the MILP's free Q, and report the PCC Q and the voltages.
- Ledger the difference: the MILP assumes a plant controller that can
  dispatch any Q inside the capability.

**Tests:**
- **Droop sharing by hand:** two sources and a deficit ΔP. Each takes
  ΔP·K_i/ΣK, and Δf = ΔP/ΣK. This reproduces spike 1.
- **Q–V droop through x_v:**
  - sharing ∝ 1/k_q on a symmetrical network, pinned at P ≈ 0, where it is
    exact;
  - the documented first-order bias at 0.6 and 0.9 pu;
  - convergence on the spike-1 ties (X = 0.001 and 0.01 pu), where the
    naive loop diverged.
- **P limit:** the spike-1 case with `max_p_mw=3` ends at 3 MW, the rest
  moves to the other unit, and Δf follows from the reduced ΣK, by hand.
- **Isochronous:** it takes the whole deficit, and Δf = 0 exactly until its
  limit.
- **Frequency-watt:** no response inside the deadband, and the hand value
  outside it.
- **Droop and VSM** (the VSM's gain 1/R about ω0) give identical
  steady-state results.
- **A GFL-only island** is refused as "no reference".
- **When every GFM saturates**, the island is refused.
- **Q laws:** a Q(U) unit lands on its curve, and the fixed-cos φ law gives
  Q = P·tan φ. A pin test documents `QModelCosphiP`'s sin φ, so it is never
  used by mistake.
- **Re-close:** with every unit as a PQ sgen at its dispatch (today's
  representation) and the PCC re-closed, the result equals today's campus
  load flow.
- **Internal gate, not a tautology:**
  - every unsaturated unit's −ΔP_i/K_i equals the one common Δf;
  - every saturated unit sits at its limit;
  - the frequency-watt units sit on their law at that Δf;
  - the gate is run on a case where a unit saturates.
- Mutations.

### I4 as built (2026-10-07)

**`gridspine/static/island_flow.py`**
- `island_flow(campus, rows, online=None, settings=...)` returns an
  `IslandFlow`: `viable`, `reason`, `df_hz`, `delta_p_ac_mw`, the units,
  buses, transformers and cables, `sync` (Δf, ΔV at the PCC), and
  `label = "steady-state screening"`.
- `island_net` builds the net for inspection, and `check_gate` is the
  per-unit gate.
- **The Q laws are gridspine's own** (Q(U), fixed cos φ, cos φ(P)), not
  pandapower's `DERController`. They are three short functions, tested
  against their curves. So `QModelCosphiP`'s sin φ (spike 5) is never on the
  path, and the planned pin test is not needed.
- **Q sharing through x_v** goes as 1 / (x_v + the tie to the load) on the
  unit base. The plan's "∝ 1/k_q" holds only with no tie. The test uses the
  exact form: 2.55 and 2.055 for the two ties, both by hand.
- **The current limit is judged at the terminal voltage**, not behind x_v.
  The limited source then carries `i_max · S_n · V_t` at the voltage it ends
  up at, as part of the fixed point. Building this found the bug of using
  the auxiliary bus's 1 pu.
- **Gensets have a P range, not a current limit.** Their overload shows in
  `loading_pct` and the verdict. The verdict checks, in order: no reference,
  every reference saturated, convergence, voltage band, overload.
- `online` picks the units in the island; a unit outside it is out of
  service. A UPS keeps its battery dispatch and never forms the island.

**`control_law_flow` (I4b)**
- The hour stays grid-connected: GFM converters sit behind x_v at their
  dispatched P and V0, GFL units follow their law, and gensets stay in
  power-factor control.
- **Without island data it equals today's campus flow**, which the test
  pins. The comparison with the MILP's free Q is left to the driver that
  joins the two (I9).

**Tests**
- 31 tests, each worked by hand.
- Mutation testing: 29 of 29 mutants killed. The first round left 8
  survivors, closed by new tests and one dead line removed.

### I5: short circuit by control mode, grid-connected and islanded — step 3b (M–L)

**Grid-connected** (`static/campus_sc.py`):
- **Gensets become real synchronous machines:** a `gen` with `xd_pp`,
  `vn_kv`, `rdss_ohm` (from `rx_sc`) and `cos_phi`. The IEC correction is
  K_G, or K_S when a genset sits behind its own unit transformer
  (`unit_transformer`). This retires the C1 ledger line that screened
  gensets as 1/x''d current sources.
- The converter fault current comes from its mode: `k_sc` for GFL, and
  `i_max_pu` for GFM.
- The max case is IEC 60909, as today.

**Islanded** (new module `static/island_sc.py`):
- **The max case, with a synchronous source:** pandapower `calc_sc` with no
  `ext_grid` (spike 2), with the converters as IEC current sources.
- **The min case uses its own converter-aware method**, labelled "not IEC
  60909". IEC 60909-0:2016 lets full-converter sources be neglected in the
  min case, which pandapower follows (spike 3). For protection in an island
  that would be wrong, so:
  - GFM units stay energised at `k_gfm_min`·In;
  - GFL units are kept or dropped by `gfl_min_case` (default dropped,
    ledgered);
  - the gensets are taken from pandapower's min case.
  - Converter currents are added in phase **only** where the units share a
    fault-current control (reactive injection), and the report says so.
  - The verdict also uses the minimum online set at the island hour, with
    the largest source out.
- **An inverter-only island:** pandapower crashes here (spike 4). For a
  bolted fault fed by current sources through a passive network, all the
  injected current flows into the fault. So Ik'' = |Σ k_i·In_i|, referred
  to the fault bus's voltage, with the phase rule above.

**Protection sensitivity**, a screening and not a protection study:
- **Relay current, not bus current.**
  - The fault is computed with `branch_results=True`, and the check reads
    the current through each relay's branch.
  - On-feeder DER infeed reduces the current the upstream relay sees, and
    that is reported as "blinding".
  - The data are optional `i_pickup_ka` and `relay_branch` per relay
    (tagged), and the sensitivity factor s (default 1.5, assumed).
- **Current at the relay's operating time.**
  - A synchronous machine's current decays from Ik'' to Ik before a
    time-delayed overcurrent relay trips. Genset decrement is the classic
    way island protection fails.
  - Instantaneous relays are checked against I_b (the IEC μ factor).
  - Time-delayed relays are checked against Ik (the IEC λ factor), with the
    genset excitation as a tagged assumption: AVR with PMG field forcing, or
    without.
  - Converters stay at their current limit, with no decay.
  - pandapower does not compute μ or λ, so a small own module does, checked
    against the IEC formulas by hand.
- **The verdict** is "protection blind in island" when relay current < s ×
  pickup.
- **The ratio of grid-connected Ik''max to island relay current**, reported
  per relay. It is the setting-group question for the protection engineer.
- **The GFM current-limit sensitivity (Q8):** the island min case and the
  verdicts are rerun at each `i_max_sensitivity_pu` value. The report shows
  whether oversizing the inverter turns a blind relay into a pass.

**Tests:**
- **Genset-only island:** the IEC formula with K_G and R_G, by hand, using
  the spike-2 parameters. The 1.589 kA against 1.563 kA residual is
  explained before it is pinned.
- **K_S:** a genset behind a unit transformer, by hand.
- **Inverter-only island** equals Σ k·In by hand. A mixed island is the
  superposition.
- **A pin test** documents pandapower's IEC min-case omission, so an
  upgrade that changes it fails loudly.
- **Branch current:** a feeder with DER infeed shows the blinding by hand.
- **Decrement:** Ik with λ, by hand for both excitation assumptions.
- **The protection verdict** on both sides of s.
- **Grid-connected regression:** results are unchanged for converters, and
  changed for gensets only by the `gen` model, with the delta explained in
  the test.
- **The sensitivity:** in an inverter-only island, relay current scales
  linearly with i_max, by hand.
- Mutations.

### I5 as built (2026-10-12)

**`gridspine/static/island_sc.py`**
- `machine_net(campus, installed, island=False, case="max", gfm_override=None)`
  builds the fault net for both sides:
  - a genset is a pandapower `gen` behind x''d, with `rdss_ohm` from `rx_sc`
    and cos φ 0.8 (ledgered);
  - behind its own unit transformer it is a power-station unit, so pandapower
    applies K_S (new flag `unit_transformer_oltc: true`) or K_SO (false,
    the default). Without the `power_station_unit` flags pandapower does
    not apply K_S, which the hand test caught;
  - converters are current sources at `converter_k`: GFL `k_sc`, GFM
    `i_max_pu` (max) or `k_gfm_min` (min), UPS 0.
- `campus_fault_levels` (grid-connected) now uses `machine_net`. Its
  regression test converts GEN1 independently and shows the change is the
  machine model alone.
- `island_fault_levels(campus, online, gfl_min_case, gfm_override)`: max case
  by IEC 60909 with no `ext_grid`, or by the current-source solve when no
  genset is online; min case converter-aware, labelled `METHOD_MIN`, also
  with the largest source out.
- `current_source_fault`: its own nodal solve (Ybus of the fault's connected
  part, transformers at nominal ratio, no shunts), giving Ik'' and every
  branch's current. It replaces pandapower where pandapower crashes (spike 4)
  and gives the relay currents.
- **The spike-2 residual is explained:** IEC's K_G = c_max / (1 + x''d·sin φ)
  = 1.1 / (1 + 0.15·0.6) = 1.0092 gives 1.589 kA, which pandapower matches.
  The first review's 1.563 kA used K_G = 1.0261, which is not the IEC value.
- `mu(x, t_min)` and `lam(excitation, xd_sat, ik_sustained_pu)`:
  - μ = 1 for Ik''/IrG ≤ 2, else a + b·e^(−c·x) for t_min 0.02 / 0.05 /
    0.10 / 0.25 s. **The coefficients are as recalled, not checked against
    the standard: tagged assumed in the ledger.**
  - λ is a first pass, not the IEC curves: 1/x_d,sat without field forcing;
    with PMG forcing the datasheet's sustained current (new optional
    `ik_sustained_pu`, else 3 pu, assumed).
- `relay_check(campus, online, gfl_min_case, sensitivity)`: per relay the
  branch current (decayed by μ or λ for the genset share; converters held),
  the fault total, the bypass (on-feeder infeed: the blinding), the verdict
  at s × pickup (new requirement `relay_sensitivity`, default 1.5), the
  grid-connected Ik''max and its ratio, and the current at each
  `i_max_sensitivity_pu`.
  - **Change from the plan:** the largest-out current (`relay_n1_ka`) is
    reported, not judged. With its only source out a feeder carries no fault
    current and has nothing to clear, so a verdict there would only ever
    read blind.

**Campus YAML**
- A top-level `relays:` list: `name`, `branch`, `fault_bus`, `i_pickup_ka`
  (tagged), `timing` (`instantaneous` | `time_delayed`), and `t_min_s` for an
  instantaneous relay (tagged, one of the four μ times, default 0.02).
  Read into `Campus.relays`.
- The C1 ledger line that screened gensets as 1/x''d current sources is
  retired.

**Tests**
- 37 test functions in `test_island_sc.py`, `test_island_sc_parts.py` and
  `test_island_relays.py`, each against a hand value (K_G 1.589 kA, K_SO
  1.02005, K_S 0.96397, Σ k·In, radial and parallel branch splits, μ, λ, the
  blinding, both sides of s, the linear i_max sensitivity), plus the
  pandapower min-case pin.
- Mutation testing: 29 of 29 killed. The first round left 8 survivors,
  closed by new tests, removing a cap on μ, and fixing a mutant that changed
  nothing.

### I5b: unbalanced faults (L; owner Q9)

This increment comes straight after I5, in its own PR.

**Its own sequence-network code** (`static/island_sc_seq.py`). pandapower's
`fault="1ph"` cannot be used as-is (spike 6): it adds converter current
with no zero-sequence path, and it fixes every `gen`'s zero-sequence
earthing.
- **Positive and negative sequence:** from the campus network and the unit
  models.
- **Zero sequence:** built from the campus data:
  - transformer vector groups and neutral earthing per winding;
  - genset neutral earthing (solid, resistance + R_N, isolated);
  - earthing transformers;
  - cable `r0`, `x0`, `c0`. Typical values are drafted, tagged `assumed`.
- **Converters inject positive sequence only** by default, the common GFL
  behaviour. A GFM `neg_seq` capability is an optional, tagged field.
- **Faults:** single-phase-to-earth and phase-to-phase, grid-connected and
  islanded.
- pandapower's `fault="1ph"` is used only as a cross-check, where it is
  valid: solidly earthed, with no converters.

**The earth reference.**
- Opening the PCC can remove the system's only earth reference, e.g. when
  the MV system is earthed only through the grid transformer's star point.
- The code detects "no zero-sequence path in the island" and reports it as
  a **headline finding for the island design**.
- That is a client-facing risk, not a footnote.

**Earth-fault protection sensitivity:**
- an optional `i_pickup_e_ka` per relay;
- the island earth-fault relay current ≥ s × pickup, on branch current, as
  in I5;
- the verdict "earth-fault protection blind in island" when it fails.

**Tests:**
- 1-phase and 2-phase faults with a solidly earthed transformer, against
  the symmetrical-component formulas by hand. pandapower agrees on that
  case.
- A positive-sequence-only converter adds nothing to the zero-sequence
  current, by hand.
- An isolated neutral gives zero earth-fault current, by hand.
- A pin test documents pandapower's 0.315 kA on an unearthed side with a
  sgen.
- An island that loses its only earth reference is reported as such.
- Mutations.

### I5b as built (2026-10-12)

**`gridspine/static/island_sc_seq.py`**
- **One linear system per fault.** It holds the three sequence networks and
  the fault's own three equations:
  - Y1·dV1 + e_f·I1 = I_conv, with V1 = c + dV1 (IEC's equivalent source);
  - Y2·V2 + e_f·I2 = 0;
  - Y0·V0 + e_f·I0 = 0.
  - **Not determinable:** a fault the passive network cannot carry is
    reported as such, never as a number. Example: positive-sequence-only
    converters with no negative-sequence path.
  - The fault currents are unique whenever the system is consistent.
- **`sequence_net(campus, sources, island, case, ...)`** builds the
  networks:
  - cables: Z0 from `r0`/`x0`, else drafted as R + 3·0.727 Ω/km and X0 = X
    (a 25 mm² copper screen, assumed); C0 = C;
  - transformers: the rated ratio as an off-nominal tap (110/21 kV on a
    20 kV bus), K_T, and the zero sequence by windings (rules below);
  - gensets: K_G on Z1, Z2 and Z0, and 3·R_N uncorrected. x2 = x''d and
    x0 = 0.4·x''d unless given; unearthed without island data;
  - converters: I5's k, with neg_seq = k2 as an inductive admittance;
  - the grid: x0x / r0x0, by default X0 = X1 and R0/X0 = R/X;
  - earthing transformers.
- **Zero-sequence winding rules:**
  - earthed star to earthed star: series;
  - earthed star against a delta: a shunt on the star's bus;
  - anything else: open.
- **IEC 60909-0:2016 adds converter currents by magnitude.** Each converter
  is therefore injected at −arg Z1_fj, so its share of V1 at the fault is in
  phase with c. That reproduces I5 and pandapower for mixed islands, and
  IEC's 3·|Z1|/|Z1+Z2+Z0| converter term for earth faults.
- **neg_seq keeps the converter at its limit:** |I1| + |I2| ≤ k·In, with both
  scaled together (a fixed point). In a converter-only island this gives
  Ik1 = 1.5·k·In and Ik2 = (√3/2)·k·In, whatever k2 is.
  - **Change from the plan's wording:** an uncapped admittance would have
    given 3·k·In, twice the current limit and optimistic for protection.
- **Inside a power-station unit** (a fault at the genset's own bus), the
  genset takes K_G and its unit transformer no correction, as pandapower
  does.
- **Studies:**
  - `unbalanced_fault_levels`: Ik1, Ik2 and Ik3, max and min, per bus,
    grid-connected or islanded, plus `earth_path`, `earth_assumed`, and
    `ic_e_ka` (the capacitive earth-fault current √3·ω·C0·Un of an
    unearthed zone, not IEC 60909);
  - `earth_reference`: earthed grid-connected, earthed in island, lost on
    islanding, and earthed only on assumed data;
  - `earth_fault_relay_check`: the residual 3·I0 through the relay's branch
    in the island min case, against s × `i_pickup_e_ka`, with the
    grid-connected value beside it.

**Campus YAML**
- Transformer `vector_group` (untagged). Without it, Dyn11, or YNyn11 when
  the HV earthing is given; a neutral brought out without its earthing is
  solid. Each such default is listed in `Campus.assumptions`.
- **Refused:** earthing on a delta winding, and solid or resistance earthing
  on a star without N.
- New data:
  - cable `r0_ohm_per_km`, `x0_ohm_per_km`, `c0_nf_per_km`;
  - PCC `x0x_max/min` and `r0x0_max/min`;
  - top-level `earthing_transformers`: {bus, x0_ohm, r_n_ohm?};
  - relay `i_pickup_e_ka` (a relay needs at least one pickup; I5 judges only
    the relays with a phase pickup);
  - genset `x2_pu` and `x0_pu`.
- A campus without the new data builds an identical pandapower net.

**Checked against**
- **pandapower `1ph` and `2ph`**, max and min, on a solidly earthed net with
  no converters: equal at every bus to 1e-6.
- **The 3-phase fault equals I5 and pandapower to 1e-9** on these cases:
  - genset;
  - power-station unit with K_SO or K_S, inside and outside the unit,
    islanded and grid-connected;
  - converters only;
  - a mixed feeder;
  - the off-nominal grid-connected campus;
  - a STATCOM.
- **One explained difference:** I5's own min-case solve sends every
  converter ampere into the fault. IEC's distribution factor sends some into
  a genset that is not behind the converter. That is 0.5 % at the end of the
  test feeder.
- **Hand values:**
  - Ik1 and Ik2 behind a Dyn11, and with an LV neutral resistor;
  - off-nominal YNyn with an HV neutral resistor, and YNd on its HV side;
  - YNy and Yyn passing no zero sequence;
  - genset earthing: solid, resistance, isolated;
  - the drafted cable at 20 °C and at 80 °C;
  - the earthing transformer;
  - IEC's converter term;
  - the zero-sequence current divider that blinds an earth-fault relay.
- **Pinned:** pandapower gives k·In (0.762 kA) for an earth fault on an
  unearthed delta with a converter (spike 6). The sequence networks give 0.

**Tests and mutations**
- 87 tests in four files:
  - `test_island_sc_seq.py`;
  - `test_island_earth.py`;
  - `test_campus_sequence_data.py`;
  - one more in `test_island_relays.py`.
- **Mutation testing:** 42 of 42 killed. Round 1 left 15 survivors:
  - two were dead code and were removed: the scale clamp, and the SVD
    uniqueness check (consistency implies uniqueness, as shown above);
  - 13 were closed with hand-oracle tests.

### I6: first-pass frequency check — aggregated inertia and droop — step 4a (M)

**New module: `static/frequency.py`** (numpy/scipy only; no pandapower).

**The model.** A single-bus aggregate swing equation:

  (2·H_sync·S_sync / f0) · dΔf/dt = Σ_i ΔP_i(t) − ΔP_event(t) − D·P_load·Δf/f0

- H_sync·S_sync is the sum of H·S for the online gensets and H_v·S for the
  VSMs.
- Each ΔP_i follows its unit's `control` (table above):
  - **genset:** governor lag T_g, droop R, a load-acceptance step limit, a
    start delay when cold, P ≤ P_max;
  - **GFM droop, in its native form:**
    - a filtered measured-power state, τ_f·dP_f/dt = P − P_f;
    - the unit imposes the bus frequency, f = f0 − R·f0·(P_f − P0)/P_n;
    - on the shared bus this gives P = P0 − (P_n/R)(Δf + τ_f·dΔf/dt)/f0, so
      its τ_f/R term acts as inertia.
    - Above i_max or its P limit, it becomes a constant-P current source,
      and its inertia term goes.
    - So a `seamless` island with only a droop BESS is well-posed, while
      H_sync = 0.
  - **VSM:** H_v·S_n in the swing, with its steady-state gain 1/R about ω0
    (that damping is the droop; no separate damping term);
  - **GFL frequency-watt:** deadband, delay, ramp and limit;
  - **GFL PQ:** none;
  - **UPS:** on line unless `transfers_on_islanding`. If it transfers, it
    walks back in over `walk_in_s`. If |Δf| leaves its window, it drops off
    (flagged), and its battery autonomy is checked against the time to
    recover.
- The load damping D defaults to 0. A data centre is mostly constant power,
  so this is the conservative choice; ledgered.
- **When every grid-forming source saturates** and no synchronous machine
  is online, the result is "frequency collapse: no grid-forming headroom",
  not a number.

**ΔP_event.**
- At the I3b island hours, E1 uses I4's ΔP_AC, the one shared definition.
- At other hours, E1 uses the lossless `dp_up_mw` / `dp_down_mw` from I3a.
- The difference, the island losses, is reported.

**Events:**
- **E1: unplanned islanding at hour t.** An exporting hour gives
  over-frequency.
  - Under `seamless`, the BESS forms the island at t = 0, and the gensets
    join after `start_s` + `sync_s` and take load at `ramp_pu_per_s`. The BESS energy used
    before they join is reported against the I2a bridge reserve.
- **E2:** the largest load step: a chiller restart, or a UPS walk-in block.
- **E3:** the largest unit trip in the island.
- **E4: `ups_bridged` start.** The bus is dead, the gensets start after
  `start_s`, and the load is picked up in `pickup_blocks`.
  - **The bridge check (Q1):** the UPS's stored energy e(t−1) (from I3a)
    must last ≥ `bridge_s`, and ≥ `start_s`
    plus the time to pick up the last block.
- **E5:** PV loss in the island (cloud).
- **E6: `planned` islanding.** The gensets and BESS ramp to cover the
  import, then the PCC opens with ΔP ≈ 0. The ramp time is reported.

**Metrics:**
- RoCoF at t = 0⁺, and RoCoF over `rocof_window_ms`;
- the nadir and the time to reach it;
- Δf_qss;
- the time to return to within the band;
- headroom and current saturation flags;
- UPS window violations.

**Limits (Q2).**
- Every metric is judged against the most sensitive equipment in the
  island: the UPS input window, the chiller and drive `f_trip_hz`, and the
  genset class limits. The profile defaults apply only where nothing is
  entered.
- The `transition` limits apply during the event; the `steady_island`
  limits apply after it.
- The report names the **binding limit** for each failure, e.g. "UPS
  window, 18:00, nadir 47.1 Hz against 47.5 Hz".
- **The GFM current-limit sensitivity (Q8):** E1 and E2 are rerun at each
  `i_max_sensitivity_pu` value.

**Where it runs.**
- E1 runs at **every hour**: it takes milliseconds, so it doubles as a
  check on I3b's choice of hours.
- E2–E6 run at the island critical hours.

**EMT/RMS recommendation flags:**
- the nadir margin is below a set threshold;
- GFM units saturate during the event;
- SCR < 3 at the PCC with a large GFL share;
- a GFM share is high in a weak island.

**Labelled a screening.** It has no voltage dynamics, no inter-unit
oscillation and no current-limit dynamics.

**Tests against analytical results:**
- **Inertia only:** no response and a constant ΔP give a linear ramp, with
  RoCoF exactly ΔP·f0/(2·H·S).
- **One governor:** a single first-order governor with inertia and no
  limit. The nadir and its time match the closed-form second-order
  solution within 0.1 %.
- **Settled frequency:** Δf_qss = ΔP / Σ K.
- **D'Arco–Suul**, with two **independently coded** models: native droop
  (filtered P, imposed frequency) against a VSM with H_v·S_n = τ_f·P_n/(2R)
  and a steady-state gain 1/R about ω0. The traces agree.
  - **The case:** a genset with H 1.5 s on 10 MVA, plus a BESS with P_n
    10 MW, R 0.04 and τ_f 0.1 s, and a 4 MW step.
  - **Pinned in closed form:**
    - RoCoF at 0⁺ = ΔP·f0 / (2·H·S + τ_f·P_n/R) = 4·50/(30 + 25)
      = 3.636 Hz/s;
    - Δf_qss = ΔP/ΣK = 4/(5 + 5) = 0.40 Hz.
  - **Pinned from the simulation of both models** (the re-review's values,
    with the I1 genset defaults R 4 % and T_g 0.5 s):
    - RoCoF 2.88 Hz/s over 100 ms and 1.09 Hz/s over 500 ms;
    - a nadir of −0.555 Hz at 0.415 s;
    - settling at −0.40 Hz.
  - **The rejected lag model** gives 6.667 Hz/s at 0⁺, so the test tells
    the two apart.
- **Droop BESS alone:** a droop-only island (H_sync = 0) gives the
  closed-form first-order response.
- **Saturation:** it deepens the nadir monotonically, and an isochronous
  genset recovers to 0.
- **Consistency with I4:** E1 run with I4's ΔP_AC at an island hour gives
  I4's Δf_qss within 1 mHz.
  - These are two code paths, the pandapower slack with its outer loops
    and the ODE's steady state, fed the same ΔP and the same P_n-based K
    (N1).
  - It is run on a case without saturation and on a case where a unit
    saturates.
- Mutations.

### I6a as built (2026-10-13)

**Split** (this session's decision, recorded here): I6 lands in two PRs.
- **I6a**, this one, is the engine, the metrics and limits, and E1, E2, E3
  and E5, against every analytical oracle above.
- **I6b** adds:
  - E4 (`ups_bridged` pickup, the bridge check) and E6 (planned islanding,
    the ramp time);
  - the UPS walk-in and its window drop-out with the autonomy check;
  - the Q8 i_max rerun;
  - the EMT/RMS flags;
  - the hour sweeps (E1 at every hour, E2–E6 at the I3b hours).
- I6b waits for I3a/I3b, which carry the hourly ΔP, `dp_up_mw` /
  `dp_down_mw` and e(t−1).
- **Owner split of 2026-10-13:** the other session keeps the pypsa-gui track
  (I2b → I2c → I3a → I3b → I9); this session takes I6 and I8's PSS/E path.

**`gridspine/static/frequency.py`** (numpy only)
- **`simulate(units, dp_event, t_end, dt=1 ms, damping=0)`** solves the
  single-bus aggregate swing equation with fixed-step RK4. Each `Unit`
  follows its control:
  - **genset:** governor lag T_g and droop. An isochronous governor is a PI
    with T_i 2 s, assumed. ΔP_m is clamped to the load-acceptance step plus
    the ramp since joining, and P to [0, P_n]. A cold genset joins at
    start + sync from P = 0.
  - **droop GFM:** K·τ_f in M, and −K·Δf.
  - **VSM:** 2·H_v·S_n/f0 in M, and −K·Δf.
  - **GFM limits:** at its P range or i_max·S_n (taken as MW), the GFM
    becomes a constant-P source and its M and K go. The saturated set is
    found by iteration at each evaluation, and the inertial power counts
    (it can saturate at 0⁺).
  - **frequency-watt:** deadband, delay, ramp and cap, with headroom (PV
    only curtails).
  - **PQ units:** no response.
  - With no machine joined and every GFM at a limit, the result is
    `COLLAPSE` ("frequency collapse: no grid-forming headroom").
- **`native_droop_reference(genset, gfm, dp)`** is the D'Arco–Suul
  cross-check, coded independently. Its states are the GFM's filtered P_f
  and the genset's ΔP_m. The imposed frequency, differentiated, and the
  genset swing are solved together as a 2×2 system each step.
- **`metrics(trace, window_ms, band_hz)`:**
  - RoCoF at 0⁺ and over the window;
  - the extreme Δf (the nadir, or the peak for a surplus) and its time;
  - Δf_qss;
  - the last exit from the band around Δf_qss;
  - the saturation times.
- **`judge(metrics, frequency_limits, equipment)`:**
  - `transition` limits during the event, `steady_island` limits after it;
  - each piece of equipment as (label, f_low, f_high);
  - the **binding limit is the one exceeded most relative to what it
    allows** (f0 − f_min, f_max − f0, the RoCoF limit, the band), so a Hz/s
    limit and a Hz limit compare. Raw exceedance would mix units; a test
    pins a case where the two orderings differ.
- **Events:** `e1_islanding`, `e2_load_step`, `e3_unit_trip` (the unit's
  output and its response go) and `e5_pv_loss`.
- **`units_from_campus(campus, rows, online, cold)`** reads I4's unit plan
  (`island_flow._build`), so P0 and K = P_n/R are shared with I4.

**Checked against**
- **Inertia only:** RoCoF = ΔP·f0/(2·H·S) exactly, a linear trace.
- **One governor:** the exact solution of the linear system (matrix
  exponential); nadir and time within 0.1 %.
- **Δf_qss = ΔP/ΣK** with three references.
- **D'Arco–Suul:**
  - the engine's droop and VSM forms against the native model, within
    1e-7 Hz over the whole trace;
  - 3.636 Hz/s at 0⁺ and −0.40 Hz settled;
  - **every simulated value the plan pinned:** 2.88 Hz/s over 100 ms,
    1.09 Hz/s over 500 ms, and −0.555 Hz at 0.415 s;
  - the rejected lag model would give 6.667 Hz/s.
- **A droop GFM alone:** first order with time constant τ_f.
- **Saturation:**
  - the nadir deepens monotonically;
  - the current limit acts like the P limit;
  - the absorbing side works;
  - saturation can start at 0⁺ on the inertial power.
- **Isochronous** returns to 0. **Collapse.**
- **Cold genset:** the join, and the ramp counted from the join.
- **Load acceptance:** the step and ramp.
- **Frequency-watt:** the settled share by hand, its delay, deadband and
  no-headroom cases, and its ramp and cap.
- **Load damping.**
- **I4:** E1 with I4's ΔP_AC settles at I4's Δf within 1 mHz, without
  saturation and with the genset at its P limit.

**Tests and mutations:** 32 tests in `tests/gridspine/test_frequency.py`.
Mutation testing killed 32 of 32. Round 1 left 9 survivors, closed by the
extra cases above.

### I6b as built (2026-10-14)

**Scope.** This PR covers the I6a split's I6b items: E4, E6, the UPS, Q8,
the EMT/RMS flags and the hour sweeps. **One item waits for I3b:** the
wiring into `drivers/campus_study.py`, which passes I3b's island critical
hours to `campus_frequency_study`. The sweeps take the hours as an argument.

**The UPS in the engine** (`Unit` model `ups`):
- It carries its IT load `it_mw` on its battery when it is off line:
  - at an islanding (`simulate(..., islanding=True)`, which E1 sets) if
    it `transfers_on_islanding`;
  - whenever |Δf| leaves `f_window_hz`. That is a drop-out, logged at the
    step it happens.
- **Walk-in.** Back inside the window, it walks the load back in linearly
  at `it_mw / walk_in_s`. A UPS that transfers starts that walk-in at
  t = 0, so its walk-in ends at `walk_in_s`, as I2b's "late" test
  assumes. If the frequency leaves the window again, it drops again.
- **Effect on the balance.** The IT load on the battery is relief to the
  island balance, a discrete state applied after each RK4 step, like the
  frequency-watt ramp. The relief is held over each step, so it lags a
  continuous ramp by rate·dt/2. A test pins that bound at 1 ms and at
  0.1 ms.
- **`UpsLog`** records:
  - the drop times;
  - the battery energy, which is exact for a linear walk-in (L_it·walk_in/2);
  - when the load is back on the island (`None` if it is still on the
    battery at the end);
  - `autonomy_ok`, true only when the load is back and the energy given is
    within e(t−1).
- **`units_from_campus`** gives a UPS the hour's draw of its `it_load`. Its
  energy is `soc[uid]`, I3a's `soc_start_mwh`, when given, and otherwise the
  campus `e_mwh`. Gensets now carry `start_s` and `sync_s`, and
  `ready_s` is their sum.

**E4, `e4_ups_bridged`** (`ups_bridged`):
- **The start.** The bus is dead and the UPSs carry the IT load. The
  `genset_redundancy_n` largest gensets fail to start (N+k, as I2b's
  pickup row). The rest are ready at the slowest one's `start_s + sync_s`.
  That is the join I2b uses; the plan text said `start_s`.
- **The pickup.** The blocks are picked up by a self-advancing `Pickup`
  event. The first block is taken at the ready time. Each next block is
  taken once Δf is within the band of its settled value (−ΣP/ΣK, or 0 with
  an isochronous genset) and |RoCoF| ≤ 0.05 Hz/s. Both thresholds are
  assumed and ledgered; a real controller may wait a fixed interval.
- **Judging.** Each block gets its own `Metrics` and is judged against
  the limits. A pickup is `complete` only if every block was taken and the
  frequency settled after the last.
- **The Q1 bridge check.** Each UPS's e(t−1) at its IT load must last
  max(`bridge_s`, ready + the last block's pickup time). An incomplete
  pickup fails it.

**E6, `e6_planned`** (`planned`):
- **The take-over.** The units take over the import before the PCC opens:
  - a GFM moves at once (a converter ramps in milliseconds; ledgered);
  - a genset ramps at `ramp_pu_per_s` from its join, a cold one after
    start + sync;
  - a frequency-watt unit moves at its ramp;
  - the others hold their dispatch.
- **The ramp time** is the first time their room covers the import. It is
  found by bisection on a monotone sum.
- **The share** is proportional to what each unit can give at that time.
- **The opening** is then simulated on the shifted dispatch, with the
  `residual_mw` left (0 by default).
- **No room.** When the units cannot cover the import, the result is a
  shortfall, not a time.

**Q8, `i_max_sensitivity`.** It reruns any event with every GFM's current
limit at each `i_max_sensitivity_pu`, on S_n.

**EMT/RMS flags, `emt_flags`.** Each recommends a study, with assumed,
ledgered thresholds:
- the nadir margin is below 20 % of the transition limit's allowed
  deviation, on the side the frequency went;
- a GFM saturates;
- SCR < 3 at the PCC (S_k,min over the grid-following MVA) with more than
  30 % grid-following;
- the island SCR < 3 (I5's minimum fault level at the weakest converter
  bus, over the converter MVA) with more than 50 % grid-forming;
- the frequency collapses.

`emt_inputs(campus, rows)` computes the shares and the two SCRs.
`equipment(campus)` gives `judge` each UPS's window, f0 ± `f_window_hz`, and
each load's `f_trip_hz`, on its own side of f0.

**The sweeps.**
- **`e1_every_hour(campus, hourly, island_hourly, island_unit_hourly)`** runs
  E1 at every `seamless` hour on I3a's lossless 0⁺ steps:
  - `dp_up_mw` is an import lost, and `dp_down_mw` an export lost; each
    is run where it is above 0.
  - The units are those at the hour. A genset that I3a's `online` says is
    off starts cold.
  - A UPS that transfers is left out, because I3a's steps already net its
    transfer.
  - A UPS that stays on line is kept, so a drop-out from its window is
    seen (`ups_drops`). The first mutation run found this: dropping every
    UPS hid it.
  - It runs at 5 ms over 10 s, about 30 ms per event; at that step the
    plan's −0.555 Hz nadir is exact. Identical hours run once.
  - The tables are checked against their contracts.
- **`campus_frequency_study(campus, hourly, hours, island_unit_hourly)`** runs
  at the critical hours, in each of the campus's scenarios:
  - **`seamless`:**
    - E1 runs on I4's ΔP_AC, with the UPS transfers and walk-in. Its
      losses are reported as ΔP_AC minus the lossless import.
    - Each GFM's energy from the islanding until the cold gensets join
      is reported against its e(t−1) (I6's E1 item, in `bridge`).
    - From I4's island dispatch at nominal frequency (secondary control
      has restored it; ledgered):
      - E2 is `load_step_mw`, else the largest pickup block, else the
        hour's largest load;
      - E3 trips the unit with the largest |P|;
      - E5 loses the island's PV output.
    - Q8 reruns E1 and E2.
  - **`ups_bridged`:** E4, with I3a's `p_ups_it_mw` and `soc_start_mwh`.
  - **`planned`:** E6 on the same ΔP_AC.
  - **Output.** Every event is judged against the limits and the
    equipment, and flagged for EMT/RMS where it applies. The tables are
    `events`, `losses`, `bridge`, `planned` and `ups`. One hour of the test
    campus takes about 6 s.

**Tests:** 49 in `tests/gridspine/test_frequency_events.py`, against hand
oracles:
- **The UPS:**
  - a transferring UPS is the ramped event, within the discretisation
    bound, and its battery energy is exactly L_it·walk_in/2;
  - on line inside its window it changes nothing, bit for bit;
  - it drops at the first sample outside its window, and the trace is
    unchanged up to that sample;
  - it drops again at each excursion: by hand, 0.5 s and 2.5 s on an
    inertia-only ramp;
  - once dropped, its battery gives L_it from the drop to the end;
  - a transferring UPS stays on line in an event inside the island;
  - it stays on its battery when the settled frequency is outside its
    window;
  - the autonomy check is pinned on both sides.
- **E4:**
  - the first block equals the one-governor step response, within 1e-9;
  - each next block waits for recovery;
  - the frequency settles at −Σblocks/K;
  - an isochronous genset returns to nominal;
  - an over-large pickup does not complete;
  - the bridge is pinned on both sides of ready + the last pickup, and of
    `bridge_s`;
  - N+k drops the largest genset.
- **E6:**
  - the ramp time by hand: 3 MW at once, then 5 MW at 1 MW/s from a 15 s
    join, giving 20 s and the shares 5/3;
  - the shortfall;
  - an export taken back at once, on the storage, and on a genset by its
    room down;
  - the residual opening against the engine run by hand, on a dispatch
    where the shift matters;
  - the frequency-watt ramp, without its delay.
- **Q8:** the limits on S_n, with the nadir rising with the limit.
- **The flags:** each at its threshold, on both sides; nadir margins at
  −2.0 and +1.2 Hz.
- **The campus:**
  - the UPS's IT draw and e(t−1);
  - the equipment on both sides of f0;
  - the EMT inputs by hand;
  - `e1_every_hour` against the engine by hand;
  - identical hours run once, and hours with the same step but other units
    run apart;
  - a UPS on line is kept and one that transfers is not;
  - a table off its contract is refused;
  - the study's E1 on I4's ΔP_AC settles at I4's Δf within 1 mHz;
  - each scenario's events. E2 takes the largest of unequal blocks. The
    bridge uses I3a's IT load (20 MW, not the 25 MW draw) and its e(t−1);
  - the GFM energy until the join;
  - the missing requirements refused.

**Mutations.** 54 source edits, in four groups:
- **the UPS:** the transfer without an islanding, the window, the
  drop log, the energy, the walk-in, the online time, the autonomy, the IT
  draw and e(t−1);
- **E4:** both recovery criteria, the settled value, isochronous, N+k,
  the ready time, completion and the bridge;
- **E6:** the genset join, the GFM and frequency-watt room, the room
  down, the share, the shifted opening and the shortfall;
- **the rest:** Q8 on P_n, the flags, the equipment side, the EMT
  inputs, the sweep's cold gensets, UPS rule, direction and cache, and the
  study's lossless import, ΔP_AC, E2 step, E3 unit, I3a's IT load, island
  dispatch and PV.

The first run killed 44. The ten survivors were closed:
- seven by the tests above;
- two (E2 and the bridge IT load) by fixture values that tell the
  alternatives apart;
- one by the sweep's UPS rule.

A 55th edit, which drops every UPS from the sweep, was added with that
rule. All 55 are killed.

### I6c as built: the driver at the I3b hours (2026-10-14)

**What waited for I3b** is wired into `gridspine/drivers/campus_study.py`,
in additive functions, on a ranked run.
- **`island_hours(run_dir)`** gives the island critical hours: the
  selected hours that an `ISLAND_CRITERIA` reason picked. Hours that only a
  base criterion picked are not island hours.
- **`island_frequency_campus(run_dir, every_hour=True)`**
  - **Refuses** a campus without island requirements, and a run without
    the island tables.
  - **Runs:**
    - `e1_every_hour` on the tables, when `seamless` is a scenario;
    - `campus_frequency_study` at the island hours, with I3a's per-unit
      table.
  - **Writes:**
    - `campus_freq_e1_hourly.csv`, `campus_freq_events.csv`,
      `campus_freq_losses.csv`, `campus_freq_bridge.csv`,
      `campus_freq_planned.csv` and `campus_freq_ups.csv`;
    - `campus_freq_summary.json`.
  - **Fixed columns.** Each table carries its fixed columns whatever
    events ran, header only where it has nothing, so I9b reads one shape.
    The columns are `frequency.E1_HOURLY_COLUMNS`, `EVENT_COLUMNS`,
    `LOSSES_COLUMNS`, `BRIDGE_COLUMNS`, `PLANNED_COLUMNS` and
    `UPS_COLUMNS`; the summary's keys are
    `campus_study.FREQ_SUMMARY_KEYS`.
  - **The bridge table** holds E4's UPS rows (`kind` `ups`) and the GFM
    rows until the gensets join (`kind` `gfm`), under one `unit` column.
  - **The summary** holds:
    - the label, the ledger and the scenarios;
    - the island hours;
    - the failing event hours;
    - the hours where the bridge fails, where a bridge row has no e(t−1)
      to judge it and is not counted;
    - the hours where planned islanding is infeasible;
    - the hours where the every-hour E1 fails, and the ones among them the
      ranking did not select. That is the plan's check on I3b's choice.
- **`psse_campus(run_dir, hours=None)`** writes I8's bundle under `psse/`
  for each island hour, or for the given hours. Each is named
  `<campus>_p<period>_h<hour>` and carries the frequency ledger in its
  README. A missing hour is refused.

**Tests:** 12 in `tests/gridspine/test_campus_island_frequency_driver.py`,
on a run directory written by hand:
- the island hours;
- the sweep at every hour against the events at the island hours only;
- a missed hour, and a selected one that is not missed;
- the bridge on I3a's IT load (20 MW, not the 25 MW draw);
- an infeasible planned islanding;
- a GFM bridge row without e(t−1) not counted;
- skipping the sweep;
- every table's fixed columns and the summary keys, under both scenario
  sets;
- both refusals;
- the bundles per island hour, given hours, and a missing hour.

**Mutations:** 14 edits to the driver. 11 were killed on the first run. The
three survivors were:
- the bridge's None rows;
- the planned summary;
- I3a's per-unit table not passed on.

Each was closed by a test or a fixture value that tells the alternatives
apart. 14 of 14 are now killed.

### I4, I5 and I5b at the island hours, as built (2026-10-14)

**Owner, 2026-10-14:** this session writes the island-hours driver for I4,
I5 and I5b. It follows the I6c pattern, and the I9b panel reads its files.

**`gridspine/static/island_hours.py`** (new):
- **`island_cases(campus, rows, unit_rows)`** gives each case's units:
  - `steady`: every unit built in the hour's period (`status` 1);
  - `islanding`: the same, less the gensets not running at the hour.
    Whether a genset runs comes from I3a's `online`, else from the
    dispatch (`frequency.cold_gensets`).
- **`island_static_hour` / `island_static_study`** run:
  - **I4:** `island_flow` on the `steady` units, with its `check_gate`;
  - **I5 and I5b, in both cases:** `island_fault_levels`, `relay_check`,
    `unbalanced_fault_levels`, `earth_reference` and
    `earth_fault_relay_check`.
- **The tables** are tagged by (period, hour), or (period, hour, case) for
  short circuit. Each has fixed columns (`*_COLUMNS`), header only where it
  has nothing. `relay_check`'s per-limit columns (`relay_ka_at_<v>`, Q8) are
  long in `relays_imax`.
- **`assumed`, for the I9 report** (asked by the I9b session). The flow,
  fault-level, relay, unbalanced and earth-fault relay tables end in an
  `assumed` column. It names, `; `-joined as `ELEMENT.param`, the inputs
  whose `campus.params` source is `assumed` among the units in the row's
  case and the branches (`assumed_inputs`). Each model lists only what it
  reads:
  - **flow:** the droops, ratings and power factors, every branch field,
    and a load's pf (its draw is the dispatch);
  - **fault levels and relays:** k_sc, rx_sc, x''d, x_d,sat, i_max,
    k_gfm_min, cos φ and S_n, and the branches' series impedance;
  - **unbalanced and earth-fault relays:** the fault-level set plus
    x2/x0, R_N, the cable capacitance and zero sequence, and the defaults
    the model drafts where data is missing (a genset's x2/x0, a cable's
    zero sequence, a vector group or a neutral earthing).
  - **relays** add the default `relay_sensitivity`, the grid's max case,
    and the relay's own assumed pickup.
- **`models`** names the model behind each table (`MODELS`). The driver
  keys it by file name.
- **The ledger** says which cases apply in which scenario (`CASE_NOTE`).
  `islanding` is the seamless and planned instant. Under `ups_bridged` the
  bus is dead at 0⁺ and the gensets start cold, so only `steady` applies.
- **`summary`** (`SUMMARY_KEYS`) lists:
  - the hours not viable, with I4's reason;
  - the hours off the gate;
  - the blind phase and earth-fault relays, by case;
  - the buses whose earth reference is lost on islanding;
  - what cannot be determined: an earth-fault relay's verdict, or a bus
    whose unbalanced fault has no negative-sequence path.

**`drivers/campus_study.py`:**
- **`island_static_campus(run_dir)`** runs the study at `island_hours`,
  reading I3a's per-unit table when the run has the island tables. It
  writes `ISLAND_STATIC_CSV` and `campus_island_summary.json`.
- A campus without island data is refused.

**A fix to I6 on the way.** The frequency study built its units and I4's
ΔP_AC with `online=None`, so a unit not built in the period would form the
island and add inertia. Both now take `frequency.built(rows)`. `emt_inputs`
likewise counts only built sources. A genset that is built but idle still
counts, since it starts on islanding.

**Tests:** 20 in `tests/gridspine/test_island_hours.py`, plus 1 in
`test_frequency_events.py`:
- the two cases, from I3a and from the dispatch, with an unbuilt unit in
  neither;
- each table equals its function run by hand on that case's units;
- the genset raises the steady fault level;
- fixed columns, empty and full;
- the summary on hand-written tables;
- through the driver: the files, the island hours, I3a's `online` against
  the dispatch, and the refusal;
- the assumed inputs:
  - a given input is dropped, and a unit outside the island adds
    nothing;
  - each model names only what it reads;
  - given sequence data is not drafted;
  - the tables carry them, with a relay's own pickup;
- the gate problems in the flow row;
- the models, keyed by file through the driver;
- the case note;
- the I6 study without the unbuilt BESS.

**Mutations.** 42 source edits:
- **the cases:** islanding as steady, I3a's `online` ignored, every unit
  rather than the built ones;
- **the flow on the wrong units**, the gate text dropped;
- **each fault table on the wrong units**, and the Q8 limits lost;
- **the cable branch labelled as a transformer**, and I3a's per-unit table
  dropped;
- **each summary list emptied or widened**, and the ledger, models and case
  note lost;
- **`assumed`:**
  - the source ignored;
  - units outside the island counted;
  - a load's rating counted;
  - every branch field for every model;
  - the sensitivity, the grid fields, the drafted x2/x0, the cable zero
    sequence and the earthing assumption lost;
  - a relay's own pickup lost;
  - the flow and unbalanced rows given another model's list;
- **the driver:** the refusal, I3a's table, the hours and the models'
  file keys;
- **the I6 fix:** `built`, the EMT sources and I4's online set.

The first run, of the first 15 edits, left one survivor, the gate text,
which no failing gate reached. A test that forces the gate to fail was
added. On the full run all 42 are killed.

### I7: closing the loop — frequency cuts back into sizing (S–M; manual, owner Q6)

When I6 fails at hours T_fail, **heuristic** cuts are proposed for I2b at
those hours:
- **From a failed nadir:** a required H_sys(t) or headroom, by inverting the
  I6 closed-form nadir for the units' response parameters.
  - The nadir is nonlinear in H and K together when both scale with p_nom.
  - So the cut fixes the response parameters at the current solution, is
    linear in s_nom, and is labelled heuristic.
- **From a failed recovery:** a required droop gain.

**The user applies the cuts (Q6).**
- The panel previews the failed hours, each proposed cut and its estimated
  added cost.
- A cut not yet in the model has no dual, so the estimate is **primal**:
  the cheapest candidate asset that satisfies the cut, times the required
  ΔS. Optionally, a preview solve gives the exact figure. Either way, it is
  labelled an estimate.
- Only "apply cuts" re-solves the hub. Nothing applies automatically.
- Automatic application is reconsidered once a project's frequency
  parameters are mostly `datasheet` or `measured`.

Once the user applies the cuts, the hub is re-solved, and I3a, I3b, I4 and
I6 rerun. This repeats at most N times, by default 3. It is reported like
C11's loop: trial, verdict, cost.

**Tests:**
- a hand case that fails once and passes after one cut;
- the primal estimate equals the hand-worked asset cost;
- termination at N;
- no cuts when everything passes.

### E4 revised: N+k by unit and frequency restoration between blocks (2026-10-14)

**Why.** The I9b Data Center run failed `ups_bridged`'s bridge at all 9
island hours. The cause was E4's pickup never completing, not the UPS
energy: autonomy was about 655 s against `bridge_s` 600 s. Two causes, both
in E4, were put to the owner:
- **N+k removed the whole `GENSET_NEW`.** The draft dropped `unit_mw`, so
  the campus held one 36.7 MW genset, while I2b's N+k removes one unit.
- **Nothing restored the frequency between blocks.** The droop deviation
  added up, 0.25 Hz per 5 MW block, until the 9th block found no capacity.

**Owner, 2026-10-14: Q1 = A, Q2 = A.**
- **`unit_mw` is a campus genset field.** It is optional in a campus block,
  and the draft keeps it. `xd_pp` stays sidecar-only.
  `units_from_campus` carries it on `Unit.unit_mw`.
- **N+k by unit** (`_remove_units`). The k largest units fail to start, as
  I2b: a whole genset, or one `unit_mw` of a genset that has several. Its
  P_n, S_n, load step and ramp then scale down, and H stays on the
  remaining MVA. `dropped` names each removal, `"NAME: 1 x U MW"` for one
  unit.
- **Restoration between blocks.** Once a block settles, secondary or
  load-share control restores f0. The next block starts from nominal at the
  loading the earlier blocks left, each genset at its droop share, with its
  load-acceptance step and ramp counted afresh.
  - This is the same assumption as E2, E3 and E5, and it is ledgered.
  - Each block is simulated on its own, and its `Metrics` are judged from
    nominal.
  - "Settled" is Δf within the band of −block/ΣK (0 with an isochronous
    genset) and |RoCoF| ≤ 0.05 Hz/s.
  - The `Pickup` event and `_segment` are gone.
- The column tuples are unchanged.

**Tests** (test-first):
- the schema takes `unit_mw` in a campus block, and the draft keeps it;
- `units_from_campus` carries it;
- N+1 takes one 5 MW unit from a 20 MW genset, checked against the 15 MW
  genset by hand. Its load step scales too: the genset's 8.4 MW share of a
  9 MW block exceeds the 7.5 MW left. Two units both come from it; a whole
  genset with a larger unit goes first; a single-unit genset goes whole;
- equal blocks respond alike (the same nadir, each settling at −block/K);
- each block waits for the first settling of one step from nominal;
- each block starts at the loading the earlier ones left, so the third 4 MW
  block on a 10 MW genset finds 2 MW of room;
- the earlier tests, adjusted to per-block settling.

**Mutations.** 16 source edits:
- **N+k:** `unit_mw` ignored, the largest by rating not by unit, S_n not
  scaled, the step and ramp not scaled, the removal unnamed;
- **settling:** the RoCoF or the band criterion dropped;
- **restoration:** the loading not carried, the settled value summed over
  blocks, the isochronous rule lost;
- **the pickup:** completion without settling, the clock not advanced;
- **the field:** `unit_mw` refused in the schema, `xd_pp` let through,
  dropped by the draft, not carried to the unit.

The first run killed 15. The step and ramp scaling survived because no
block reached the step limit; a test was added where it does. All 16 are
killed.
### E4 performance: a steady-tail stop and one pickup per fleet (2026-10-14)

**Why.** On master `island_frequency_campus` took about 713 s on
eh_datacenter (the gatekeeper's profile). Each of the 9 island hours ran
E4 at about 79 s: 11 blocks of 600 s at 5 ms, 120,001 steps each. Two
changes caused it: #226 simulates each block on its own, and #238 computes
the genset bounds in every RK4 stage. A block settles in about 1.4 s, so
99.8 % of the steps were spent on a flat tail. The hours ran identical
pickups, because E4 resets the gensets' dispatch and join.

**Owner, 2026-10-14: option A.**
- **A steady-tail stop** (`_block_run`, `_steady_tail`).
  - Each block first runs `E4_FIRST_S` (20 s). The horizon doubles while
    the last `E4_STEADY_HOLD_S` (5 s) still show |RoCoF| above
    `E4_STEADY_HZ_PER_S` (1e-6 Hz/s), up to `t_end` (600 s).
  - It is a steadiness test, not a short fixed horizon. A slow island, an
    isochronous genset or a ramp-limited one, is run on rather than read
    early. Δf_qss is still the last sample.
  - It differs from the full horizon by at most the tolerance times the
    slowest time constant. The tests hold it to 1e-6 Hz.
  - `steady_stop=False` keeps the full horizon, and the equality tests use
    it.
- **One pickup per fleet.** `e4_ups_bridged(…, cache=)` keys the pickup on
  everything that reaches the simulation: the gensets left at N+k (reset),
  the blocks, band, settle, window, t_end, dt, f0 and the stop flag.
  `campus_frequency_study` shares one cache across its hours, and only the
  bridge check runs per hour.
- Out of scope: cheaper per-stage bounds (option B). `_hold` and `_clamp`
  are unchanged.

**Tests:**
- **eh_datacenter's fleet:** 4 × 10 MW and genset_new 36.67 MW in 10 MW
  units, N+1, 11 × 5 MW blocks. The run matches the 600 s run block by
  block: nadir, qss, RoCoF at 0⁺ and over the window, t_return,
  saturation, the verdicts, the block times, completion and the bridge.
  Each block needs one 20 s run, and it matches the gatekeeper's reference.
- **A ramp-limited and an isochronous genset** match the 600 s run. The
  ramp-limited one reads as not completing at a fixed 20 s; the stop runs
  it to 80 s, where it completes.
- **A block that never steadies** runs 20, 40, 80 and then 100 s (its
  t_end), and does not complete.
- **Two hours with the same fleet** at another dispatch, join and UPS
  energy share one pickup and keep their own bridge. A change in the
  blocks, dt, the gensets or f0 runs anew.
- **The study** runs as many simulations for 4 identical hours as for 1,
  with one bridge row per hour.
- **The steady tail** holds over its whole window, not one flat moment. A
  collapse ends the run, and a horizon shorter than the first run is the
  run.

**Measured** on eh_datacenter with the gatekeeper's scripts: 9 island
hours, all CSVs compared.

| | master | this change |
|---|---|---|
| `island_frequency_campus` | 726.1 s | 5.8 s |
| simulations | 99 | 11 |
| RK4 steps | 11,880,099 | 44,011 |

- Every output CSV is identical except `df_qss_hz`, which moves by at most
  3.2e-10 Hz between the stop and 600 s.
- Nadir, t_return, RoCoF, the verdicts, the bridge rows and the cuts are
  identical.

**Mutations.** 13 edits:
- the stop never taken, or taken at once;
- the doubling uncapped, or the first run uncapped;
- the tolerance loosened;
- the hold shrunk to one sample;
- a collapse not ending the run;
- the key without the gensets, the blocks or f0;
- the cache never filled, or not passed by the study;
- the bridge without the ready time.

The first pass left three: a horizon below the first run, the hold, and
the collapse. The last two tests were added for them, and all 13 are
killed.

### The trip floor: a run beyond protection is a trip, not a number (2026-10-14)

**Why.** The owner asked how −23.54 Hz could be valid. It is Δf, so that
trace reached about 26.5 Hz. `simulate` declared a collapse only when
nothing had headroom. With a genset joined, the linear model kept
integrating far below any protection, and the tables showed a nadir with
no physical meaning. `judge` already failed such runs.

**Representation (option 1, agreed with the gatekeeper).**
- `trip_floor(limits, equipment)` gives a `TripFloor`, from the lowest
  limit and the highest:
  - the transition and steady-island f_min and f_max;
  - each piece of equipment's low and high: a UPS window, or a load's
    `f_trip_hz`.
  - An undefined side (NaN) is skipped. Each side is named by what sets it.
- `simulate(…, floor=)` stops at the first sample beyond it. `Trace.trip`
  holds (t, what), for example "Δf below the 47.5 Hz floor (transition
  f_min)". `floor=None` keeps today's run.
- `Metrics.trip` is set, and the figures are NaN as for a collapse.
  `judge` binds "trip: … at t = 3.21 s" with `worst` inf.
- **The CSVs** get `trip_s`, next to `collapse_s`, in the sweep and study
  tables, E4 rows included.
- **The study and the sweep** pass the campus floor to every event, E1 to
  E6 and the Q8 reruns. It is in the sweep's and E4's cache keys.
- **E4:** a tripped block does not settle, so it reads `complete=False`.
  The blocks after it are not attempted and the bridge needs inf, as at a
  collapse. The trip is checked before the steady-tail stop.
- **I7** re-runs without the floor, so a tripped event gets the cuts of the
  same event without it. That is sound because the floor is at or below
  every limit `judge` checks: a run that passes never reaches it. As
  merged in #269, the floor changed the verdict only where `judge`'s
  largest-|Δf| reading had missed a failure (a dip that recovers into an
  overshoot past the other side's limit, gatekeeper). Since `judge` reads
  the lowest and the highest Δf (below), it changes the label and the
  figures, never the verdict.
- **Where a UPS window sets the floor,** the run stops before that UPS's
  transfer is modelled. The verdict is the same, because the window has
  failed.

**Contract.** `trip_s` is a new column, and nothing in pypsa-gui reads
`collapse_s`. The island report checks each CSV's header against the
column tuples. A header that is the contract without `trip_s` is still
read (`_LATER_COLUMNS`, I2c agreed): `trip_s` shows empty, with "written
before the trip floor: re-run for trip times", so an empty column never
reads as "no trip". The I2c and E2E sessions have been told.

**Tests:**
- the floor is the lowest limit, named; a UPS window can set it; NaN sides
  are skipped;
- a run inside the floor is bit-identical to the run without it;
- a run beyond it stops at the first crossing, with the trip, the label,
  NaN figures and worst inf, on both sides;
- E4 reads a tripped block as not completing, and the floor is in its
  cache key;
- the sweep reports the trip, and its cuts equal those of the sweep
  without the floor;
- the existing unbuilt-BESS test now reads that genset-only island as a
  trip, where it used to read +131 Hz;
- the study runs every event against the campus floor: E1 trips at the UPS
  window's 52 Hz ceiling, and an E4 block at the 47.5 Hz floor, whose
  pickup then does not complete.
- **Mutations:** 16 edits, 13 killed. Two of the three left are
  equivalent; the third is not strictly. Their guards stay as the
  gatekeeper asked:
  - skipping a NaN high (equivalent): `max` never picks a NaN after the
    first, defined limit;
  - the floor in the sweep's cache key (equivalent): that cache lives
    within one call and one floor;
  - `_settle_time` on a trip (not equivalent, untested): a runaway trace
    never settles, but a slow drift past the floor could sit within the
    band at low RoCoF before it trips and read as settled early. The
    trip guard in `_settle_time` is what rules that out.
- **eh_datacenter** with the gatekeeper's scripts: every CSV is unchanged
  against master to 1e-6, and `trip_s` is empty in every row (no hour comes
  near the floor). It takes 6.1 s.

### `judge` reads both extremes (2026-10-15)

**Gatekeeper, on #269:** `judge` read the low and the high limits on one
figure, `nadir_hz`, the Δf of largest magnitude. With asymmetric limits
(47.5 / 51.5 Hz) a dip to 48.2 Hz that recovers into an overshoot to
51.68 Hz passed on master: the peak check saw 48.2 Hz. The owner chose to
fix it in a small follow-up (coordinator, option 1).

- `Metrics` gains `df_min_hz` and `df_max_hz`, the lowest and the highest
  Δf over the event (NaN at a collapse or a trip, as the other figures).
- `judge` reads every low limit (transition f_min, each equipment low) on
  the lowest Δf and every high limit on the highest. A `Metrics` built by
  hand without them (NaN) is read on `nadir_hz` as before.
- `nadir_hz` and the event tables are unchanged: no column is added, and
  the binding text names the frequency it read.
- A trace on one side of f0 is judged exactly as before (its extreme is
  its lowest or its highest Δf). Only an event that crosses f0 can gain a
  failure, on the side its largest |Δf| is not on.
- The trip floor now never changes a verdict (see the trip-floor note).

**Tests:** the plan's genset alone, 4 MW deficit, then a 1.5 MW surplus at
4 s: Δf dips to -1.83 Hz and overshoots to +1.73 Hz. Against 47.5 / 51.5 Hz
it fails on "transition peak 51.73 Hz against 51.5 Hz", and read on the
largest |Δf| alone it passes. A UPS window's high side fails on the peak
the same way. The mirrored event fails "transition nadir 48.27 Hz against
48.5 Hz" and a chiller's f_trip on the dip.

**Mutations:** 10 edits (each side read on `nadir_hz` or on the other
side's extreme, the NaN fallback inverted, the extremes swapped or not
recorded, each equipment side swapped), all killed.

**eh_datacenter:** every `campus_freq*.csv` is identical to #269's run (no
hour crosses f0 that far).

### I7 as built: the gridspine cut derivation (2026-10-14)

**Owner, 2026-10-14:** the pypsa-gui island session takes I7. This session
writes the gridspine half, the cuts. The contract (`frequency.CUT_COLUMNS`,
`campus_freq_cuts.csv`) was agreed with that session before it was frozen.

**No closed form, the engine instead.** I6 has no closed-form nadir; it
integrates the swing equation. Each failing event is rebuilt exactly as the
study ran it (`_hour_units`, `_island_units`, shared with
`campus_frequency_study`) and inverted on the same engine, with every unit's
response parameters held at the current solution. The check and the cut
therefore cannot disagree, and each cut stays linear in s_nom.

**`cuts_for_event(units, run, limits)`** gives each failing event's cuts:
- **`droop_gain`:** when the settled frequency is beyond what any limit
  allows, ΔK = ΣK (|Δf_qss| / Δf_allowed − 1). Δf_allowed is the tightest of
  the qss band and the steady, transition and equipment limits. This is exact
  for a droop island, so `heuristic` is False unless a frequency-watt unit is
  in it.
- **`inertia`:** the least pure-inertia increment ΔM (MW·s, the I3a M = Σ
  H·S) for which the transient limits pass, found by bisection on a new
  `inertia` unit (H·S alone, no response, no limit). The target limits are
  RoCoF, and a nadir or peak only when the settled value already meets that
  limit; no inertia fixes a settled value. Each run is lengthened until the
  trace has settled, so a heavy island whose nadir comes late is not read as
  passing.
- **`headroom_up`/`headroom_down`:** what the saturated GFMs were asked for
  beyond their range, from the event re-run with their limits lifted.
- **Collapse, or no droop to scale,** gives `feasible` False with the reason.
- The rows of one event are alternatives; the user picks among them (Q6).

**`propose_cuts(campus, hourly, events, sweep, island_hourly,
island_unit_hourly)`:**
- **Events:** the failing E1, E2, E3 and E5 at the island hours, Q8 reruns
  aside, and E1 at every hour. No cut for E4 or E6.
- **`current`:** I3a's value, so a cut tightens the hub LP's own
  expression: `inertia_mws`, `k_mw_per_hz`, and the headroom summed over
  the units in the island. `required = current + delta`.
- **`note`:** says when the engine's M or ΣK differs from I3a's by more than
  2 % (for E2–E5, which start after the gensets join, it is expected), and
  when there is no I3a row.
- **Feasibility:** only `seamless` has a 0⁺ row in the hub (pypsa-gui's I7), so
  a cut in any other scenario is not feasible. `planned` gives no cut anyway,
  since E6 is its event.
- **Per (period, hour, scenario, kind):** the tightest feasible row, and
  beside it one infeasible row where an event at that hour has no cut (see
  below).

**`campus_study.cuts_campus(run_dir)`** writes `campus_freq_cuts.csv` after
`island_frequency_campus`, and refuses a run without it.

**From the gatekeeper's review of #228:**
- **The re-run is the table's run.** A study row (`campus_frequency_study`)
  is re-run at the study's step and horizon (1 ms, 20 s), and a sweep row
  (`e1_every_hour`) at the sweep's (5 ms, 10 s). `propose_cuts` takes both as
  `study` and `sweep_run`, and a test holds them to the two functions'
  defaults. The baseline starts at that horizon and is doubled until it has
  settled (`_settle_run`), so `Δf_qss`, the settled-value guard and ΔK come
  from the settled frequency. The bisection and the headroom re-run start
  from that settled length.
- **A failure the re-run does not reproduce** gets one infeasible row (kind
  `droop_gain` for a steady failure, else `inertia`): `binding` is the
  study's, and the note reads "re-run passes; not reproduced at dt …, t_end
  …". Before, it got no row at all.
- **The sweep's units:** `_sweep_units` is shared by `e1_every_hour` and the
  rebuild. A UPS that stays on line keeps the plan's IT load, as the sweep
  ran it, not I3a's.
- **ΣK and a saturated GFM:** see the saturated-event rule below. The droop
  cut of such an event comes from the run with the GFM's range lifted, where
  its gain is real, and counts no unit at a limit (below).

**From the pypsa-gui I7 session's end-to-end run (hand hub, #228):**
- **A saturated event.** When a GFM saturates, the trace runs away. Its
  droop and inertia inversions came out absurd: 726 MW/Hz for a 20 MW step
  against 1 Hz, and the loop grew the BESS 10 → 1672 MW. Now only the
  headroom cut is read from that trace. The event is re-run with the
  saturated GFMs' range lifted (the headroom cut applied), and the droop and
  inertia cuts come from that re-run (`_saturated_cuts`); their derivation
  says so.
- **E3, a unit trip.** I3a's M and ΣK include the tripped unit, and growing
  it grows what is lost. A cut on the total can't fix the event. Every E3 row
  is `feasible` False, and its note gives what the units left need ("a unit
  trip needs N-1 cover from the other units, not a cut on the total"). An
  N−1 form excluding the tripped unit would need a contract change and a hub
  LP constraint that I3a does not have yet.
- **A unit at its limit in the droop cut.** In the two-former hub, with the
  BESS's range lifted, the genset sits at 15 MW. ΣK (|Δf_qss| / Δf_allowed −
  1) counted its 7.5 MW/Hz and asked for 29.7, where 12 is right. The droop
  cut now comes from each droop unit's settled ΔP_i: at the tighter settled
  value a unit gives min(ΔP_i, K_i Δf_allowed), so ΔK = Σ max(0, |ΔP_i| −
  K_i Δf_allowed) / Δf_allowed (`_droop_cut`). That is the old formula on a
  linear droop island, and exact with a unit at its limit. Its note names
  the unit, and the row is `heuristic`, since the hub's total ΣK still
  counts that unit's gain.
- **An infeasible row never hides a feasible one.** The E3 rows are always
  infeasible (required inf), so under "the largest required per key" they
  would have masked E2's feasible cut at the same hour. The I2c session
  asked for this rule, which its loop reads unchanged: per key, keep the
  tightest feasible row and, beside it, one infeasible row.
- **No GW-scale cut is offered.** A droop or headroom cut beyond `CUT_CAP`
  (100) times `current` is infeasible, with a "not offered as a cut" note.
  The inertia bisection already stops at that ceiling.

**Also, from the gatekeeper's review of #226:** E4's joined trace no longer
repeats an instant at a block boundary. Each block after the first starts
just after its 0, and a test holds `diff(t) > 0`.

**Tests:** 35 in `tests/gridspine/test_frequency_cuts.py` (37 with the parametrised cases):
- **inertia:** the closed-form oracle (the one-governor nadir inverted by
  matrix exponential, matched within 0.5 %, and within 1 % on a heavy island
  that needs the longer runs); the RoCoF cut f0 ΔP / (2 RoCoF_max) exactly;
  the cut applied passes, and 3 % less does not;
- **headroom:** the saturated GFM's shortfall removes its saturation, and
  2 % less does not; the absorbing side asks for headroom down;
- **droop:** K_req = ΔP / Δf_allowed exactly, with the tighter steady limit
  taken; a settled value beyond the nadir limit asks for droop, not inertia;
- **not fixable:** collapse, and an isochronous island;
- **on the campus:** current from I3a and the note, the engine value without
  I3a, the tightest per hour, no Q8 or E4 cuts, the scenario rule, the
  every-hour E1, an empty table with its columns;
- **the driver,** with `current` from the run's I3a tables;
- **after the mutation run:**
  - an equipment nadir alone asks for inertia;
  - M and ΣK are counted as I2b counts them;
  - the droop cut is exact unless a frequency-watt unit is in the island;
  - an E3 cut is inverted without the tripped unit;
  - the every-hour cut leaves a transferring UPS out, as the sweep does.
- **after the review of #228:**
  - a failure that shows only after 10 s still gets its cut, and the cut is
    exact on the settled value;
  - the rebuilt E1, E2, E3 and E5 reproduce the study's rows at 1 ms, 20 s;
  - the rebuilt sweep event reproduces its row, with a UPS that stays on
    line and drops out, and I3a's IT load would not;
  - an unreproduced failure gets an infeasible row;
  - the cut defaults are the study's and the sweep's;
  - a saturated event takes its droop cut from the run with the headroom
    (K_req = ΔP / Δf_allowed with the GFM's gain), and a nadir only the
    runaway trace breaks asks for no inertia;
  - an E3 cut is infeasible, and its note gives the units left's need;
  - the two-former hub (coordinator's regression): headroom ≤ ΔP, ΔK ≤ ΔP /
    Δf_allowed, M + ΔM ≤ f0 ΔP / (2 RoCoF_max); the droop cut is exact with
    the genset at its limit (17 MW/Hz on the BESS); and with all three
    applied the hub passes every limit;
  - a cut beyond the cap is not offered;
  - the tightest feasible row and the E3 infeasible row both stand per key;
- **after the second mutation run:** the headroom read from the settled
  lifted run on a slow island; an over-frequency droop cut; a droop cut with
  a unit at its limit is heuristic; a study event is re-run from the study's
  horizon; a headroom cut takes `current` from I3a's unit rows.

**Mutations (second run, #228 review):** 31 edits to the new code:
- the settle loop, its tolerance and its midpoint;
- the lifted run, and its droop and inertia cuts;
- the droop cut's sum, its clip test and its sign;
- the E3 rule and its note;
- the cap and its reference value;
- the heuristic flag for a clipped unit;
- the two-row dedupe and its order;
- the not-reproduced row, its kind and its note;
- `_sweep_units` and its use in the rebuild;
- the study's and the sweep's step and horizon;
- the study's horizon passed on, and the study's binding passed on;
- `required`, I3a's unit rows, and E3 without the trip.

The first pass, over 30 edits, left eight: three stale patterns, which were
fixed, and five real survivors, which the tests above closed. A 31st edit
(the cap's reference value) was added. All 31 are killed.

**Found on the way (I6a, reported to the gatekeeper), fixed after #228:**
`_clamp` held a genset at its limit only after each RK4 step. Within a step
its governor state kept winding up, so a genset at its limit gave about
(target − x)·dt / (2 T_g) more than its limit: 0.11 MW at 5 ms in the
two-former hub, 0.02 MW at 1 ms.
- **The fix is anti-windup in `_targets`.** `_hold` stops a genset at a
  bound from moving outward faster than the bound itself moves. That rate
  is the ramp while the ramp binds, and 0 at its fixed 0..P_n range. The
  RK4 stages then never count power beyond the limit.
- **`_genset_bounds`** gives the range and how fast each bound moves; it is
  shared with `_clamp`.
- **Tests:**
  - the genset at its limit holds it exactly, at 5 ms and 1 ms and on both
    bounds, and the island settles at −3.4 Hz as the balance says;
  - a genset on its ramp rides it, not a step behind.
- **With it, the gatekeeper's #228 nit:** when `_settle_run` exhausts its
  tries, it returns the horizon it last ran, not that horizon doubled.

**The isochronous integral, after #256** (found during the E4 speed-up;
the gatekeeper asked for it separately):
- **The problem.** An isochronous genset's integral `~i` kept integrating
  Δf while the genset was held at a bound. With a 0.5 MW load step and a
  0.08 MW/s ramp, a 2 MW block held it for about 19 s. Once the ramp caught
  up, the wound integral overshot by about 61.8 Hz in either direction.
  #238's `_hold` covered only the governor state.
- **The fix.** `_hold_integral` stops the integral at a bound while the
  error pushes outward: Δf < 0 at the upper bound, Δf > 0 at the lower.
  The frequency then comes back with 0.05 Hz of overshoot.
- **Tests:**
  - both bounds, with the excursion while held (23.54 Hz), the bounded
    overshoot, and the windup shown with the hold removed;
  - an unclamped isochronous genset, and one at full output whose error
    pulls it back inside when load drops, give traces bit-identical to the
    run without the hold.
- **Mutations:** 6 edits (either bound's hold lost, the sign flipped, the
  hold made unconditional, the tolerance widened, the hold removed), all
  killed. The unconditional hold was closed by the "pulled back in" test.

**Mutations.** 28 source edits:
- the pure-inertia unit at half weight;
- equipment limits not counted as transient;
- the droop GFM's inertia without 2R, and isochronous gain counted;
- a coarse bisection;
- the allowed deviation from one limit only, or without the qss band;
- the settled-value guard and the settling extension removed;
- the cap shrunk;
- the headroom shortfall cut or the absorbing side lost;
- collapse made feasible;
- the I3a value replaced or its note dropped;
- Q8 reruns, E4 and the sweep let in or out;
- the sweep's UPS rule;
- the scenario rule and the heuristic flag;
- the tightest kept as the loosest;
- `required` without `current`;
- E3 without the trip;
- the driver's refusal and its I3a table.

The first run killed 22. The six survivors were closed by the tests above;
all 28 are killed.

### I7 as built: the pypsa-gui preview and loop (2026-10-14)

**Owner and coordinator decisions (2026-10-14):**
- **QA (owner), option 1:** one click runs the loop. It applies the cuts,
  re-solves the hub, reruns the campus study, and repeats with the newly
  proposed cuts until all pass or N = 3 trials. Every trial is reported, and
  any cut can be removed.
- **QB, option 1:** the applied cuts live in pypsa-gui's `island_cuts.json`,
  beside the sidecar. `load_project_island` merges it in. There is no
  gridspine schema change.
- **QC, option 1:** no chat tools in this PR; a follow-up adds them.
- **Split of work:** the grid-forming session writes the cut derivation in
  gridspine (`frequency.cuts`, `cuts_campus`). This PR is the pypsa-gui
  side.

**The contract** (frozen with the grid-forming session): `CUT_COLUMNS`,
written to `campus_freq_cuts.csv`.
- **Columns:** period, hour, scenario, event, kind, required, current,
  delta, unit, binding, derivation, heuristic, feasible, note.
- **kind:**
  - `inertia`: M in MW·s, the I2c M, doubled here for the RoCoF row's 2M;
  - `headroom_up` / `headroom_down`: MW at 0⁺;
  - `droop_gain`: ΣK in MW/Hz.
- **current:** read from the run's I3a tables, so `required = current +
  delta` bounds the expression the hub LP already has.
- **No cuts for E4:** bridge-energy and pickup failures get none.

**The rows** (`services/solver/island.py`):
- **Shape:** a cut is `Island-cut-{kind}-{period}-{hour}`. It is built on
  the left-hand side the I2b seamless rows already have: M (half the
  RoCoF 2M), `up`, `down`, or `k_sum`. Snapshot terms are taken at the
  cut's hour only; nominal terms are taken as they are.
- **Tightest wins:** of several cuts at one (period, hour, kind), the
  tightest is kept.
- **Not applied, with a reason:** cuts for another scenario or period, or
  when the sidecar has no seamless rows.
- **Refused:** a cut past the period's hours, or of an unknown kind.
- **`cut_estimates`:** the primal estimate. It meets the shortfall
  `required − current` with the cheapest extendable candidate, using the
  coefficients the rows count, and is labelled an estimate:
  - a droop GFM gives τ_f/(2R) of M and 1/(R·f0) of K;
  - a VSM gives H_v/pf of M;
  - a spinning genset gives H/cos φ·η of M and η of upward headroom;
  - a droop genset gives η/(R·f0) of K.

**The service** (`services/campus_island_cuts.py`):
- **`get_cuts`:** reads `campus_freq_cuts.csv` against the contract and
  refuses a file whose columns differ.
  - Each seamless, feasible cut is applicable and gets its estimate.
  - Each other cut gets its reason.
  - It also returns the applied cuts, the trials, `LIMIT` and `MAX_TRIALS`.
- **`apply_loop(project, solve, rerun, stop_event)`:**
  - Applies the proposed cuts that no applied cut already meets, then
    re-solves and reruns.
  - Stops at "all pass", "no cut can fix what still fails", "N reached" or
    "stopped by the user".
  - A loop with nothing to apply is refused before any solve.
- **The background job** (`start_apply_job`):
  - It is refused when island constraints are off (the solve would not
    read the cuts), when there is no campus run to rerun, or when there is
    nothing to apply. It returns 409 while the project's job runs.
  - The thread re-solves through the solve queue, which binds the project
    directory, so the sidecar and the cuts are read. It reruns the campus
    study with its last settings.
  - Cancel stops the loop after the trial in hand.
- **`remove_cut` / `clear_cuts`:** take cuts back.
- **Routes**, each write checking the edit lock: `GET`/`DELETE
  /island/cuts`, `DELETE /island/cuts/{period}/{hour}/{kind}`, `POST
  /island/cuts/apply` (202), `GET /island/cuts/apply`, `POST
  /island/cuts/apply/cancel`.
- **The bundle** carries `island_cuts.json`. Templates ship none.

**The panel** (`CampusIslandCutsSection`, in the Island section):
- **The limit** is stated first: bridge energy gets no cut.
- **The proposed cuts:**
  - each shows its hour, kind, current, required, the binding limit, the
    cheapest unit, the MW added and the estimate;
  - inertia and headroom cuts are tagged heuristic;
  - each inapplicable cut shows its reason instead of an estimate.
- **Apply / Cancel:** the job is polled while it runs. When it ends, the
  cuts, the island report and the campus state are read again.
- **Below:** the trials (trial, cuts added, hub objective, verdict) and
  the applied cuts, each with Remove, plus Clear all.

**Tests:**
- `test_island_cuts.py` (24), with hand cases on the I2c hub:
  - inertia 25 MW·s buys p_nom 20;
  - droop 15 MW/Hz buys 30;
  - with a spinning genset, upward headroom 12 buys 8.5 and downward 12
    buys 12;
  - the estimates: 1000, 2000 and 200; a cheaper genset 800.
- `test_campus_island_cuts.py` (31), with the solve and rerun injected:
  - fails once and passes after one cut;
  - stops at N;
  - stops when what still fails has no cut;
  - nothing to apply;
  - an equal or met cut is not re-added;
  - the tightest cut is applied;
  - the verdict counts hours;
  - stop, the job, 409, cancel, a failed solve;
  - the queue call;
  - the routes and edit lock.
- The panel (8).

**Mutation testing:** 24 edits. 9 survived the first run, and each was
closed by a test:
- the snapshot selection (no test had dispatch terms);
- the up/down swap and the constant (headroom was symmetric in every test);
- the tightest-of-two, in the LP and in the loop;
- a met cut's candidate;
- the equal-required case;
- the verdict's hour count;
- the 409 race (the test now waits until the first job has written its
  cuts).

24 of 24 are now killed.

**The ratings refresh** (owner, 2026-10-14, option 1). The draft freezes
each unit's size (`p_mw`, `s_mva`, `e_mwh`) into the user's campus file,
and I6 reads inertia and droop from those sizes. So a trial that re-solves
the hub to a bigger BESS would otherwise rerun the check on the old one,
and the loop could not converge.
- **`refresh_ratings`:** re-drafts from the re-solved hub in memory and
  copies the three ratings by `pypsa_name`. Units newly built are added; one
  whose bus the campus file lacks is listed, not added. Every other field
  and edit stays. The file is saved only when something changed.
- **Each trial** records its `refreshed` list, and the panel shows it, e.g.
  "BESS p_mw 10 → 383".
- **Tests:** ratings copied; a newly built unit added; a user's relay, a
  transformer value and a BESS fault-current value surviving a refresh; no
  change when nothing moved; the trial record.

**The Run** calls gridspine's `cuts_campus` right after
`island_frequency_campus`. The cuts file is removed with the other
island-hours files when the check does not run. The pypsa-gui contract
literals (`CUT_COLUMNS`, `FREQ_CUTS_CSV`, the cut kinds) are pinned to
gridspine's by a test.

**End to end** (`test_campus_island_cuts_e2e.py`, slow, ~7.5 min). This
uses gridspine's real cuts (#228), the real campus Run, the cut rows in a
real re-solve, and the refresh. The hand hub:
- a 20 MW critical load, 8 MW of PV, a fixed 15 MW spinning droop genset,
  and an extendable GFM droop BESS with a 10 MW floor;
- solved without island constraints;
- limits of 1 Hz/s and 1 Hz.

**Results:**
- **Before:** the island fails at every hour, and every feasible cut names
  the BESS. The trip of the BESS (E3) is infeasible, with gridspine's N−1
  note.
- **One trial:** the BESS goes from 10 to about 383 MW. The inertia cuts
  bind: about 500 MW·s for a 20 MW step at 1 Hz/s, at 1.25 MW·s per MW of
  droop GFM. After the refresh the rerun passes everything a cut can fix,
  so the loop stops at "no cut can fix what still fails", with only E3
  left.
- **Without the refresh:** nothing is fixed in the campus check.

**Found on the way.** The end-to-end run found three things on the gridspine
side, each now fixed:
- **Cuts from a saturated trace:** the first #228 head derived droop and
  inertia from the runaway, e.g. 726 MW/Hz for a 20 MW step, and the loop
  diverged to a 1.6 GW BESS. Now they are derived on the event with the
  saturated range lifted.
- **E3 against a total with the tripped unit:** these cuts could never be
  met. E3 is now infeasible, with an N−1 note.
- **A zero-import hub:** it crashed `campus_hourly`, because PyPSA drops
  all-zero series. Fixed in #231.

**Data Center check of the E4 fix** (PR #226, run at the grid-forming
session's request on a scratch copy): ups_bridged passes at all 9 island
hours, with UPS autonomy ≈655 s against 600 s needed and all 11 pickup
blocks passing. The earlier bridge failure was the modelling artefact.

### I8: multi-bus RMS and the client-grade handoff — step 4b (L; legal check first, owner Q4)

**The licence (Q4).**
- ANDES is GPL-3.0-or-later, confirmed from the 2.0.0 wheel metadata.
- So it runs **as an optional engine in its own process**: gridspine writes
  the island case to files, a separate `andes` environment runs it, and the
  results come back as files. This is the same file-contract style as the
  gridspine stages.
- gridspine never imports `andes`, and the desktop app does not bundle it.
  A test asserts that no gridspine module imports `andes`.
- A short legal check comes before any ANDES code lands.
- The PSS/E path below has no licence question, so it can proceed first.

**ANDES path** (`handoff/andes_campus.py` writes the case; a runner script
in the separate environment runs it):
- Convert the island net (I4) through `andes.interop.pandapower`, inside
  the ANDES process.
- Attach dynamic models by `control`:
  - REGCA1+REECA1(+REPCA1) for GFL;
  - REGF1 for GFM droop;
  - REGF2 for VSM;
  - GENROU + GAST + SEXS for gensets (a diesel or gas engine as GAST is an
    approximation; ledgered);
  - a constant-P load with a ramp for the UPS.
- Run E1–E6 at the island critical hours.
- **Gate:** the frequency nadir agrees with I6 within a tolerance. Where it
  does not, the difference is reported, not hidden.
- New results: per-bus voltage dips and current-limit hits.

**PSS/E path:**
- Extend `dyr_writer` with governors and exciters, which are missing today.
  For a diesel genset the governor is DEGOV1, the PSS/E-native diesel
  model.
- Add the WECC grid-forming REGFM_A1 (droop) and REGFM_B1 (VSM) records.
- Emit a campus `.raw`/`.dyr` bundle per island hour, so that PowerFactory
  or PSS/E can run the client-grade study.

**EMT stays a flag.** It is raised by I6 or I8.

### I8 as built: the PSS/E path (2026-10-13)

**Owner decisions of 2026-10-13** (relayed by the coordinator session):
- **REGFM_A1/B1 parameters go in a named sidecar until their CON order is
  verified.** The `.dyr` carries only verified record layouts: GENSAL,
  DEGOV1, SEXS and GENCLS.
- **DEGOV1 is the governor for every genset.** Gas engines are approximated
  by it, ledgered.

**`gridspine/handoff/campus_bundle.py`**
- `export_campus_bundle(outdir, campus, rows, hour)` writes one directory
  per island hour.
- **`<case>.raw`:** the hour grid-connected, before the event (`apply_hour`
  on a copy of the campus net).
- **`<case>.dyr`:**
  - per genset with island data, **GENSAL + DEGOV1 + SEXS**;
  - **GENCLS with H = 0** for the grid, an infinite bus until the islanding
    trip;
  - no SEXS when `excitation` is `none`.
- **`gfm_models.csv`:** REGFM_A1 (droop) or REGFM_B1 (VSM) parameters by
  name, in long form, with bus number, machine ID, base and source.
- **`README.md`:**
  - the event: trip the grid machine at bus N, ID 'n', at t = 0;
  - the record counts;
  - **pending verification** (the REGFM CON order);
  - **every drafted value with its source**;
  - the omissions;
  - the ledger.
- **`manifest.json`.**

**Identity:** `dyr_writer.machine_records` (new, public) gives the RAW's own
(bus number, ID). The test parses both files back with the existing
`test_dyr_writer` parsers.

**Values:**
- **GENSAL:** H, X_d (= `xd_sat`) and x''d come from the island data. X'd
  is max(0.25, 1.5·x''d) and X_l is 0.5·x''d; X_q, the time constants and
  the saturation points are typical (assumed). The existing
  `_check_physics` validates the ordering.
- **DEGOV1:**
  - M = 1 (droop on electrical power), DROOP = `droop_pct`/100, K = 1/DROOP,
    TMAX = P_n/MBASE;
  - **isochronous:** DROOP 0 and K = 1/0.04;
  - the rest are typical.
- **SEXS:** EMAX 4 (`avr_pmg`) or 3 (`avr_shunt`); the rest are typical
  (K 50, TB 10, TA/TB 0.1, TE 0.05, EMIN 0), inside the PSS/E check ranges.
- **The GFM's** droops, P range, current limit, filter (A1) and H (B1) come
  from the island data, **converted from P_n to the inverter's S_n**:
  mp = R·S_n/P_n, mq = k_q·S_n/P_n, Pmax = P_n/S_n. The rest are the
  specifications' example values, PNNL-35110 for REGFM_A1 and the UNIFI VSM
  specification for REGFM_B1, tagged as such.
- **Omitted and listed:** grid-following converters (REGCA1/REECA1 need the
  OEM's 45 parameters), UPSs, STATCOMs, and gensets without island data.

**`dyr_writer`:** new `DYR_CONTROLS` (DEGOV1, SEXS, GENCLS layouts) and
`format_record`, which refuses a missing value. The REGFM records are
documented as deliberately absent.

**Tests:**
- 18 in `tests/gridspine/test_campus_bundle.py`;
- plus the plan's guard that **no gridspine module imports `andes`**
  (parsed with `ast`).
- **Mutation testing:** 25 of 25 killed; 3 round-1 survivors, closed.

**Not yet:** the ANDES path is held (Q4 open, below), and the hour
selection waits for I3b.

### Q4 open: the ANDES licence check (held 2026-10-13)

**Owner decision of 2026-10-13** (relayed by the coordinator session):
**hold**. The PSS/E/PowerFactory export (#165) is the dynamic hand-off for
now. Neither the ANDES path nor its runner is built until the owner, or a
lawyer, signs off on the questions below.

**What needs checking.** ANDES 2.0.0 is GPL-3.0-or-later. The parked design
runs it in its own process:
- gridspine writes the island case to files;
- a runner script, the only code that imports `andes`, runs in a separate
  environment the user installs;
- the results come back as files;
- gridspine never imports `andes`, which the guard test from #165 enforces,
  and the desktop app does not bundle it.

The questions:
- **(a)** Is this arm's-length use (aggregation), so that GPL obligations do
  not reach gridspine or pypsa-gui?
- **(b)** Must the runner script itself be GPL-3.0-or-later, and may it live
  in this repository under that licence?
- **(c)** May the repository ship an environment file or install guide that
  pulls ANDES, without bundling it?
- **(d)** Do the exchanged case and result files carry any licence
  obligation? (Expected: no.)

**The candidates, when the check is done:**
1. **ANDES in its own process,** user-installed, with the runner under its
   own GPL-3.0-or-later licence in a separate folder (for example
   `gridspine/handoff/andes_runner/`, with its LICENSE file, excluded from
   the app build).
   - gridspine only reads and writes files.
   - This gives in-house multi-bus RMS: voltage dips, current-limit hits,
     and the nadir cross-check against I6.
   - It needs a yes to (a) to (c).
3. **A permissively licensed RMS engine instead,** for example NREL's
   PowerSimulationsDynamics.jl (its licence is to be verified; believed
   BSD-3-Clause).
   - No GPL question.
   - More work: a Julia runtime, and a model library to map the GFM, GFL and
     genset controls onto.

(The numbering is the question's as put to the owner. Option 2, the PSS/E
export only, is what holds now. Option 4, bundling ANDES in the app, was
not recommended.)

### I9: panel, copilot and report (M)

This follows the C6 and C9 conventions.

**An "Island" section in the campus panel.** It holds:
- the requirements form (Q1–Q3 settings);
- the control mode per unit;
- the results:
  - ride-through at N+k, the bridge reserve, fuel ("not checked" when there
    is no fuel bus), and the cost of island capability and of seamless
    islanding (I2a–I2c);
  - the island hours (I3b);
  - the island load-flow verdicts (I4);
  - short circuit, relay sensitivity and the earth reference (I5, I5b);
  - the frequency traces per event, with their binding limits (I6).

**Copilot tools.** Read and write chat tools, as in increments 9 and 10:
- `campus_island_config` (read);
- `campus_set_island_config` (write);
- `campus_run_island_study` (write).

**The report:**
- On every table, it states that the study is a steady-state,
  converter-aware fault-current and aggregate-frequency screening, not a
  certificate.
- It names the model behind each verdict.
- Every `assumed` row is marked.

**Tests:**
- the tool contracts;
- the report golden fixture;
- a browser run of the panel.

### I9a as built (2026-10-14)

**The split (sent to the coordinator 2026-10-14, answer pending when
written).** I9's results section needs the I4–I6 verdicts at the island
hours, and nothing ran those engines over the hours yet. I9a is the
pypsa-gui work that needs no such driver. I9b adds the I4–I6 tables once a
driver writes them. The frequency half is under way from the grid-forming
track: `island_frequency_campus` writes `campus_freq_*.csv` and
`campus_freq_summary.json` (I6c).

**I6c's contract, which I9b reads** (from the grid-forming session,
2026-10-14). Column tuples are in `gridspine.static.frequency`; summary keys
are `campus_study.FREQ_SUMMARY_KEYS`. Columns are fixed, and a table with
nothing to report is written header-only.
- `campus_freq_e1_hourly.csv`: E1 at every hour.
- `campus_freq_events.csv`: E1–E6 at the island hours, with the E3 unit,
  the Q8 `i_max_pu` rerun and the E4 block.
- `campus_freq_losses.csv`: the I4 viability and ΔP_AC.
- `campus_freq_bridge.csv`: the UPS and GFM bridge energy and autonomy.
- `campus_freq_planned.csv`: planned feasibility and ramp.
- `campus_freq_ups.csv`: UPS drop-outs.
- `campus_freq_summary.json`: the failing-hour lists, including
  `e1_failing_not_selected`.

**The I4/I5/I5b island-hours contract, which I9b reads** (grid-forming
session, frozen 2026-10-14). Column tuples are in
`gridspine/static/island_hours.py`; file names are in
`campus_study.ISLAND_STATIC_CSV` and `ISLAND_STATIC_SUMMARY_JSON`.
- **Cases:** `islanding` (the units online at 0⁺, from I3a) and `steady`.
  Under ups_bridged only `steady` applies (`CASE_NOTE`, in the ledger).
- **Files:** flow, units, buses and branches (I4); short circuit, relays
  and the Q8 `i_max` sensitivity (I5); unbalanced faults, earth reference
  and earth relays (I5b).
- **`assumed` column:** on the flow, sc, relay, unbalanced and earth-relay
  tables, as "; "-joined `ELEMENT.param` names; empty means none. It marks
  the report's assumed rows.
- **The summary** has a `models` key (file → model text), which names each
  table's model, plus the failing-hour lists.

**Backend (`services/campus_electrical_service.py`,
`routers/campus_electrical.py`):**
- `get_island`, `save_island` and `run_island_study`, behind `GET`/`PUT
  /{name}/island` and `POST /{name}/island/study`.
  - Save validates with gridspine's schema: a 422 names the field and keeps
    the old file; a 413 over 256 kB.
  - Save drops the stale study.
  - The study runs `island_study` on the saved project and is stored as
    `campus_electrical/island_study.json`. It is the plain LOPF with HiGHS
    and the island rows, not the project's own solver settings
    (ledgered).
- The writes check the edit lock.
- The stored study travels in the bundle. The per-hour I3a tables do not,
  like `campus_hourly.csv`.

**Chat tools:**
- `campus_island_config` is a read; `campus_set_island_config` and
  `campus_run_island_study` are writes.
- Each is a service call into the same function as its route.
- The two write tools check the **named** project's edit lock in their
  dispatchers, which `test_write_surface_lock_policy` follows. So they do
  not join OPEN-ITEMS item 18's KNOWN_GAPS.
- The assistant inventory was regenerated (231 → 234 tools).

**Report (`services/campus_island_report.py`, `GET
/{name}/island/report`):**
- Tables for the requirements, units and control modes, costs, binding
  rows with duals, ride-through/fuel/UC facts, and the island critical
  hours (I3b).
- Every table carries its model, the screening caveat
  ("not a certificate"), and `assumed_rows`.
- What is missing is listed, never invented.
- A golden fixture pins the payload for the I2c hand case.

**Panel (`CampusIslandSection.tsx`):**
- A form for the scenarios, the ride-through numbers with their source
  tags, N+k, linearised UC and each converter's control mode, over a JSON
  editor that keeps the whole sidecar.
- Save (a 422 shows inline) and Run island study.
- The report tables, with assumed rows tagged.

**Tests:**
- service and routes (18);
- chat tools (11), plus the existing contract, lock-policy, schema and
  endpoint-map suites;
- report and golden fixture (7);
- bundle (6);
- frontend section (8), plus the existing campus panel suites (164 in
  all);
- `tsc` is clean.
- **Browser run** (local mode, Data Center template): the form renders, Run
  island study solves the baseline and ups_bridged, and the costs read
  3.754e7 → 3.975e7 (after #198's re-pricing). The binding row is
  `Island-rocof-block`. All five tables show their model and caveat, and
  25 assumed rows are tagged.

### I9b as built (2026-10-14)

**Owner decisions, 2026-10-14:**
- **Q1, base:** stacked on #212's head, with the PR opened after #212
  merges.
- **Q2, option 1:** the island-hours drivers run inside the campus Run,
  after `rank_campus`, whenever the campus has island data.
- **Q3, option 1:** Draft passes the project's island sidecar. Without it,
  a drafted campus never had island data.

**Draft** (an engine change, for the gatekeeper):
- `campus_study.draft_from_project(network_path, island=None)` passes
  `island` to I1's `draft_campus`. Without it the draft is unchanged.
- `ce.draft` loads the project's sidecar (`load_island_config`). A sidecar
  that does not validate refuses the draft with a 422 and writes nothing.
- Units the sidecar does not name get I1's default blocks, every value
  tagged `assumed`, so their rows are marked in the report.

**Run** (`services/campus_electrical_service.py`):
- `_run_island_hours(run_dir)` first removes the previous run's I4–I6
  files.
- `island_static_campus` (I4, I5, I5b) runs when a unit has an island
  block.
- `island_frequency_campus` (I6) runs when the campus also has island
  requirements and the run has the I3a tables it reads.
- A driver's ContractError is a 422 with its reason.

**Report** (`services/campus_island_report.py`):
- **Table source:** each I4–I6 file becomes a table, read against its
  gridspine column tuple: `island_hours.TABLES`, or the `frequency.*_COLUMNS`
  for the frequency tables.
- **Off-contract files:** a file whose header differs is listed in
  `missing` ("columns differ from the contract") and not shown.
- **Model:**
  - static tables: the summary's `models` (file → text);
  - frequency tables: the summary's `label`.
- **Assumed rows:** rows with a non-empty `assumed` cell. An empty cell
  reads as None, not NaN.
- **E1 at every hour:** only its failing rows are shown, titled "n of N
  rows".
- **Summaries:** each driver summary is an `(item, value)` table. It holds
  the failing-hour lists as `p<period> h<hour> …` and one `ledger` row per
  ledger line, `CASE_NOTE` included.
- **Groups:** every table names its `group`: inputs, study, hours, static
  or frequency, in the plan's order.
- **Without the sidecar:** the I4–I6 tables still show, since they come
  from the campus's own island data (I1).

**Panel:** a heading per group (`GROUP_TITLES`). The tables themselves are
unchanged.

**Bundle:** unchanged. It carries none of the campus run's per-hour tables
(`campus_hourly`, `campus_selected`, I3a), so I4–I6 stay out too.

**Tests:**
- `test_campus_island_report_hours.py` (9): hand-written files to the
  contracts; exact columns, model, groups, assumed rows, off-contract
  refusal, the E1 filter and both summaries.
- **Draft:**
  - `tests/gridspine/test_campus_study.py` (+2): with the sidecar, the
    draft equals I1's `draft_campus` of the same network; without it, the
    draft is unchanged.
  - `test_campus_island_hours_run.py` (+3): a drafted island project gets
    the I4–I6 files on Run; a draft without a sidecar is byte-identical;
    an invalid sidecar refuses the draft.
- `test_campus_island_hours_run.py` (5 for Run): real runs on the hub fixture,
  covering:
  - the call order;
  - both drivers on an island campus;
  - I6 skipped without the I3a tables, and without island requirements;
  - stale files removed;
  - the 422 on a refusal.
- The golden fixture gains `group` and the two new `missing` entries.
- A panel test for the group headings.

**Mutations:**
- Report: 16 edits. 3 survived the first run (the static and hours groups,
  and a redundant `strip`), and all 3 are now closed: 16 of 16 killed.
- Run wiring: 8 edits. 1 survived (the requirements condition) and is now
  closed: 8 of 8 killed.
- Draft: 3 edits (the engine pass-through, the service pass-through, the
  sidecar load), 3 of 3 killed on the first run.

**Browser run** (local mode, the Data Center template). Steps: Run LOPF,
save, Draft again, Run study. The template ships an island sidecar, so the
draft carries island data, and Run wrote every I4–I6 file.
- The panel shows 24 tables in the five groups, each with its model and
  the caveat; 142 assumed rows are marked and nothing is missing.
- At the 9 island hours (2030):
  - I4: viable, gate ok, df ≈ −1.03 to −1.19 Hz;
  - I5b: earth lost at GRID in both cases; the islanding case is not
    determinable at DC_MV and IT_BUS;
  - I6 (ups_bridged): the bridge fails at all 9 hours.

The run found three gaps, each fixed test-first:
- **Report not refreshed:** the campus Run left the island report query
  stale. The panel's `refresh` now invalidates `ISLAND_REPORT_KEY` too.
- **500 on infinite values:** an `inf` value (e.g. `autonomy_s`) made the
  route return 500, because its JSON allows no Infinity. The report now
  writes it as `"inf"`/`"-inf"` text (`_finite`).
- **Section too tall:** long `assumed` cells wrapped, and the section grew
  to ~90,700 px. Each table now scrolls in its own box (max 420 px, sticky
  header), and a cell longer than 48 characters stays on one line with
  the full text on hover. The section is now ~8,200 px.

## Order, PRs and agents

- **I1** comes first: everything reads the control modes and the data.
- **S0** (storage weighting) lands as its own PR before I2a. It can run in
  parallel with I1.
- Then two tracks in parallel, sharing only the I1 schema:
  - **pypsa-gui:** I2a → I2b → I2c;
  - **gridspine:** I4 → I5 → I5b, built and tested on the I1 hand fixture.
- **I3a** needs I1 and a solved network. Its `online` column reads UC from
  I2c once that lands, and the `spinning` flag before then.
- **I3b** needs I3a. Wiring I4, I5 and I5b to the island hours waits for it.
- **I6** needs I3a, and I4 for the shared ΔP_AC and the consistency gate.
- **I9** comes next, then **I7**, as a manual action (Q6).
- **I8** starts with its PSS/E path. The ANDES path waits for the legal
  check (Q4).

The first deliverable of I1 is the sidecar contract and the campus YAML
fields. It is tested against a hand-built campus with one GFM BESS, one
genset, one GFL PV and one UPS. That campus is reused as the fixture
through I4–I6.

| increment | independent oracle |
|---|---|
| I1 | each refusal; round trip against the hand fixture; no orphan fields |
| S0 | a hand SoC step of p·1 h/η |
| I2a | hand-worked tiny LPs, one row binding each; separate cases where the energy row and the power row bind |
| I2b | hand-worked tiny LPs per scenario and per row of the applicability matrix, import and export |
| I2c | hand-worked spinning and linearised-UC cases; variant cost difference |
| I3a | hand values on a two-hour network |
| I3b | hand series, including minimum criteria |
| I4 | droop sharing and P limits by hand; spike 1 ties; re-close equals today's flow; per-unit gate on a saturating case |
| I5 | IEC 60909 by hand (K_G, K_S, μ, λ); Σ k·In; branch infeed by hand; pandapower min-case pin |
| I5b | symmetrical-component fault formulas by hand; pandapower on its valid case |
| I6 | closed-form RoCoF at 0⁺ and Δf_qss; second-order nadir; independently coded D'Arco–Suul; I4 agreement with and without saturation |
| I7 | a hand case that passes after one cut; primal estimate by hand |
| I8 | I6 agreement; ANDES's own examples for each model |
| I9 | tool contracts; report golden fixture; browser run |

## Out of scope, and ledgered

- **EMT:**
  - sub-cycle current limiting;
  - converter control interaction;
  - weak-island harmonics.
- **Protection coordination:** only sensitivity is checked (I5, I5b).
- **Resynchronisation dynamics.** I4 reports the static sync-check inputs
  (Δf, ΔV), not the transient.
- **Grid-forming support of the utility grid at the PCC** (GC0137, the RfG
  revision):
  - grid-code extraction of GFM requirements;
  - an ESCR or impedance screen.

  It reuses I1, I5, I6 and I8. It is a follow-up plan.
- **Genset unit commitment as a MILP**, and committable extendable gensets.
  Linearised UC for fixed-size gensets is in I2c (Q7).
- **Occurrence derating of gensets inside ride-through.** The N+k covers
  it.
- Black start of the utility grid.
- Tap-changer dynamics.
- Harmonics and flicker.

## Review (2026-10-07) and resolution

An independent review returned **GO WITH CONDITIONS**. Its evidence is in
the session scratchpad. Every finding is folded in, as below.

| finding | resolution |
|---|---|
| B1 droop GFM modelled as a lag in I6; it contradicts I2(d) | I6 uses native droop (a filtered measured P, imposed frequency). D'Arco–Suul is tested with two independently coded models. The control-table principle is reworded. |
| B2 ride-through under-specified | I2a: Δ is the snapshot duration, not the weighting; cyclic windows; D ≤ T; the RT storage set is named; η_dis; e(t−1); d(τ) without t; N+k; avail_g defined; the test uses `max_hours` ≠ D. |
| B3 ΔP_isl unconservative | I2b: no UPS reduction in `seamless` unless `transfers_on_islanding` with a late walk-in; min(L_it, p_nom_u) through two rows; export headroom; `pickup_blocks`. The template UPS is re-rated (I1). |
| B4 linearised UC gives spinning for free | I2c: spinning implies p ≥ p_min·p_nom with p_min > 0; UC for fixed-size gensets only; solver plumbing listed. |
| B5 the hourly data does not exist | New I3a `island_hourly` contract. Order updated. Minimum criteria use the (max − x) transformation (I3b). |
| S1 Q–V droop loop diverges | I4 uses a virtual reactance x_v, tested on the spike-1 ties. |
| S2 distributed slack ignores `max_p_mw`; isochronous; frequency-watt sign | I4 P-limit loop; isochronous as the only slack; the fw law with sign and deadband. |
| S3 `QModelCosphiP` uses sin φ | Own fixed-cos φ law; `QModelCosphiPCurve` for curves; pin tests (table, spike 5). |
| S4 IEC framing, `rdss_ohm`/`cos_phi`, K_S | Min case labelled converter-aware, not IEC; phase rule stated; `rdss_ohm` from `rx_sc`, `cos_phi_r`, `unit_transformer` (I1, I5). |
| S5 protection on bus current; genset decrement | Relay branch current with infeed blinding; I_b and Ik with μ and λ; the excitation assumption tagged (I5). |
| S6 pandapower `1ph` unusable as-is; earth reference | Own sequence-network code; genset and transformer earthing data; "no earth reference" as a headline finding (I5b). |
| S7 circular I4/I6 gate | One ΔP_AC definition; the I4 internal gate; I6 fed the same ΔP through a different code path; tolerance 1 mHz. |
| S8 contradictory re-close test | "With every unit in its grid-connected representation" (I4). |
| S9 I7 cost has no dual | A primal estimate or a preview solve; cuts labelled heuristic. |
| S10 UPS bridge energy not reserved | I2a (b): e_ups(t−1)·η ≥ P_it·bridge_s/3600, plus the GFM energy until the gensets join. |
| S11 Q2 wording | 47.5 Hz is the bottom of the RfG CE 30-minute band; the unlimited band is 49.0–51.0 Hz. |
| S12 I2(c) has no instant | Two instants, t = 0⁺ and steady island (I2b). |
| S13 I1 missing fields | All added to I1. |
| S14 I2 undersized | Split into I2a, I2b, I2c, each M; the adequacy-wrapper lessons cited. |
| Nits | Spike 2 parameters recorded and the residual is to be explained; (d) stricter than I6; `adequacy.py:61-222`; events E1–E6 in order; oracle rows for I1, I7 and I9; fuel "not checked" on the template; per-Load critical tags; `bess_new` reused; DEGOV1 in `.dyr`; I4's verdict labelled a screening. |

### Re-review (2026-10-07) and resolution

A focused re-review returned **GO WITH CONDITIONS**. It verified the hand
numbers with PyPSA 1.1.2 + HiGHS and pandapower 3.1.2. The owner chose to
fold in every finding and start I1 without a third review.

| finding | resolution |
|---|---|
| N1 droop base mixed (S vs P_n); the I4↔I6 gate cannot pass | One base: droop on P_n, H on S_n. The droop GFM's inertia term is τ_f·P_n/(2R) in the table, I2b (d), I3a and I6 (principles, I1). |
| N2 VSM damping principle backwards | A VSM's damping about ω0 is the droop; there is no separate D_v; grid-frequency damping is left to I8. |
| N3 D'Arco–Suul numbers underspecified | RoCoF at 0⁺ and Δf_qss pinned in closed form (3.636 Hz/s, 0.40 Hz); window RoCoF and nadir pinned from both models, with the stated governor defaults. |
| N4 X_u in rows where it tightens | X_u only where it loosens; ΔP⁻ uses the constant L_it,u; "late" walk-in defined with `sync_s`; Σ `pickup_blocks` ≥ peak critical load (I1). |
| N5 export SoC room | Duration t_curt from the `gfl_fw` delay and ramp; max_hours·p_nom; "surplus not curtailable" when there is no `gfl_fw` unit. |
| N6 spinning free between PRs | The minimum-load row moved into I2b. |
| N7 tests that cannot catch a deleted row | A power-row-binds test (`max_hours` 8); (c) tested at both instants; the `seamless` bridge row tested. |
| N8 I3a contract shape; package boundary | A long per-unit table plus a fixed per-hour table; the producer stays duck-typed; the island schema lives in `gridspine/schema/island.py`, wrapped by pypsa-gui; `soc_start_mwh` is e(t−1). |
| N9 x_v only first-order | The bias is stated and ledgered; ∝ 1/k_q pinned at P ≈ 0; an optional V0 correction. |
| N10 the I4 gate is a tautology | A per-unit gate (common Δf, saturated units at their limit, fw on its law), with a fixed point that includes fw, run on a saturating case. |
| N11 I1 field gaps | Added: genset droop, FFR gain and limit, Q-law points, `pf_rated`, `linearised_uc`, `sync_s`, `xd_sat`, excitation, ramp. Removed: UPS efficiency, `autonomy_min`, `v_trip_pu`. Names aligned (`k_sc`, `i_max_pu`, `walk_in_s`). |
| N12 template storage weighting | S0, its own PR before I2a (the queued task). |
| N13 three solver paths | Island rows and linearised UC attach to the plain solve only, and are refused on SCOPF and rolling horizon. |
| N14 scenario × row applicability | A matrix in I2b. |
| Nits | k < units refused; U_max over-subtraction ledgered; windows follow each unit's cyclic setting; the UPS bridge test at η = 1 (3.33) and 0.95 (3.51); 3T rows; p_imp site side with the export Link subtracted; StorageUnit p = p_dispatch − p_store; `xdss_pu`; the bridge and sustained reserves summed in one row; the one-way site transformer ledgered; P0 in the droop formula; both branches of min(L_it, p_nom) tested; re-close against PQ sgens. |

