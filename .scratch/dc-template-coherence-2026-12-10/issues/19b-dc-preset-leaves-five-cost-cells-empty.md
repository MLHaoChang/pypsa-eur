<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19b The data-centre preset leaves five cost cells empty

Status: done
Blocked by: none
Owner decisions: DCBC-REV-PRICE-1 (the user types only the revenue prices), DCBC-SCOPE-1; COH19-SPLIT-1 (split out of 19; 19 stays open until this lands); DCCOH19B-Q7-1 (Staff and Network and bandwidth leave the GPU-cloud preset and stay offered rows: no public per-kW source).
Source: issue 19 AC3, split off after #2634 (2026-12-12).

## Problem

Issue 19 AC3 says the preset fills the quantities, the cost lines and kW per GPU, so that the user types only the revenue prices. After #2634 the GPU-cloud preset (`eh_datacenter.gpu_cloud`) fills kW per GPU and the cost lines that have a defaults-pack row. It still leaves five cells empty:

- the Facility, shell and M&E quantity (MW);
- the IT hardware quantity (units);
- the IT hardware price;
- the Staff price;
- the Network and bandwidth price.

A user who applies the preset therefore sees "Fix the N refusals above to run" until those five cells are typed by hand. The full-mode journey types DEMO values into them only while they are empty (`DEMO.empty` in `template-journeys.mjs`), so it reaches an NPV either way and keeps passing once this issue fills them.

## Acceptance criteria

- [ ] The two quantities come from the project, not a typed value: the Facility MW is linked to the site's IT load, and the IT-hardware count to that load divided by kW per GPU (or another link GK B approves). The link is recorded as the line's quantity source and recomputes when the load or kW per GPU changes.
- [ ] The three prices are filled from defaults-pack rows. Each row carries its source and year (public sources only, e.g. the SAGC (May 2026) or a public datasheet or price list) and a range, and reads as Assumed on the line, as the existing pack rows do.
- [ ] The P2 rule holds for the new cells: a stated value stays and an empty or assumed one takes the preset's. The shared case table (`frontend/src/test/fixtures/keepStatedCases.json`) gains a case for a linked quantity.
- [ ] On a fresh DC hub, applying the GPU-cloud preset and typing only the GPU-hours price gives a project NPV with no refusals. The journey's `DEMO.empty` cells are no longer typed (the journey asserts they are filled), and its negative control still fails as intended.

## Notes

- This touches the business-case engine (linked quantities) and the defaults pack, so it needs a GK B plan GO before building (steward: gatekeeper checkpoints), and a UX note if the line shows the link.
- Confidentiality (SAGC-1): cite only public sources in the pack rows, tests and PR text.

## Likely files

`pypsa-gui/backend/project_templates/business_case_presets/eh_datacenter.json`, `pypsa-gui/backend/services/business_case/presets.py`, `pypsa-gui/backend/services/business_case/preset_apply.py`, the defaults pack, `pypsa-gui/frontend/src/pages/results/investment/businessCaseModel.ts`, `pypsa-gui/frontend/scripts/template-journeys.mjs`.

## Comments

**GK B (96) plan GO with conditions (2026-12-13).** The capex quantity is read as additions: capex is cash at build time, and a stock read would book the whole fleet again in every period.

- C1. Addition rule: add_p = max(0, stock_p − stock_{p−1}) / 1000. A drop books nothing. Name retirements and refresh as a limit, or name the existing lifecycle line that covers IT-hardware refresh. The first period's base is any existing IT capacity the network or run carries (brownfield), never 0 by default. Test a fixture whose stock is neither 0 nor equal to the first addition.
- C2. Fixture values: the reader test uses a stock series where stock ≠ additions in every period, with a rise, a flat step and a drop (e.g. kW [2000, 5000, 5000, 3000] → MW [2, 3, 0, 0]). Expected values are literals, never built from `_it_periods` or the reader. A stock-for-additions mutant and a no-clip mutant are each killed.
- C3. kW per GPU comes from the solve's own record (GK B2 (5)), never the live draft. Empty, zero, negative and non-finite values each refuse with their own reason, and each case is tested. State the GPU-count rule (fractional or ceil) and test it with a non-integer divisor.
- C4. Basis: test `single_period` and `npv_multi_period`, showing where each addition lands, and that a single-period run books its addition once on the engine's own capex basis. A linked total where any period is withheld reads not available (GK B2 (5) S1).
- C5. Units: the existing unit guard checks the reader's unit against the line's unit (MW for Facility, unit for IT hardware). Add a case where they disagree: the line refuses or converts, and never reads MW as kW silently.
- C6. Registration is append-only. Every existing reader version, linked-quantity digest and IC digest stays byte-equal for a project without the preset, pinned by a literal computed on master in a fresh worktree. The new readers' versions and kW per GPU enter the IC digest and staleness.
- C7. Pack rows: a new defaults-pack version lists every unpinned `load_defaults_pack()` caller and tests that the previous version's rows are byte-equal. Each row carries source, year, range and status assumed. A price whose year differs from the pack's base year states its conversion. A cell without a public source goes to the owner through the coordinator.
- C8. Preset apply: both paths fill all five cells, with each test asserting the exact value. `keepStatedCases.json` gets one case each, read by both suites: a stated old line of another quantity source is replaced, and a stated line of the same shape is kept. Check native byte-identity under `project_templates/`.
- C9. Acceptance: a fresh DC hub, apply the GPU-cloud preset, type only the GPU-hours price, and get a finite NPV with no refusal, asserted through the real route. The journey asserts the five cells, with a locator for each.
- C10. Mutants: list the survivors of `mutants.py` on `linked_outputs.py` and `presets.py`. Add hand mutants on each new guard (clip, base period, kW per GPU refusal, unit check). Every added line is killed (UNPINNED-FIX-IS-NOT-OK-1).

Slicing: one GK B PR.

**Builder (DC COH 19b (2), 2026-12-15).** Owner answer to Q7 (DCCOH19B-Q7-1): option 1. Staff and Network and bandwidth leave `gpu_cloud`'s default lines and are the preset file's offered rows, so AC2's "three prices" become one pack price (IT hardware) plus two rows the user adds with their own price. AC4 holds: `test_c9_a_fresh_dc_hub_runs_on_the_gpu_hours_price_alone` reaches a finite project NPV through the real routes. Its fixture finance takes the hub's own tax pack and no debt, because the s2 fixture's sculpted loan does not establish on this case. The journey asserts both price cells are absent.

