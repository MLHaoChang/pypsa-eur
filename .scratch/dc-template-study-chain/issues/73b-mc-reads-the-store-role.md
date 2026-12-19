<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73b The adequacy Monte Carlo reads a split Store's role through store_role

Status: ready-for-agent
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

GK A (62), triage: ready-for-agent, Size S, one PR. N1 pick: refuse by name. `units_from_network` refuses a split
Store with a time-varying `e_min_pu` / `e_max_pu`, naming the store and the column (the rule `sizing_cuts` applies to
the energy floors); with a battery present the runner shows D7's "could not be checked: <reason>", never a silent
static read. Guard: survey shipped templates, fixtures and the PyPSA-Eur import first; if any has such a Store, ask
the owner (refuse vs read min-over-t) instead of building.

- M1: sweep every `role_of(` caller that reads `n.stores`; list each in the PR body as switched or kept with its
  reason. StorageUnits keep `role_of`.
- M2: the MC fingerprint appends a Store's derived role only when one is derived, byte-equal to master otherwise.
- M3: the 73 table note "the MC still reads them as unset (issue 73b)" removed or reworded in the same PR.
- M4: MC before/after on the DC template and the weak-flat campus in the PR body (MONEY-YR-SEED-1); the hourly
  credit moving for derived stores is intended and named in the release note.
- M5: tests (no hourly credit for a smoothing_tier Store with no role; contradiction refused; byte-equal when
  nothing derived; the N1 refusal at the table and at the runner entry); each switched call site hand-mutated back
  to `role_of` must be killed.

GK A (62), plan GO (DC 73b, one PR). The guard survey found no shipped split Store with a time-varying `e_*_pu`
(templates set none; the fixture is a field schema; the PyPSA-Eur import's EV, heat and PTES Stores carry no split
`charger` tag), so the refusal is built. M1 KEEP reasons accepted: `bess_roles.notes` (the LP enforces the flag) and
the StorageUnit-only readers.

- P1: `eh_readiness` may keep `role_of` only if its row claims nothing about how the MC counts the Store; if the
  text says an unset Store counts as generation side, reword it for a derived Store so readiness and the MC never
  contradict (GK A (60) 5).
- P2: the contradiction the fingerprint skips is refused by name in every switched reader (the MC walk and
  `critical_feeders`), one test at each site.
