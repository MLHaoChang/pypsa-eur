## Changes proposed in this Pull Request

A reliability study on assumed failure data simulates up to **256,000 years for the good and for the bad case**, as many as a study with the user's own data. It used to stop at 64,000. Builds on #3385 (failed starts) and #3416 (real starts), and lands after both.

**Why.** With failed starts, 64,000 years are too few to rule out that several generators fail together. So the good case of both microgrids stayed open, and the study could no longer name what decides. With more years it reaches the goal again, and the result names the hospital feeder.

**How.** Nothing changes in how a study stops: it adds years in steps and ends as soon as the goal is decided. Only the cap moves (`range_certificate.CASE_DRAWS`).

- **Said before the start:** where the site has assumed failure data and generators that have to start, the Run block and the Expert readiness say that the check can take several minutes, and about an hour for a plan in stages.
- **Searches keep 64,000 years a plan** (`LOOP_DRAWS`), since they check many plans. Where one ends undecided, it names its own limit and says that a study of the same plan simulates up to 256,000 years and can or may decide it.
- The cases that only say which unit decides keep their 4,000 years.

### The templates, before and after

Goal 3 h/yr, seed 0, over the app's own path, with other work on the machine. "Before" is #3385.

| Template | Good case, h/yr, before → after | Bad case | Verdict, before and after | What decides, after | Time, before → after |
| --- | --- | --- | --- | --- | --- |
| Microgrid | 1.97 (to 3.65) → 1.99 (to 2.31) | 17.9 | not decided | hospital feeder | 38 s → 287 s |
| Microgrid, staged | 1.96 (to 5.21) → 1.95 (to 2.02) | 10.0 (2035) | not decided | hospital feeder | 146 s → 51 min |
| Data centre | 18.1 | 101 | not met | | 47 s → 75 s |
| Data centre, staged | 18.1 | 111 (2035) | not met | | 119 s → 246 s |
| Generic site | 5.08 | 38.8 (2027) | not met | | 541 s → 879 s |
| Longest study known: staged data centre on a weak grid, default assumptions | at least 15.0 (2035) | 163 (2035) | not met | | 16 min → 16 min |

- No verdict and no bad case moves. In both microgrids the reason changes from "what the draws hardly show" to the hospital feeder.
- The data centres and the generic site stop early, as before: their goal is missed in both cases. Their longer times come from other work on the machine and from the master this branch holds.
- No new engine revision: a stored study stays true for the years it simulated (agreed with the engine gatekeeper).

## Tests

- The preview says it with assumed data and generators that have to start, also where the plan still sizes them, and nowhere else.
- A search says what a study adds, in the loop's own verdict, the run gate and the run record; not where more draws would not decide it.
- The tests of the caps follow the new figure.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCuivkC63sLKhvoffYqe

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuivkC63sLKhvoffYqe
