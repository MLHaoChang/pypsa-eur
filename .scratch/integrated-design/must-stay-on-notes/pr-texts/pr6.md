## Changes proposed in this Pull Request

Engine check findings **E4-36** and **E4-34**. Follows the PR of E4-35.

**E4-36: batteries behind a Link.** The reliability simulation charged a battery with everything the hub had left, whatever its Link carries. E4-29 therefore gave such a site "not checked". Now the simulation holds the part of the hub behind the Link apart:
- The Link carries the load behind it first. What it has left charges the battery, less the Link's losses.
- The battery gives back to the hub no more than the Link takes in that direction.
- A Link that is out carries nothing, in both directions: one outage and one size per Link.
- The hub's surplus goes to all stores by what they still have room for, so neither names nor order decide.
- Where the simulation cannot do this (a Link behind a Link, a part the hub is connected through, Links that can fail together), the study still says "not checked", gives no pass and names both powers.

**E4-34: losses on the way in.** What the feeder of a must-stay-on bus loses now has to come from the hub. Until now the hub supplied the load alone.

**By hand** (each a test; 10 MW for 8 h a night, a 10 MW battery behind a 1 MW Link):

| Case | MWh short per day |
|---|---|
| The hub has nothing to spare at night: 16 of 80 MWh arrive | 64 |
| The hub has power to spare at night as well: 24 MWh arrive | 56 |
| The load stands in the hub: the battery gives back 1 MW | 72 |
| The Link loses 20 % | 68.6 |
| A Link of 20 MW | 0 |

All were "not checked" before.

**The nine templates:** E4-36 changes none. E4-34 changes one figure: the data centre lacks 1,703.4 MWh/yr instead of 1,697.3, because its transformer delivers 99 %. All verdicts and hours stay the same. @@AGAIN_ON_MASTER_WITH_3116@@

**Limits**
- The losses on the way in are worked out as if all feeders were in service.
- Batteries behind Links with losses charge after those without.
- Only hubs with a must-stay-on bus are looked at this way; without one the hub is one bus, as documented.

**Studies made before** with must-stay-on feeders read as out of date.

**Tests:** `test_adequacy_slow_charging.py` is new; one test renames and reorders buses, Links, units and stores and expects the same figures. @@TESTS@@

**Mutants:** the changed lines of `hub_parts.py`, `mc.py`, `critical_feeders.py` and `engine_revision.py`. Those that showed a gap got a test (Links that can fail together, a Link without outage data). What is left are ties and shortcuts: conditions that skip a part which the next check refuses anyway.

## Checklist

- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`.
- [ ] The description is human-written and any AI-generated content is marked. (This text is AI-generated.)

Session: session_01G7qCukHGVUFSaoJMnTKovM

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukHGVUFSaoJMnTKovM
