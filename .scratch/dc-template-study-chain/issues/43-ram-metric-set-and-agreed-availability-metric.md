<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 43 RAM metric set and the agreed availability metric

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13
Size: M
Wave: W1
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Per block and per system: MTBF, MTTR, mean down time (repair plus logistic delay and spares wait), planned-maintenance downtime, inherent availability and operational availability.

One system availability metric is agreed (for example critical-load availability in percent, or downtime minutes per year) and defined once. It maps to LOLE and EUE. Issues 17, 20 and 21 read this metric, not their own.

## Acceptance

- Closed-form checks: inherent A = MTBF / (MTBF + MTTR) and the operational form with logistic delay (tests)
- The system metric on a series-parallel example matches a hand calculation
- The metric converts to and from LOLE and EUE on the template (test)
- Issues 17, 20 and 21 import the one definition (grep test: no second definition)
- The study-basis record (issue 40) can name the metric once it lands

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/occurrence.py`, issue 13's RBD module, `services/adequacy/metrics.py`, `services/study_chain/availability.py`

## Guided / Expert surfaces

- Guided: availability as one headline number with the target beside it
- Expert: per-block table of MTBF, MTTR, down time and both availabilities

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

Owner decision DC43-METRIC-1 (2026-12-03): the agreed metric is critical-load operational availability in percent, with downtime minutes per year beside it as a derived figure. The LOLE side reads "Expected shortfall (h/yr)" in UI text (GR04-SHORTFALL-1).

GK A (44) plan GO, 2026-12-03, conditions verbatim:

C1. One rate chain: ram.py reads λ, μ, the k-of-n thresholds and the standby rates only through rbd's functions, never a copy. Test: inherent system A equals rbd.availability(root) at abs 1e-12 on eh_datacenter (literal 0.9944870649760871) and on the hand series-parallel tree. Units rbd lists in not_credited stay out of the RAM table too (GK A (43) ruling 5 is inherited, not re-derived).
C2. Frequency: Birnbaum f = Σ_i [A(·|i up) − A(·|i down)]·f_i with f_i = A_i·λ_i (state the component f, not λ alone). A standby block is one unit, with A and f from its CTMC; its children never enter a parent's Birnbaum sum separately. Cross-check system f against rbd.simulate on a small tree at a pinned seed, with a tolerance derived from the MC standard error (stated in the test), plus a hand closed-form f for series and for parallel pinned as literals.
C3. Name the time measures once, with a standard reference (IEC 60050-192): block MTBF = A/f is the mean up time, mean down time = (1−A)/f, and 1/f is the mean cycle time. The component row uses the same convention (MTBF = 1/λ). No column means one thing for components and another for blocks.
C4. Operational: PM enters as independent per-component unavailability through the same block algebra (never multiplied onto the system A), and planned events add to f only through Birnbaum, so a planned outage of one parallel leg does not count as a system event. Say in the docstring that the independent-PM assumption is conservative for redundant blocks. State how PM enters a standby block's CTMC, or refuse support on standby children by name until it does.
C5. Support validation fails closed by name: unknown component names, negative, NaN or inf values, PM hours with zero events, PM hours ≥ 8760. Each case has a test with match= naming the field. Default zero support gives Ao == Ai exactly, and the headline says "no maintenance inputs: operational equals inherent" instead of presenting Ao as if maintenance were modelled.
C6. availability.py: the conversions are pure and defined once. eue_mwh takes critical_load_mw from the spec or network (template critical_peak_mw), never a literal default, and refuses ≤0, NaN or a missing value. availability_from_eue refuses L ≤ 0. Round-trip tests pin literals (8760 written out, not HOURS_PER_YEAR). EUE = LOLE·L is labelled as the RBD's whole-critical-load-lost semantics (conservative upper bound), not an adequacy EUE. The AST single-definition test also scans the 17/20/21 homes.
C7. No fingerprint, digest, template sidecar or rbd.py change. Test that _network_input_fingerprint and the template sidecars are unchanged (native byte-identity over TEMPLATE_META). The metric key is a single constant, so the owner's answer on % vs downtime-minutes changes one line plus the tests.
C8. Before the OK: mp-code-review against the issue, and scripts/coord/mutants.py on ram.py and availability.py, with survivors argued in the PR body. Required kills: the Birnbaum difference sign, f_i = A_i·λ_i (vs λ_i), the standby-as-unit rule, PM applied per component vs system, the 8760 in lole_hours, and the zero-support Ao==Ai path.
