Integrated design, issue 32, slice 1. No linked GitHub issue.

> Stacked on #3111 and #3119, which are both open. Until they are merged, the diff also shows their changes. **This PR's own files:** `services/year_basis.py`, `services/integrated_design/contracts.py` (`TimeBasis`, `_check_validated`), `services/adequacy/eh_study.py` (`repair_note`), `services/reports/evidence.py`, their tests, one release note.

## Changes proposed in this Pull Request

**A year made of copied weeks can no longer be called "Validated".** Before, 8,760 hours that are one week copied 52 times counted as a full year.

- `services/year_basis.py` compares the weeks of every input series and says what the model's hours stand for. It uses the numbers only: no flag, no template name.
- `TimeBasis` has a new required field `repeated_series`, and `SCHEMA_VERSION` goes to 2. A result that names a copied series is refused the word.
- The reliability certificate says when the longest repair is longer than the hours modelled at a time, and what that does to the figures. It is a note, not a refusal.

Nothing calls the reader in the app yet: the final run (issue 11) and the choice on screen (slice 4) will.

**Rules** (limits from GK A2's plan review):

| Series | Counts as copied when |
|---|---|
| Weather, market prices | fewer than 50 of 52 weeks differ, or one week was scaled over the year |
| Loads | fewer than 12 weeks differ |
| Any | a run of another length, such as 1,030 h, comes back in copies |

Named, but not refused:
- shipments at the interval the store states;
- on a full year, rates, limits and planned outages, known by at most 12 levels, each held for about 4 hours or more on average;
- loads with one weekly shape whose level changes.

A part of the year stands for all of it only if nothing changes and nothing has a date in it: maintenance windows, seasonal tariff items, the start date or hourly limit of the grid connection.

**The nine templates**

| Template | Hours read | Result |
|---|---|---|
| Data centre, microgrid, hydrogen (single and staged), ammonia | 168 | part of the year, scaled |
| Concentrator | 1,030 | part of the year, scaled |
| Hybrid plant | 8,760 | full year, no copies |

No size, cost or reliability figure changes. The certificate gains the note where a repair outlasts the modelled hours; a record without such a repair keeps the keys it had.

**For the reviewer to confirm**
1. Rates, limits and planned outages are recognised by their few, held levels, not by a statement of the user.
2. One week of wind or price scaled over the year is refused; a load like that passes with a note.
3. On a part of the year, an hourly limit blocks the word, since it may have a season.

**Not in this PR**
- `year_snapshots` moves in slice 2, with its first user.
- The test that one changed hour marks a result out of date comes with slice 2.
- The notes on schedules and single-shape loads are on the reader, not in the stored record.
- Noise of more than 0.1 % of the peak on copied weeks hides them.

**Tests:** `test_year_basis.py`, plus cases in the contracts, certificate and front-stage tests. `test_a_study_without_front_is_masters` now checks the new note's exact text and compares the rest with master as before. The 106 related test files passed before the last merge of master and #3119 and the last test additions; CI covers the current head.

**Mutants:** `contracts.py` 3 of 3 killed. @@MUT@@

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked.

This description and the code are AI-generated.

Session: session_01G7qCukHGVUFSaoJMnTKovM

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukHGVUFSaoJMnTKovM
