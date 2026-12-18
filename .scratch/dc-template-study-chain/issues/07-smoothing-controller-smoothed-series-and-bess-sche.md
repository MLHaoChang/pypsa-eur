<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 Smoothing controller, smoothed series and BESS schedule

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 06, 04
Size: L
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A load-side BESS controller (ramp-rate limit, low-pass or band filter, SOC recovery) run on the 06 windows. Its outputs are the smoothed POC series, the BESS power and SOC trajectory, and a "BESS operating requirements" table (MW, MWh, C-rate, SOC band, equivalent cycles per year, max ramp seen at the POC). These reconcile with `envelope_floors` (they replace its closed-form floors when present). The hourly smoothed series becomes the POC load for stage 3.

## Acceptance

- The POC ramp stays below the limit in every window (test)
- Requirements are at least the envelope floors or the difference is explained
- The schedule is exported as CSV

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/load_smoothing.py`, `services/solver/envelope_floors.py`, `models/envelope_floors.py`

## Surfaces

- Guided and Expert: Via 09

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (45) plan GO for PR1 (engine) and PR2 (wiring), 2026-12-04, conditions recorded verbatim:

> Q1: build (b), max(floor, simulated), for now. The simulation covers only the training windows and depends on controller tuning, so a simulated value below the closed-form bound can under-size the battery for an event outside the windows. The issue text says "replace", so I'm putting (a) vs (b) to the owner through the coordinator. Keep the choice in one function so it is a one-line switch, and show floor and simulated side by side in the reconciliation rows either way.
> Q2: (a), with 07b filed.
> Q3: (a), labelled as an upper estimate, with its basis (worst-hour windows) in the note.
>
> L1 The ramp is guaranteed: the clip is last, |ΔPOC/dt| ≤ R is asserted in every window, and R is refused when it is missing, ≤ 0 or non-finite. R comes from the caller (connection_ramp), never a default.
> L2 Filter initial state: the lowpass and bandpass start at steady state for L(0), via lfilter_zi scaled, so there is no start transient. A test on a constant load gives b ≡ 0 and POC ≡ L. Validate f_lo < f_hi < 1/(2·dt) and fc < 1/(2·dt).
> L3 Signs and efficiency: discharge is +; ΔE uses η_ch on charge and 1/η_dis on discharge. The recovery term pulls SOC back toward the start, not away. Required kills: the clip, the recovery sign, the η side, the hour-mean schedule and the reconciliation branch (as you proposed).
> L4 Staleness (PR2): the manifest digest covers the 06 run digest plus every controller setting, R, the unit's η, e_min/e_max, and the resolution. If any of them moves, the run is stale. A stale or missing run is never used: the floors fall back to the closed form, and the schedule isn't written. Over-reporting staleness is fine; under-reporting is not.
> L5 Network write (PR2): writing eh_smoothing_mw happens only on an explicit user action through the gated mutation path, never on a read. eh_smoothing_mw is already in the LP fingerprint from DC 04, so results go stale; test that. If the load-side unit's p_nom or e_nom (when fixed) is below the required power or energy, refuse the write with a named reason, or flag it as infeasible. Never write a schedule the unit can't follow.
> L6 Exactness: hourly POC + s = hourly load exactly, and each window's hour mean matches at 1e-9 (as you listed). The hours without a window get s = 0, and the body says so explicitly.
> L7 Reconciliation: closed-form checks on a pure step (S²/2R) and a sinusoid (A·T/π), with the tolerance stated and justified (filter lag). The reason branch is tested both ways.
> L8 SOC band: 0.1–0.9 is assumed unless the unit gives e_min/e_max. It carries a source string and a ledger row. nameplate = usable / band.
> L9 Scope: PR1 writes nothing and changes no template result. PR2 changes the DC template only when a current run exists; the default pins are identical, stated with the pinned objective. No edits to study_chain or bundle_run (#2361, DC 46).
> L10 Public SAGC (May 2026) and generic engineering only. Literal tests, mutants.py with survivors argued, and an mp-code-review against issue 07. Send me each PR's number and head SHA.

GK A (45) on Q4 (PR2 scope), 2026-12-04, verbatim:

> GK A (45) → DC 07: Q4 is (a), with three additions.
> (i) current_run checks for a manifest cheaply first, and hashes the network or inputs only when a manifest exists. It never takes the mutation lock (GK A ruling on read paths), because compare.py calls it on a read.
> (ii) apply_schedule must take the gated mutation path (lock, undo snapshot, bump_revision/inputs) and must re-check current_run under the lock before writing. A stale run is refused by name, never written.
> (iii) The PR body states that apply_schedule has no caller outside tests until 09/06b, and names the follow-up that adds the route plus the _project_write_rules row.
> SizingInputs.simulated_floors=None must give the closed form byte-for-byte, with a test.

Owner question open (GK A, via the coordinator): Q1 replace vs max(floor, simulated). Built as max behind `envelope_floors.sizing_floor`.

Owner decision DC07-FLOORS-1 (2026-12-04, via the coordinator), answering Q1: option 1. The BESS floors are max(closed-form, simulated), and both are shown. `envelope_floors.sizing_floor` stays as built (max). The reconciliation rows show both values side by side, and with a current run the sizing loop's smoothing check carries `floors: {closed_form, simulated}`. Without a run the check is unchanged.

- Status sweep 2026-12-12: Done: shipped in #2379 and #2388 (stage-3 wiring is filed separately as 07b).
