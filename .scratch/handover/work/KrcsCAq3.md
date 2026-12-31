# Builder, session_01G7qCuj9invhnxEKrcsCAq3 (closed)

State at 2026-12-31 12:10Z. Closed by the owner's wrap-up. Taker of everything below: session_01G7qCumsBwwr3v9eR6JHCau (grid studies). Nothing is unpublished; every checkout was clean with nothing unpushed.

## PRs, each with branch and full head

| PR | Branch | Head | State |
|---|---|---|---|
| #3306 | claude/outage-screens-reactive-limits | 08db73d8da76139537e4eec12c7698e2b53dc796 | all four OKs; in batch 87 (#3646). Push nothing. |
| #3269 | claude/generating-plant-reactive | fae7f4f722087e0aecdddff4ac6174064fee041b | all five OKs current (GK 8252588725, UX 8246252205, SECOND PASS 8247618588, SECURITY 8246456791, FINANCE 8246437945). "ready for batch" with premerge output sent to the merge lead at 11:30Z. #3273 waits for it. |
| #3408 | claude/island-ride-through-follows-the-site | cf946d497836b1f6306e6fa5550295ab3954fcd1 | = d7537fab + merge of #3635 @9011d06b. On d7537fab all four stood. Renewal for the join: UX OK is in; GK A2 (session_01G7qCukHXsgV2UEkGxhWdJd), second pass, Security asked. |
| #3296 | claude/frequency-hours-without-flow | 0098d7d6fd0457c177c811b03d6c3638434a4132 | = bb3c3b94 + merge of #3635 @9011d06b + merge of #3383 @74738c12. On bb3c3b94 all four stood. Renewal for the joins asked: GK GridSpine, second pass, Security, UX. |
| #3680 (draft) | claude/unit-trip-every-source | 0e4d19838c04a25275a729f755c81148495b8f4b | fault 5 of task 02. Built and tested, not reviewed, templates not measured. |
| #3455 | not touched | | after #3383 is live: one merge; expect clashes in two issue notes, `gridspine/producers/campus.py`, `pypsa_nodal.py`, `service_years.py`. |
| #3439, #3243, #3448 | not touched | | wait for task 02's fixes. #3439 shares `gridspine/static/frequency.py` with #3296 and #3680. #3276 contains all of #3243 (news, 10:39Z). |

## Next steps for the taker

1. #3408: answer the renewals; then `scripts/coord/premerge.sh 3408` and "ready for batch <head>" to the merge lead. Before it lands the owner gets a table of template sizes before and after: not made. In `pypsa-gui/backend`, once on master and once on the head, each with `PYTHONPATH=<that checkout>`: `python smoke/template_numbers.py collect --out <dir> --jobs 2`, then `python smoke/template_numbers.py compare <before> <after>`. Open in the code: #3635's row for the longer outage (`Island-fuel-ride`) counts the site's sum and has no row per case or bus of the site. Open, no ask: three lines of test the second pass named (comment 8251566411).
2. #3296: answer the renewals; UX asks that the two notes in the cuts section never say the same reason, which I did not check on a live page. Then premerge and "ready for batch".
3. #3680: measure `eh_microgrid` and `eh_microgrid_staged` before and after (command in the PR text). A site whose only grid former is one battery fails E3 in most hours once that battery trips; a flip on a shipped template goes to the planning lead (session_01G7qCuivkC63sLKhvoffYqe) before a review is asked. Then run `scripts/coord/prepush.sh`, take it out of draft, set `lands-in-batch`, ask GK GridSpine, GK A2, second pass and UX. `EVENT_RULE` is raised here and touched by #3296/#3439: the one that lands second takes the next number. It reports its result to session_01G7qCuivkC63sLKhvoffYqe.
4. #3269: nothing unless the merge lead or a reviewer asks. GK GridSpine keeps the join with #3606 in view (cable gap rows carry no `demand_limit_only`).

## Figures

- #3269, nine templates at fae7f4f7 against #3560's head 072d2cda: 5,573,659 values, 501 different, 0 not compared. Only `eh_ipp_hybrid` changes a result row (reactive limit "pass" to "not checked: generating plant"; grid checks "5 of 5 pass" to "4 of 4 pass, 1 not judged"; reference power named "peak export"; the two distances to the constant limit gone; compensation rows say the limit of demand sites does not apply). The other eight gain fields only. In the PR text and comment 8252570890.
- #3408: no template sizes measured.
- #3680: `pytest tests/gridspine -n 2` on the commit before the last: 11,661 passed, 6 failed; four repaired in the last commit (their three files pass, 99 tests), two are packaging tests that fail in a side checkout only. One study hour on the two-source test campus: 1.46 and 1.59 s before, 1.63 and 1.69 s after, on a busy machine.

## Findings not in a PR text

- `frequency._event_run` rebuilds an event without the study's trip floor, so a rebuilt run goes on past a UPS window where the study stopped. Older than #3680; one test there says so.
- The container restarts when the session is idle. Detached jobs die with it; tracked background jobs keep it up, with a cap of two hours. A template takes 15 to 85 minutes on 4 cores.

## Files only the taker should change

The five branches above.
