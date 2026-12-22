<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 10 hand-off, 2026-12-22

Branch `claude/gridspine-coherence-10-batteries-links`. No PR yet. **Do not open one before faults 1 to 3 are fixed.**

## State

- Built: named refusal, "Not in this study" list, hourly balance, record in `dispatch_balance.json`, reuse note, panel, issue 25, release note, screenshots in `shots-10/`.
- The gatekeeper gave a plan GO with ten conditions; they and the builder's deviations are in issue 10 under Comments. No OK exists yet from any reviewer.
- Last results: the balance tests and `test_year_study_resume.py` pass (40). `prepush.sh` passed all but ruff on the new test file; that is fixed, prepush was not re-run.
- Plain study tables are byte-identical on master and on this branch (24 h ieee39, SHA-256): dispatch `8f3fac661f77ba3004d3b3f8ef3a92ca4b8452419a2614c193cc7d09323773b1`, loads `4941d97b6e125c86b784632c356fec1d566bf28b6063de0c6e6ecd7f883b358e`. Generated here, 24 h: dispatch `623bb517568d7a6735fd8f3c39c9311c0a7bff9207799e6a47860d54ad40cd2f`, loads `ba589630e717fc08b57989e940be932eec981777886946fea3ef9af84e42c5de`. Measure again after the fixes, for the PR body.

## Faults an independent review found (not fixed)

Reproduce with `repro/10/t4_app_solves.py`, which solves through the app's solver. The reviewer ran 1, 2, 3 and 5, and confirmed the refusal in 4; this session has not re-run them.

1. **The balance check is circular.** `check_balance` takes losses from `buses_t.p`, which PyPSA rebuilds from the same generator and load tables. A generator switched off and solved again keeps its old `p` column, so 900 MW too much passes; a load switched off passes 204 MW short. The deviation noted under condition 8 in issue 10 is therefore wrong and must be rewritten.
2. **A battery or link switched off and solved again is refused.** Same stale `p` column.
3. **A multi-period project with load growth is refused with untrue causes.** The app scales `loads_t.p_set` for the solve and restores it afterwards, so the saved demand is unscaled and the dispatch is not.
4. **An emptied `buses_t.p` counts as zero losses.** `ac_pf_service.keep_lp_tables` empties it for projects saved before the app kept the LP tables.
5. **The reuse note is untrue for some dispatches no project fed:** an old run that was itself a reuse, and a generated run that failed before its manifest.
6. Minor: `check_balance` and `_unmapped_elements` run twice per study.

## Proposed fixes (design only, not built)

- 1, 2: read every solved series through the component's `get_activity_mask()` (covers `active`, `build_year`, `lifetime`), with 0 MW and status 0 where inactive: generators, loads, and `_unmapped_elements`.
- 1, 4: take losses from `lines_t.loss` plus `transformers_t.loss`, which PyPSA writes apart from the balance and the app clears before each solve; 0 when both are empty. To check: that they survive the saved file, and what they hold after an AC power flow.
- 3: use the solved demand `loads_t.p` for a project source. Per load and period, a constant ratio to `p_set` is load growth: accept it and add a note. A ratio that varies by hour, or solved demand of 0 against a stated one, is refused as edited after the solve. A uniform edit such as +30% after the solve would then get a note and no refusal, which differs from the approved plan: **ask the gatekeeper first**.
- 5: follow `path` in the source manifest, with a loop guard; without a manifest, read `inputs.json` (`freshness.read_record`), whose `sources` names `from_network` when a project fed it.
- 6: let `tables_from_network` return the record in place of the commitment note.

Each fix needs a test that fails first. Also from the review, not covered: demand response, time-varying switches.

## Then

1. `mutants.py` again on `pypsa_nodal.py` and `year_study.py`. The runs were stopped partway, on commit 5873995d6f. Survivors so far: the two tolerance comparisons at exactly 0.1 MW (equivalent), and `dispatch_source or {}` in `study_dispatch` (`year_study.py`), which the balance tests never reach with None.
2. PR body: the hashes, the survivors, and that the panel still shows `ContractError("...")` around the message (existing behaviour, condition 10).
3. Reviewers: GK "Review · GK — GridSpine gaps", `session_01G7qCuiTiVZrHA66KqMmx9n`. UX: UX (59), `session_01G7qCunjy9oL7wbeRWj5SV8`, not told yet; send it the panel change before the PR. Send the coordinator `review <pr>: second pass` when the PR is open.
4. Merge order with "GridSpine 01 (2)", agreed: the first PR ready merges first; the second merges master and re-runs `tests/gridspine/test_network_source_balance.py` and `test_saved_solve_gates.py`. Both edit `dispatch_from_network`.
