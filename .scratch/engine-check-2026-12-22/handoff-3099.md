<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off 3: #3099, connection schedule on a sized link (E8-11, E8-12)

Delete this file before the PR merges.

**State.** Code, texts, pictures and every test the reviewers asked for are in. Since a7f8ebe8 no engine code changed: only texts (import-cap table, RAM stage, report), tests, pictures, the release note, issues E8-16 and E8-17. This PR's own base for diffs, mutants and affected tests is the tree of `git merge-tree --write-tree 213294de 7ac3a340`: commit it with `git commit-tree <tree> -p 213294de`, put HEAD's tree on top of it as a second commit, check that out in a worktree and pass the first as `--base`.

**Verdicts.** UX (68) OK @9f7c62ba (carries; a new head only after a hand-solved conflict). GK finance (3) OK @1c8f5e89 for the import-cap costs (carries while `levers.py` needs no hand resolution). GK A2 (14) and second pass (18): no wrong result, verdict on the final head. GK A2 is now (15), session_01G7qCunN5merhGZEy8dEEHK. All points of issuecomment-7954778720 and -7955196407 are tested or explained in the PR body.

## Left

1. **Affected tests**: `affected-tests.txt` beside this branch's `.scratch` folder lists what finished on f84249a3, in the order they ran; a file without a line did not run. One failed, `test_eh_front_stage.py`: a pinned digest of the report saw the new fields of the lever rows. Fixed in the test by its own pattern (fields checked by value, then left out); the digest is master's again. Look for other pinned reports or digests that hold lever rows. The run stops with this session: run the rest, best on the merged head.
2. **Mutants**: `levers` was running; its survivors so far are tested or in the PR body, except three found last, all by reading without effect on a result: line 177 `cap * (1 + 1e-9)` to `cap`, line 187 `<` to `<=`, line 275 without the check for the `p_nom_extendable` column. By hand on copies, all caught: load shape (6), plausibility (4), import cap (2), island study, fixed steps, `clip(lower=0)`. Not run by the script: load_shape, plausibility, rbd, cfe_constraint, energization, objective, contingency_dispatch, sizing_loop_runner, _build, solver_service, site_import_calculations, mix, option_ranking, record, chapters, bundle_chain, study_chain/__init__. It makes no mutants for process_uc, island and island_survival: remove `wrap_lp` by hand there (island study done).
3. **Merge master** once #3080 and #3096 are both in (last seen open at a8e0e349 and 942e061e), then `prepush.sh` to the end, random order included: that step has not run at all. The last `prepush.sh` (on 1c8f5e89) had it switched off and its mapped backend step cut at 60 s.
4. PR body: results of 1 to 3, the session id. Then the final head to GK A2 (15) and second pass (18), session_01G7qCuo2Nt1LAKgWndJ6jns; green CI on it; `ready for batch <full sha>` to merge lead (7), session_01G7qCujeeqpxzhbrTjaevGt.
5. Afterwards E8-15 (rank A), plan first to GK A2.

The stop hook asks for a push whenever commits are local, so the branch got several pushes instead of one.
