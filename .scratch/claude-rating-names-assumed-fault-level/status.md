<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-24 status

Branch `claude/rating-names-assumed-fault-level`; base #3358 @4622909d with #3372 @ab3c0f7e merged.
Lands after both; number, sha and OKs go to the merge lead (session_01G7qCujeeqpxzhbrTjaevGt).
Mark: `ASSUMED_FAULT_RULE = "assumed-fault-level-1"`.

## Done
Engine `gridspine/static/fault_level_assumed.py` (+ study, switches, invest), `schema.sources.is_stated`,
`run_changes` reason, schedule, workbook note, grid readiness count, page, release note.

## Left, in order
Schedule tests; `npx tsc -b`; affected tests; ruff; mutants on fault_level_assumed; mp-code-review;
nine templates before/after and extra run time of the largest; prepush.sh; draft PR with `Session:`;
GK GridSpine, then second pass and UX. MILP path not tested.

## Say in the PR
- Tie normally open still gets the sentence: this study keeps the grid in the short-circuit case (GK asked for none).
- A chosen rating's "holds up to" includes Ib/Ith, as the choice does (PCC example 3747 MVA at 20 kA); a declared
  one only Ik''/ip.
- #3239 (cable rule) open; keep #3215's `ikss_min_end_ka` column; #3351 `grid_checks.py` not on this base.
