<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40b Study basis: Guided card and Expert criteria table

Status: done (#2520, #2533)
Review: UX + GK B
Blocked by: 40
Size: M
Confidentiality: SAGC-1 and GC-TEXT-1.

Issue 40 stores the study basis (`services/study_chain/basis.py`, `study_chain.basis` on the project meta) and returns it on `GET /study_chain` (`basis`: the basis, whether it is the template default, and any problem). Nothing shows it or edits it yet.

## What

- Guided: a short "What this study must meet" card with the defaults in plain words (availability goal, ramp limit at the connection, power-quality and frequency/voltage limits, CO2 and CFE targets, money year), each marked "assumed" while its source is a user choice.
- Expert: the full criteria table (value, unit, pass rule, source, citation or note) with a per-criterion override, plus the boundary (point of connection, assets in and out, grid role).
- A write route for the override and the boundary. It calls `study_chain.override_criterion` / `store_basis`, so every write goes through `basis.validate`. It needs a route-parity declaration, a lock-policy fragment and a chat disposition (fragment folders, steward step 2).

## Acceptance

- Guided and Expert render the same basis; an override in one shows in the other.
- An invalid override is refused with the criterion and field named, and nothing is stored.
- A stored basis that does not validate shows as a problem, never as the default.
- Overriding a criterion a done stage judged shows that stage out of date (`basis:<id>`).

## Settle before the write route (GK B on #2342)

- An `override` on a `reported` criterion (a CO2 cap, a CFE target, an availability goal where the pack sets none) keeps the rule `reported`, so the new value is never judged and no error says so. The route must either set the criterion's judged rule (`<=` for co2 and availability, `>=` for cfe) with the value, or refuse it with the reason.
- Re-sending the current value with a new note is a no-op today, so the note is dropped. Decide whether a note-only change is stored (it does not move the fingerprint: cite, note and source are outside it).
