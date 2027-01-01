Part of task 25 (one plan), owner decision DC-LOSSES-1: the template values. Stacked on the finance slice (#3692) and the lock (#3661); read the last commit until both are on master.

## Changes proposed in this Pull Request

The data centre that grows in stages now counts the losses of its grid connection (efficiency 0.995) and its site transformer (0.99). Both values are those of the one-stage template, marked "assumed" there. Until now the staged template was set to 1.0, because the investment case refused a connection with losses.

| | Before | After |
|---|---|---|
| Study cost, 2027 to 2035 | 470,630,806 | 476,755,013 (+1.3 %) |
| Plain solve, total cost | 630,881,504 | 639,010,340 (+1.3 %) |
| Plain solve, CO2 (t) | 1,441,206 | 1,460,068 (+1.3 %) |
| NPV before tax, against the site as it stands today (shipped setting) | −7,058,276 | −7,058,276 |
| New gensets 2027 / 2030 / 2035 (MW) | 3.33 / 0.75 / 17.04 | same |
| New batteries | none | none |
| Highest import 2027 / 2030 / 2035 (MW, connection 55) | 15.0 / 33.0 / 49.8 | 15.0 / 33.4 / 50.5 |
| Lost per year (MWh) | 0 | 1,717 / 3,494 / 5,248 |
| Hours without supply, verdict | 18.1 / 18.1 / 18.3, fail | same |

- The NPV stays the same because the comparison site buys the same losses.
- The comparison "without the owner's assets" (not the shipped setting; NPV 161,593,369 before) is now refused with a reason: the transformer belongs to the owner and loses energy.
- The owner agreed to these figures and to that refusal on 31 December.
- No figure of the other eight templates moves (all three locks written anew; only this template's lines differ).
- A project made from the template before keeps its values.

### Checks

- Tests first: the two changed template tests failed on the old values.
- `scripts/coord/prepush.sh claude/dc-losses-finance` passes.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude Code.)

Session: session_01G7qCumsBwwr3v9eR6JHCau

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumsBwwr3v9eR6JHCau
