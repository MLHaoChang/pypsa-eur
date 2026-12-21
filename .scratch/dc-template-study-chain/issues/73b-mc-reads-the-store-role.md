<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73b The adequacy Monte Carlo reads a split Store's role through store_role

Status: done (#2953; the MC fingerprint and hourly credit read store_role, the N1 refusal at the table; contradiction refusal in #2968)
Review: GK A
Blocked by: 73
Size: S
Source: GK A (62) plan GO on 73, condition D2 (two readers, one fleet)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

From 73, the four-stage BESS table and the sizing loop's BESS floor rows read a split Store's battery role with
`bess_roles.store_role`: an explicit `eh_bess_role` wins, and an unset Store flagged `smoothing_tier` reads as
load side. The adequacy Monte Carlo readers still call `bess_roles.role_of`, so the same Store reads as unset
there (reserve and shifting, hourly discharge credited):

- `services/adequacy/mc.py` (the storage walk's `hourly_credit`)
- `services/adequacy/portfolio.py` (the MC network fingerprint's role columns)
- `services/adequacy/critical_feeders.py`

Move them to `store_role` so one fleet has one role, and state the MC before/after on the DC template.

## Acceptance

- A smoothing_tier Store with no role gets no hourly discharge credit in the MC walk (test)
- The MC fingerprint hashes the derived role, appended only when a Store's role is derived (byte-equal otherwise)
- Template before/after MC results stated

## Also (GK A (62) N1 on #2939)

The four-stage table (`bess_four_stage.units_from_network`) reads a split Store's static `e_min_pu` / `e_max_pu`
even when `stores_t` holds time-varying values; this predates 73. The 73 floor rows refuse an energy floor on a
time-varying window, so only the table's own held energy is affected. Refuse or read the series exactly, with a
test.

## Comments

GK A (62), triage (verbatim): ready-for-agent, Size S, one PR.

GK A (62) N1 pick: refuse by name. units_from_network refuses a split Store with a time-varying e_min_pu/e_max_pu, naming the store and the column (same rule sizing_cuts applies to energy floors). With a battery present, the runner then shows D7's "could not be checked: <reason>" entry, never a silent static read.
Guard: the plan first surveys shipped templates, fixtures and the PyPSA-Eur import for a split Store with time-varying e_*_pu. If any shipped source has one, stop and send the coordinator an owner question (options: refuse vs read min-over-t) instead of building.
Conditions:
- M1: sweep every role_of( caller that reads n.stores (git grep) and list each in the PR body as switched, or kept with its reason. StorageUnits keep role_of.
- M2: the MC fingerprint appends a Store's derived role only when one is derived, pinned byte-equal to master's function when nothing is derived.
- M3: the DC 73 table note "the MC still reads them as unset (issue 73b)" is removed or reworded in the same PR.
- M4: an MC before/after on the DC template and the weak-flat campus in the PR body (MONEY-YR-SEED-1). Hourly credit moving for derived stores is the intended change; name it in the release note.
- M5: tests: smoothing_tier Store with no role gets no hourly credit; contradiction refused; byte-equal when nothing derived; the N1 refusal at the table and at the runner entry. Hand-mutate each switched call site back to role_of; each mutant must be killed.

GK A (62), plan GO (verbatim):

GK A (62): plan GO for DC 73b, one PR, as planned. Record this GO and conditions P1–P2 with M1–M5 in the issue's `## Comments`. The guard survey settles N1: no shipped split Store has a time-varying e_*_pu, so build the refusal. Your M1 sweep and its KEEP reasons are accepted: bess_roles.notes (the LP enforces the flag) and the StorageUnit-only readers.

P1, eh_readiness:152: keeping it is fine only if the row asks the user to set a role and claims nothing about how the MC counts the store. If its text says an unset Store "counts as generation side" or similar, reword it for a derived Store, e.g. "role taken as load side from smoothing_tier; set eh_bess_role to confirm", so readiness and the MC never contradict each other (GK A (60) 5). Report which case it is in the PR body.

P2: the contradiction that the fingerprint skips is refused by name in every switched reader: the MC walk and critical_feeders. Add one test at each site, not only in the MC walk.

Review handed from GK A (62) to GK A (63); the plan GO stands with M1–M5 and P1–P2.
