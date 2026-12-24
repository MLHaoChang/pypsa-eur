Stacked on #3313 (goal page, 99ab02338e898c3ab5c1f6bbe9e7d3aa9625f146) and #3322 (products and proposed goals, fb3fa1ddb952ad0844f6e997d9461ae80708029e). **Merge those first**; until then the diff against master shows their commits too. This PR's own part: `git diff 6cf73a5ff4d9f81289c41f8dc610fc86fc216af5..d6dc2c1ecce3e198388c8ae7c3ad96d20a001e56`; it repeats the one label #3313 has since corrected.

## Changes proposed in this Pull Request

The goal page now offers what the site's own network delivers. Until now it knew one subject only, all load. **The page is still in no menu, so users see no change yet**; that is why there is no release note.

![Goal page of a staged hydrogen plant](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/d6dc2c1ecce3e198388c8ae7c3ad96d20a001e56/.scratch/integrated-design/shots-goal/goal-light-guided-eh_h2_hub_staged-reliability.small.png)

- **Products and contracts** come from `site_facts`, with the contract of each period: "87,600 MWh a year in 2027, 157,680 in 2030 and 219,000 in 2035". If the project lets a load grow by a factor, the contract grows with it (`load_scale_factors`, as the solve does; condition of GK A2 on #3322).
- **A product that cannot have a goal is named with the reason**, for example "its amount is not set yet for the years of this project" (second condition of GK A2).
- **So is a proposed goal that is left out**, for example the export goal where the network does not show which side is the grid (condition 6 of issue 03).
- **The user's own value wins.** A proposed goal on the critical load that is stricter than the user's own on all load, by the same index, does not count and is not ticked. The page says why. A value the user confirmed is their own.
- **New stored mark `chosen`:** the user ticked that stricter goal themselves, so it counts. Without it nobody could tell the app's tick from the user's in a saved goal.
- **No page while the network cannot be read.** A project that is not open, or is being changed, answers 409 with the reason. A page without the products would call the goals on them gone.
- **The site type is named** beside a value it decides.

![A stricter proposal is not ticked](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/d6dc2c1ecce3e198388c8ae7c3ad96d20a001e56/.scratch/integrated-design/shots-goal/goal-light-guided-stricter-reliability.small.png)

![A product that cannot have a goal yet](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/d6dc2c1ecce3e198388c8ae7c3ad96d20a001e56/.scratch/integrated-design/shots-goal/goal-light-guided-no_product-reliability.small.png)

### Please check

- **Planning lead:** the rule "a stricter goal we ticked never stands beside the user's own value", in `goal.beside_own`. It compares one index with itself: hours with hours, not hours with energy. A user's value typed equal to the template's stays the template's until it is confirmed.
- **UX:** the new sentences: `STRICTER`, the reasons in `site_facts._products`, and "“Hydrogen” cannot have a goal: …".
- **GK app, Security:** the 409 of the two routes, and the new stored key `chosen` in `goal.validate`.

### Not in this PR

- The page stays hidden until a design can be run (PR 6).
- An ordinary edit from the app that runs in the very moment of the read can give an error, as on the other result pages (`ctx_read` guards the assistant's writes only). "Read it again" is beside it.
- Heat has no goal: nothing states yet which load is heat.

### Checks

Run locally on d6dc2c1ecce3e198388c8ae7c3ad96d20a001e56 (the PR lands through a batch, whose full run is its CI):

- `scripts/coord/prepush.sh`: PASS, 0 skipped. The mapped backend tests of the whole stack and the random-order run were cut off at 600 s without a failure.
- Every backend test file that this PR's own change affects: 13 of 13 pass, and so do the viewer, lock and template name guards.
- `tsc` is clean, the page's vitest file (53) and the copy guard pass, and so do both audits.
- Mutation run on the changed lines: 133 planted errors, 124 caught. Of the 9 left, one is caught by the page's tests, three have a test now (a product without a usable name), one was in code that is gone, and four make no difference (each goal is in the list once; an amount of exactly 1,000).
- My own two-part review (standards, spec) found eight points, all fixed. The two that mattered: a stricter tick survived when the value for all load was changed outside the page, and a tick of the user could get lost. A test now compares the page with `goal.read` in 96 combinations.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [ ] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly. (None: the page is not reachable yet.)
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude.)

Session: session_01G7qCunx2hNyejGpc4bR1LY

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunx2hNyejGpc4bR1LY
