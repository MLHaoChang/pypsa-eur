# NoRFeUQT: builder, generic engine (package G)

Session session_01G7qCujKhJyNruVNoRFeUQT. State of 31 December 2026, 11:20 UTC. This session closes (owner's order: 15 sessions). Plans and conditions for later work: `NoRFeUQT-later-work.md`.

## Open: #3273, the reactive readiness row reads what the site exchanges (E6-01)

**Goes to session_01G7qCuivkC63sLKhvoffYqe.** It was stopped until 4 January.

| | Branch | Head |
|---|---|---|
| The PR | `claude/readiness-reactive-row` | 05406e16aa5cdd7d2e59924f410674dcdb6cae2c |
| Newer work, fast-forward of the PR head | `claude/readiness-reactive-row-wip` | 85274bf985f7085f1f0992a99d0600bf6e520cf2 |

The newer work holds: UX's three asks of comment 8002993308 on the notes, the fix for the red CI of 24 December (an import without a guard), the second pass's asks (a bank whose step jumps over the band is to be split; an hour without a figure counts as unsolved; tests for four faults), the sentence on how many hours were studied, and #3309. Related tests were green on it on 24 December; the nine templates and prepush have not run on it.

**Verdicts:** none holds. UX NOT OK on 05406e16 (its three asks are built, not yet answered on the PR). Second pass (18) and GK A2 gave their asks by message.

**Missing, in this order**
1. Wait until #3269 is merged (session_01G7qCumsBwwr3v9eR6JHCau). Without it nothing marks a generating plant, and `eh_ipp_hybrid` would read a false pass.
2. Merge master into the `-wip` head. Against master 20b89ef8 and against #3269 at fae7f4f7 two files conflict: `services/adequacy/grid_readiness.py` and `tests/test_grid_code_byte_identity.py`.
3. Check: public gridspine functions with a `campus` argument refuse a campus with switches first, or are listed (`tests/gridspine/test_switches_campus.py`, `test_switches_refusals`).
4. Tests, byte identity, the nine templates with #3269 in; `eh_ipp_hybrid` must read "Not checked".
5. prepush, ONE push to the PR branch, new numbers in the PR text, answer to UX's comment.
6. OKs: UX, GK A2, second pass.

## Done

Merged since 29 December: #3428, #3445, #3449, #3489 (issue 78: inputs, reliability and load now mark their study step), #3591. Before: #3121 #3128 #3152 #3160 #3162 #3173 #3185 #3191 #3244 #3255 #3278 #3285 #3286 #3287 #3309 #3316 #3321 #3348 #3363 #3386.

#3269 went to a new builder on 31 December.

## Unpublished

Nothing worth keeping. `claude/loadflow-honest-hours-wip` (553182894c) holds one test of four lines that came after #3152: the flow's own notes and rows pass the check of stored fields unchanged. It can ride in the next load flow PR.

Left out on purpose: local merges of branches that have landed since, a change to `routers/study_chain.py` for batch 49 that was not needed, and helper files for planted faults.

## Seen, not mine

`tests/test_eh_staged_hubs.py::test_the_single_year_h2_hub_case_buys_grey_h2_in_its_counterfactual` failed on this machine on master 87926ac9: 12,807,558 against 12,948,785 with 1 % allowed. Told the merge lead on 30 December; it may be this machine's solver version.

## Files only I should change

None.
