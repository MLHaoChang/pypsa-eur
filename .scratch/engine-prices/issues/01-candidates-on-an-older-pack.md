# A data centre project on an older pack can't take a candidate whose prices are the same

Status: ready-for-agent

From the review of E5-31, agreed with the finance gatekeeper.

A combined cycle, gas turbine or fuel cell can be added only to a project on the templates' current defaults pack
(`services/dc_candidates.py`, `_pack_problem`). Every move of that pack locks older projects out, also when the
candidate's own rows are equal in both packs, as from 2026-12-07 to 2026-12-25.

Wanted: allow it where every row the candidate is priced from is equal in the project's pack and the current one.

- Take the rows from the code that prices the candidate, not from a list of its own.
- After the first candidate the project names two packs. The second one must still be possible under the same rule.
- Different rows, several packs with different rows, or no pack: refused as today, with today's message.
