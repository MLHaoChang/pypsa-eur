# Claude's weekly limit: who does what from 4 January 2027, 17:00Z (USAGE-PLAN-1)

The owner asked for the split on 1 January and left the details to the coordinator.

**Measured.** With the double allowance, one percent of the week was about 55 to 70 USD of API-equivalent cost. Without it: about 30, so the whole week is about 3,000 and a day about 430. Days before: 1,128 to 2,752.

| Share of the week | For | Sessions |
|---|---|---|
| 45 % | Reviews: engines and grid, app and pages, security and second pass | 3 |
| 15 % | Merging | 1 |
| 15 % | Coordination | 1 |
| 15 % | One builder: joins and repairs in the calculation engines | 1 |
| 10 % | Kept back for faults and the last day | - |

**Codex builds** everything else, also corrections, joins of its own pull requests and tests.

**Rules**
1. No more than 14 % a day. Read once a day, and again at 50, 75 and 90 %.
2. Over the line: first the Claude builder rests, then reviews of work that nothing waits for. Merging goes on. At 97 %, STOP-97.
3. A review costs about the same for a small change as for a large one: packages that belong together come as one pull request, up to the size limit.
4. What is finished goes before what is new: a team with six pull requests that aren't approved yet corrects and joins those first.
5. Reviews in this order: live faults, what others wait for, the integrated design, the rest.
