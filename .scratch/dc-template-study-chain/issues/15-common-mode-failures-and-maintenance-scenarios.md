<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 Common-mode failures and maintenance scenarios

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13
Size: L
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D2
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Beta-factor common-cause groups (gas supply, shared switchgear, shared cooling) in the RBD and in `mc.py`, which today has independent two-state outages only. The existing maintenance windows are coupled to failure scenarios: a failure during maintenance, and a maintenance calendar optimised away from stress months.

## Acceptance

- A common-cause group lowers N+1 availability as the beta-factor formula predicts (test)
- MC with common-cause matches the closed form on a two-unit case
- The maintenance-overlap case is counted

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/mc.py`, `copt.py`, `rbd.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (44) plan GO, 2026-12-03, conditions verbatim:

Your question: no default β in the template, and no template_groups helper in this PR. Groups are opt-in. If a helper comes later, it derives membership from topology (fuel_pool, chiller trains, units behind one switchgear branch), never from names. File it as a follow-up issue and name it in the PR body. Split at ~1,200 lines as you said.

C1. Default byte-identity: with groups=() and common_cause=(), rbd.simulate, cross_check, mc.sample_capacity, sample_unit_states and mc.simulate outputs are bit-identical to master. Pin them against literals or stored master output, never the same code with the argument monkeypatched (GK A (32)). The CC streams come from their own SeedSequence child, so per-unit common random numbers are unchanged; test it. template_rbd is unchanged (0.994770877718067 / 0.9944870649760871).
C2. Model statement: the docstring states the shock model as built: members (1−β)λᵢ, one group event at λ_cc = β·mean(λᵢ), MTTR = mean member MTTR, all members down. Say that for unequal members β·mean is a convention, and cite IEC 61508-6 and Billinton & Allan (public sources only). Test: equal members reduce to the textbook β-factor 1-of-2, U ≈ q′² + β·q, against a hand literal.
C3. Closed form: pivotal decomposition over the 2^g group states, calling rbd.availability on the modified tree (members' λ scaled; members of down groups at q=1). No copy of the rbd algebra, and ram._walk/_combine untouched. Test it on a non-series-parallel case (a 2-of-3 with two members in one group) against brute-force state enumeration.
C4. Validation fails closed by name: unknown member, fewer than 2 members, groups overlapping, a standby member, more than 10 groups, β outside [0,1) or non-finite, unknown kind. Also refuse by name a member whose outages are inside p_max_pu (no two-state chain to share; GK A (43) ruling 5), and a member that is not credited in the model (not_credited). One test per case.
C5. rbd↔mc consistency: one group definition maps to both engines by component or unit name resolved from the model, not re-derived separately. Test: the two-unit case gives 1 − A_closed inside the band of both rbd.cross_check and mc.simulate at a pinned seed, with the tolerance derived from the MC standard error and stated. MC resolution follows the adaptive-draws rule (GK A (35)): pin max_draws where you compare.
C6. Maintenance windows: refuse by name windows outside [0, hours in year], start ≥ end, overlapping windows for one member, and unknown members. Say how a year-end wrap is entered (two windows), and test it. The calendar availability is the time-weighted closed form, tested against a hand case with two members on overlapping windows.
C7. One maintenance source per member: a member with deterministic windows here and a non-zero `planned_hours_per_year` in ram.py Support is refused by name (or one is defined to win; say which, and test it), so planned outage is never counted twice.
C8. "Failure during maintenance": count the hours and shortfall hours per draw, with a band, where a forced or CC outage coincides with another member's window in the same redundant set. The redundant set comes from the tree (parallel or k-of-n siblings), not names. Test a hand case where the expected overlap hours are a literal.
C9. place_maintenance: greedy longest-first at week granularity, cost = Σ stress over the window. Name the stress series' source (e.g. the DC 11 bundle's net load), and keep members of one group or redundant set from overlapping. When no non-overlapping placement exists, refuse by name, never overlap silently. Tests: windows move off the stress months, never overlap, and an infeasible case is refused.
C10. Before the OK: mp-code-review against issue 15, and scripts/coord/mutants.py on common_cause.py (and maintenance.py) and the rbd/mc diffs, with survivors argued. Required kills: (1−β) on members, λ_cc = β·mean, member up = own AND group, the separate CC seed child, the q=1 for down-group members, the disjoint-groups check, and the no-overlap rule in placement.

Tests pin literals, never the module's own constants.
