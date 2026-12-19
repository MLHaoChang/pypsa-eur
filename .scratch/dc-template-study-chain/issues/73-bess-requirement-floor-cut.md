<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73 BESS requirement above the LP becomes a floor cut

Status: ready-for-agent (needs a GK A plan GO before code)
Review: GK A
Blocked by: 19
Size: M
Source: GK A (57) plan verdict on DC 19 PR 1 (F1)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

DC 19 PR 1 reports the four-stage BESS requirement next to what the solved network holds and names the shortfall, but adds no cut. When the requirement is above the solved plant (power, usable energy or inverter MVA of a role group, or strings), the sizing loop should propose a floor cut so the next round buys it, through `sizing_loop.CUT_DIRECTIONS` (floors only rise).

Also settle where the sizing loop's split stores carry their battery role: `bess_roles` tags StorageUnits, and a split `Store` without `eh_bess_role` reads as unset (generation side), so the load-side group of a sizing-loop table holds no unit until the stores are tagged.

## Acceptance

- A table shortfall becomes a floor cut and the next round closes it (test)
- Template before/after results stated (MONEY-YR-SEED-1 pattern)

## Triage (GK A (62), 2026-12-19)

Ready: its blocker, 19, is done. Plan conditions for the GK A plan GO:
- T1: each new key enters `sizing_loop.CUT_DIRECTIONS` as "floor", so `merge_cuts` never loosens it. A test shows that a lower proposal leaves the held floor alone.
- T2: the cut enters the round's input fingerprint, appended only when present (the AS-02 pin).
- T3: a run with no shortfall is byte-equal to master. Pin it with a literal or with master's function.
- T4: one owner for a split Store's battery role. Today `split_storage.add_split_storage` moves `eh_bess_role` to the Store, but the sizing loop's own stores do not, and `bess_roles` reads StorageUnits. The plan names which module owns reading the Store role, with a test that the table's load-side group holds its units.
- T5: the integer string count is rounded up, never down, with a hand case.

## Comments

GK A (62) plan GO, 2026-12-19, verbatim:

> plan GO for DC 73, one PR, with your allowlist and conditions D1–D9. Your shape for T1, T2, T3 and T5 is accepted as written. For T4, take your first option (bess_roles.store_role), with D1 and D2.
>
> D1. Explicit role wins, and a conflict is named. An explicit eh_bess_role places the Store in that role's group. Your test line "an explicit generation_side role on one still puts it there" must show it in the generation_side group, not load_side. A Store with explicit generation_side and smoothing_tier = 1 is a contradiction: smoothing rows bind it, but its role says no smoothing. store_role refuses it by name (store and both tags), and the table refuses with that reason. Never resolve it silently.
>
> D2. Two readers, one fleet (GK A (60) 4). From this PR, the four-stage table and the new rows read store_role, while the MC readers keep role_of. So a smoothing-tier Store with no role sits in the table's load_side group, while the MC treats it as unset.
> - The table says so: a line naming the Stores whose role was derived from smoothing_tier.
> - File the MC follow-up as an issue file before merge, and name it in the PR body.
> - The PR body and release note state the T3 exception: DC 19 tables of such projects move groups. Put it in the before/after table.
>
> D3. Each LP row reads exactly what the table reads as "held". Power, energy window and MVA in sizing_cuts must be the same expressions the table uses on a solved n. A test on the real-HiGHS case asserts the table's held equals each row's left side at the optimum, for every group. A time-varying e_max_pu/e_min_pu is refused by name, or read exactly as the table reads it. Pick one and test it.
>
> D4. Refusal before the solve covers caps as well as fixed sizes: a group whose sum of p_nom (fixed) or p_nom_max/e_nom_max (extendable) is below its floor is refused, with sizing_cuts' named refusal naming the group, key, floor and cap. A floor whose group has no Store is refused, as you planned.
>
> D5. One canonical place for a group floor. State which Link carries each cut_bess_* value. If a value is repeated across links, the copies must agree; disagreeing copies are refused by name, and that is tested. The fingerprint appends hash that canonical value.
>
> D6. No ratchet. State whether the table's requirement depends on the round's held sizes, including stage 4's string lift. If it can, add a test where round 2 meets round-1 floors and proposes nothing higher, so the loop converges. A floor proposal never exceeds the requirement it came from.
>
> D7. A refused table is visible. When the network has BESS Stores (tagged or role-derived) and the table refuses, the run's checks carry a named "could not be checked: <reason>" entry (GK A (59) 5). Only a network with no BESS adds nothing. The T3 literal pin covers both the no-BESS and the no-shortfall cases.
>
> D8. Real wiring, not only the stub (GK A (61) 1). The stub-solve closure test stays, and you add one test that runs the runner's own tagging function on a split-store network, then builds sizing_cuts rows from that network with real HiGHS. It shows round 2's floor binds. No hand-set columns, so a column-name or group-key mismatch between tagger and rows fails.
>
> D9. Mutants: run mutants.py on the changed lines of sizing_cuts, bess_four_stage, bess_roles and the runner. Hand-mutate each refusal guard, the ceil in T5 (floor, round, and dropping the 1e-9), each row's coefficient (e_max_pu−e_min_pu, s_x), and store_role's precedence (explicit versus derived). List every survivor in the PR body with a killing test or an equivalence argument.
>
> Also run record.py's tests and the T2 fixture test at the trial merge. Send me the PR when it is open.
