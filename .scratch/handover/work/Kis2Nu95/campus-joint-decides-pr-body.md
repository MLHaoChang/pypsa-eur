Closes # (if applicable).

## Changes proposed in this Pull Request

The campus's joint optimisation now finishes when the library has nothing for a need, and the two searches no longer buy a purchase that does not help (findings E8-21, E8-22 and E8-27). It builds on #3216.

**The faults**
- **E8-21:** capacitor and reactor steps were judged only with the inverters at their limit. A step that fits with the inverters backed off was passed over, so a compliant campus could fail at the grid connection.
- **E8-22:** a need without a purchase that passes kept the last candidate tried, so something was bought in vain, and checks that failed at the end were not all listed.
- **E8-27:** one need without a product in the library stopped the whole joint optimisation with an error.

**Now**
- Each number of steps is judged over the whole range of the inverters, from their limit back to zero. The fewest steps inside the band win.
- A need nothing helps goes back to the cheapest candidate that came closest without causing another failure, often "none". Every check that fails at the end is listed on its need.
- An open need keeps what the site has. The others are optimised together, and the design is marked as not complete, with each open need and its reason. A failing check is matched to an open need by asset and check, so a failure it causes elsewhere still rejects the purchase.
- Equipment already on site counts as kept when its own check passes at the end, for example a transformer that a new capacitor bank relieves.
- A stopped search shows its design only when it was checked at every hour with nothing failing or not judged, and is not dearer than the least-cost choice. It reads "stopped early, not proven cheapest".
- Costs are compared only between designs that leave the same needs open. An open need has no limit in the joint search, so a cheaper design that misses that need's own check by more than the least-cost choice does not win. It counts by more than 0.1 % of a rating, or of the fault current or its peak for switchgear, and by the checks' own tolerances for voltage and reactive power. A search that ends on such a design falls back to the least-cost choice, although a dearer design that is not worse may exist.
- A campus study whose bank or reactor steps were chosen by the old rule reads out of date.
- A grid voltage outside its band counts against the least-cost choice also when its reactive need is open.

**The nine templates, before and after.** Before is #3216 at ad494dc3 (the merged base). The purchase need by need, its checks, dispatch and grid connection figures are identical on all nine. The joint optimisation:

| Template | Before (EUR/a) | Now (EUR/a) | Run time before → now, choice need by need included |
|---|---|---|---|
| microgrid | 45,065 | 45,065 | 50 → 54 s |
| microgrid, staged | 59,673 | 59,673 | 154 → 147 s |
| hydrogen hub | 510,675 | 510,675 | 73 → 70 s |
| hydrogen hub, staged | 585,406 | 585,406 | 223 → 219 s |
| ammonia, staged | 510,675 | 510,675 | 153 → 153 s |
| data centre | 492,993 | 492,993 | 385 → 379 s |
| data centre, staged | 523,536 | 523,536 | 909 → 944 s |
| concentrator, staged | error: no transformer for GRID_IMPORT | 94,842, not complete: that transformer | 124 s |
| wind and solar plant | error: no cable for GRID_IMPORT | 199,282, not complete: that cable (loaded to 166 %) | 2,277 s |

So no hour outside the band has a changed figure, and no purchase changes. On all nine the joint search ended by itself and confirmed the choice need by need. Several runs shared the machine, so the times are rough.

**Interface.** The joint result's `summary` has new fields: `finished`, `complete`, `unmet`, `comparable`. `c8_feasible` keeps its name and has no reader besides the result itself. Results from before have none of the new fields and read as they did.

**Existing tests changed, each because the behaviour changes on purpose**
- `test_campus_invest.py`: one capacitor unit is enough where three were bought.
- `test_campus_taps.py`: the STATCOM that did not help is no longer bought.
- `test_campus_milp.py`: the bays case has one label more, "none".
- `test_campus_run_pin.py`: two hashes of the cabled hub; only the text changes (a reason and a history row).

**Fault check.** A last round of 16 deliberate faults on the open needs, the stopped search and the step rule: all caught. Before that, of 25 deliberate faults in the changed lines the tests catch 23. One of the other two only makes the search slower. The other prefers more steps when two counts miss the band by exactly the same amount, which no test covers.

**Limits**
- A need for which the library has candidates that are all too weak is held only after a search found nothing.
- "Stopped early, not proven cheapest" and the open needs are on the page, in the stored result and in the chat's result. The report, workbook and investment case do not carry them yet. That comes with whichever lands later of this PR and `claude/cap-reserve-preliminary-cost`, which marks the cost there as preliminary.
- The joint optimisation still has to be started by hand. Running it by default, and the wording of E8-23 and E8-24, follow in the next PR.

**Pictures** of the page, the first with the concentrator's real result, the second with made-up figures: `.scratch/campus-joint-decides/shots/`.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

**If applicable:**
- [ ] Changes in configuration options are reflected in `scripts/lib/validation`.
- [ ] For new data sources or versions, [these instructions](https://pypsa-eur.readthedocs.io/en/latest/data_sources.html) have been followed.
- [ ] New rules are documented in the appropriate `doc/*.md` files.

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
