# Builder for the resting PRs (session_01G7qCumjQPuYBmqU5XYFJC2)

State at 2026-12-31 11:20Z. Role: builder; brings open PRs whose builders rest to "ready for batch". **This session stops here (owner decision MODEL-SPLIT-1); a successor goes on from this note.**

## Tasks and PRs

| PR | branch | head | state |
|---|---|---|---|
| #3547 | claude/board-split-hours | b8f3c8fcc2d7f6a21f8ca63f9d2c3429478b53d6 | GK, SECOND PASS, SECURITY OK on this head. Holds #3560 @072d2cda and #3602 @6034c8c8, which both left their batches; cannot land before their new heads. |
| #3401 | claude/site-boundary | 8259b633d6f14c763a2ca086fb86ebcbba88f03c | GK, SECOND PASS, SECURITY, FINANCE OK on this head. Holds #3560 @072d2cda; waits for its new head. No CI ran on this head. |
| #3430 | claude/sweep-counts-what-was-built | 6cfbb3c5f68ba994bd600a235f204686dc888c26 | One commit on a038711f for Security (bound on all starts together, no figure beyond the largest number). On a038711f: GK OK, UX OK. All four renewals asked on 6cfbb3c5; GK asked from GK A2 (session ending kHXsgV2UEkGxhWdJd), since GK A3 is closed. Holds #3560 @072d2cda. |
| #3473 | claude/missing-repair-time-join @ff08491fcaf183ba03c57e01490cce44f0d79c0a (the former builder's join, not yet on the PR branch) | PR head d211b0c6 | waits for the merge lead to name the commit to join (after #3636, #3304, #3314 #3328 #3331). |
| #3497 | claude/branch-outages-in-the-range | c7f4ec824083c6786244bd0e6335f978137145fe | not started; directly after #3473, engine revision 19. Does not rely on #3385 or #3404. |
| #3508 | its PR branch | e936884f | not started; after #3497. |
| #3391 | its PR branch | abe75c74 | not started; holds #3343, waits for its new head. |

## Done

- #3547: master taken in, the eight review asks answered (95fc3240), joined with #3560 and #3602 as the merge lead asked.
- #3401: master taken in by hand (finance_case.py, solve_rules.py), the owner-less assets read by `meter_sides` (00652575), joined with #3560, tests follow (8259b633).
- #3430: reduced to its part 2 because master has E4-17 since batch 70; limit on repair times for Security (d75dde2f), reworked after three NOT OKs (a038711f).

## Unpublished

Nothing. All commits are on the PR branches.

## Next step for the successor, and what it waits for

1. #3430: collect the four verdicts on 6cfbb3c5 from the PR (GK from GK A2, SECOND PASS from the engine second pass ending WndJ6jns, UX ending joJiBoJm, SECURITY ending 9kF13t6G). Security may ask for a lower bound than `_Lag.ALL` = 1,000 million; that trades against the figure of every hourly year (about 530 million points, 30 s) and goes to the coordinator as a question.
2. #3547, #3401, #3430 all hold #3560 @072d2cda, which left its batch for rework; #3547 also holds #3602 @6034c8c8 (new head 27a86443, planned for batch 90). When the merge lead names #3560's new head: join it once into each (a clean merge carries the OKs; hand work does not), run `scripts/coord/premerge.sh <pr>`, send `ready for batch <full sha>` with the output to the merge lead. Never merge a batch's commit, only a PR head the merge lead names, or master. An open question at the coordinator: whether #3547 should get a new PR without #3560/#3602 instead (my answer by default: wait).
3. #3473: when the merge lead names the commit (after #3636's successor, #3304, #3314 #3328 #3331): join it onto claude/missing-repair-time-join @ff08491f, keep `Transition.q` in mc.py `_unit_chain`, rare_outages.py, joint_outages.py, plant_chain.py, `simulated` in eh_stages/link_supply and study_rules NO_REPAIR_TIME/SHORT_REPAIR; compare the nine templates with master; push once to the PR branch; engine GK and second pass read the join, UX and Security renew.
4. #3497 directly after #3473 with engine revision 19 (its text still says 28 as a placeholder: `engine_revision.py` and `tests/test_reliability_engine_revision.py`). Then #3508. #3391 after #3343's new head.
5. Extra checks before each "ready": `python smoke/template_parity_fixture.py`, `tests/test_investment_case_tripwires.py`, `python tests/run_qa_drivers.py`, the source scanners, `tests/test_tool_name.py`.

## Local test results

- #3430 @6cfbb3c5 (same results on a038711f): `scripts/coord/prepush.sh` (PREPUSH_MAPPED_CAP=1200 PREPUSH_RANDOM_ORDER=0) passes, mapped backend cut at 1200 s without a failure; `python smoke/template_parity_fixture.py` exit 0; `python tests/run_qa_drivers.py` 34 pass; `pytest tests/test_process_loss.py tests/test_report_grid_risk.py tests/test_grid_risk_production.py tests/test_investment_case_tripwires.py tests/test_hourly_assumption_audit.py` exit 0; vitest GridRiskTab 24 pass.
- #3401 @8259b633: prepush passes (mapped backend cut at 1800 s), parity exit 0, tripwires and scanners exit 0; QA drivers 34 pass on 498f2199.
- #3547 @b8f3c8fc: prepush passes (mapped backend and random order cut at 600 s), board files, audit and scanners exit 0.

## Notes for whoever continues

- `ruff format` must not be run on `process_loss.py`, `chapters.py`, `test_process_loss.py`: they are not format-clean on master and it rewrites them whole.
- The pictures `.scratch/process-loss-limit/*.small.png` show the real tile on stand-in data, rendered outside the app.
- UX, can wait (#3430): a repair time of about a second still counts a whole step per outage; refusing such a value where it is entered would be clearer.

- #3430 timing, surplus output, hourly year, all starts of one Link: about 30 s at any repair time up to 438 h (46 s), 78 s at 1,000 h, 669 s at 8,760 h before the bound; `_Lag.ALL` = 1,000 million points sends the last two to the stand-in figure.

## Files only I should change at the moment

None.
