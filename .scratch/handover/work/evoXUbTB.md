# Builder of task 26: load flow for every stage (closed 31 December 2026, 11:20Z)

Session `session_01G7qCunZf3A2sevoXUbTB8R`. Order: integrated-design issue 43 (STAGED-AC-1) on `claude/reliability-network-spec`.
The three PRs go to `session_01G7qCunEoU4EQ21Nzw9RPkd`. Nothing is unpushed; no stash.

## Open PRs (one batch, GK GridSpine's condition)

| PR | Branch | Head | Verdicts |
| --- | --- | --- | --- |
| #3601 flow per period | `claude/ac-pf-per-stage` | `4bc584b40634bf455374c1c64585e117851365a9` | GK OK, SECOND PASS OK, SECURITY OK on this head. |
| #3615 readers, results guard | `claude/ac-pf-per-stage-readers` | `34b60ecac0c2b054541ac11fcb529ecf1070d2be` | GK OK and SECOND PASS OK on `6a3adc08`: renew for one commit. SECURITY NOT OK on `6a3adc08`, its one point fixed in `34b60eca`: verdict asked. |
| #3632 readers outside the results routes | `claude/ac-pf-per-stage-outside` | `1d506119091fcd8c021681e09b9bf8c957cd07f1` | GK OK and SECOND PASS OK on `2eec021e`: renew for the merge of #3615. SECURITY renews once #3615's fix is in (it is). |

Reviewers: GK GridSpine `…b6KvCYQb`, second pass SP18 `…6jns`, Security `…9kF13t6G`. All three were told the new heads and who takes over.

## Next steps

1. Collect the three renewals on #3615 `34b60eca` and #3632 `1d506119`. Push nothing meanwhile: a push voids them.
2. Full prepush on both heads (see "Checks not run").
3. `scripts/coord/premerge.sh` for #3601, #3615, #3632, then `ready for batch <full sha>` to the merge lead for the three together. Take master in only when the merge lead names a commit.

## Checks not run

- #3615 `34b60eca`, #3632 `1d506119`: only the flow-per-period test files were run locally (passed). No full prepush, and CI on these heads was not yet seen.
- Prepush on #3615 `6a3adc08` passed with the mapped backend tests and the random order cut off at 1500 s (no failure). On #3632 `2eec021e` it was stopped before its end; CI was green there.
- Mutants (`scripts/coord/mutants.py`) on the reworked `services/results/flow_periods.py`: not rerun after the record check and the last fix.

## Not started (issue 43, second PR's later slices)

- The N-1 screen and the MATPOWER, PSS/E and PowerFactory exports state the period or refuse.
- GK's point: a stored flow that is dropped on load must not leave its loading, voltages or losses in the report, the workbook, the maps or the grid readiness card. One test per reader.
- The Load flow page: "not in service" and "not calculated" as words, not only colour (option 1 only; to UX and GK app).
- Adequacy readers that ask `n.is_solved` were not traced to the end (said in #3632's text).

## Known limits and things to file

- How it works: `flow_periods` is the one place readers ask. `record(n)` returns a checked copy or None; `partial(n)` names the periods missing after a flow alone; the results routes answer 409 `flow_period_missing`. `_held_run()` says which run is held and refuses nothing; `_results_run()` judges it.
- `tests/test_integrated_design_inputs.py::test_a_build_without_the_campus_study_has_rules_too` depends on test order: it fails with `-n 4` on that file, also on #3601's head, because `inputs.rules` is cached and can be filled under the test's monkeypatch. Told to the coordinator; not fixed.
- Seen and not filed: loading reads 0 % for links and lines not yet built when the source is the optimisation; the report chapter reads `max_loading_pct`, which the rows lack; empty generator `p_set` in a flow that is not per period.
