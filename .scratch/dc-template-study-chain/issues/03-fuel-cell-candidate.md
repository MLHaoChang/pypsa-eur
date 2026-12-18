<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 Fuel-cell candidate

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02 (same pack files; merge after)
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

An extendable fuel cell (SOFC on natural gas by default, PEM on H2 as an alternative) with efficiency, part-load, degradation and stack replacement in finance, as a defaults-pack row and a template candidate.

## Acceptance

- The solve selects or rejects it on cost (test)
- Stack replacement shows in OPEX/CAPEX over the life
- CO2 follows the fuel

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

As 02, plus `services/finance*`

## Surfaces

- Guided and Expert: As 02

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (46) plan GO with option (A), 2026-12-07 17:14Z, verbatim:

GK A (46) → DC 03: plan GO with option (A) and conditions F1–F9. Record them verbatim under ## Comments in issue 03 before review.
(A), because a stack bought every 5 y is CAPEX in the replacement timeline, as for the battery. B would hide it as OPEX and break the finance case's replacement schedule.
F1 Byte-identity beyond the toggle: with no generator that has parts, the Excel Generator sheet, `_owned_costs`, provenance, the schema payload and every evidence hash stay master's bytes. Part columns are emitted only when some row `has_parts` (GK A (38) L1: a key appears only where it changes the output). Pin one default export and one schema payload against a literal or master's function. If a fixture must move, name each one and why in the body.
F2 Replacement years follow the existing battery rule (`part_lifetimes`), never a new convention. Your item 3 says y5/10/15 and item 4 says cod+4/9/14: settle which, pin it against the battery's own schedule from the same rule, and check that no replacement falls in or after the last plant year (20 y life, 5 y stack: is the y20 buy excluded?).
F3 LP annuity: capital_cost = Σ part annuities at each part's own life and the project discount rate, pinned against hand-summed literals. A PartSpec mutant (stack life ↔ bop life) must die.
F4 Must-run feasibility: SOFC p_min_pu 0.70 on an extendable linear unit forces ≥ 0.7·p_nom in every snapshot. Show that the DC templates stay feasible when it is built, with a surplus sink or a cap from the minimum load. A test at low load shows the solve either curtails legitimately or the build is limited, and never ends infeasible. The ledger names the must-run assumption.
F5 Adequacy and IC: the new unit enters the adequacy, availability and IC engines with explicit FOR/MTTR (assumed, ledger rows, public generic basis) at the same capacity the adequacy engines use (GK A (43) R1: static p_max_pu folded in). It is never credited as never-failing. If an engine can't model it, that engine refuses or flags it by name. Add one test per engine that reads generators.
F6 Fuel prices: the SOFC marginal cost derives from the same gas-price source the CCGT reads (one source, not a copied constant), so a gas-price edit moves both. Test that. The H2 price is a template constant with an assumed ledger row. Reuse an existing hydrogen carrier name if the codebase has one (grep for H2 or hydrogen carriers) rather than adding a second.
F7 CO2: SOFC t/MWh_el = gas intensity / 0.60, and PEM is 0, through the carrier and efficiency path. Where an emissions override per MWh_el exists, it wins (GK A (36)). The CO2 goal solves both ways.
F8 Sources: cite DEA rows and technology-data v0.14.0 only, with no OEM names. Take the stack life from the sheet if it gives one; otherwise mark 5 y and 30 % as assumed and test the sensitivity (a stack-cost mutant moves the build decision, as in your rejection test). PEM: confirm the existing `fuel-cell.investment.*` rows are the LT-PEM CHP tech, or label the mismatch.
F9 Literal tests, mutants.py on the pricing and schema modules with survivors argued, an mp-code-review against issue 03, and before/after for both DC templates in the body. Send me the PR number and head.

- Status sweep 2026-12-12: Done: shipped in #2407.
