## Changes proposed in this Pull Request

E4-12. An asset with an outage rate and no repair time was simulated with outages of one hour each. A battery bridges those, so the result was too good. Repair times under one hour were treated differently in each place that read them. **Now a missing repair time stops the simulation and names the asset, and a short one counts as entered.**

Review this change with `git diff bea8550df8...HEAD` (@@STAT@@).

**What changes**
- **No repair time above 0 h:** the simulation, the sizing loops and the energy hub study refuse, name the assets and say what to enter. An import link was taken as never failing before. A common outage of a link and its grid was left out. Both refuse now.
- **What needs no repair time still runs:** a rate of 0, a repair time from the library or an assumed range, a link the study leaves out, and the capacity table (COPT), which draws no outages.
- **A repair shorter than the time step:** the asset fails as often as entered, and each outage lasts one step. Fewer outages were drawn before, which hid interruptions. Now the hours come out slightly too long instead, and the result names the asset.
- **The reliability diagram** reads a repair time under one hour as entered. It was raised to one hour.
- **Older studies** of a project with a missing or short repair time read out of date, with the reason.

**Measured**

| | Before | Now |
|---|---|---|
| Three 10 MW units at 5 % and a battery, no repair time entered | 1.1 h/yr | refused. With the 50 h it should have had: 56 h/yr |
| Data centre, interruptions of the public supply | 0.066 a year | 0.135 a year |
| Data centre, mean time between failures of the whole site | 10,835 h | 10,729 h |
| The same, staged (2027 / 2030 / 2035) | 15,861 / 15,438 / 10,835 h | 15,861 / 15,428 / 10,729 h |

The public supply has a repair time of 0.5 h in both data centre templates. Its availability, and the site's, stay the same. Nothing changes in the diagrams of the other templates. Two have none: the staged hydrogen hub (several source buses) and the IPP hybrid (no critical bus).

All nine templates, solved and studied as the app does it (`tests/template_figures.py study`, 400 draws, seed 1), on master 919ebc2c3f and on the join with it: every figure is the same. The two data centres get the note that names the public supply. The IPP hybrid has no hours in its study, before or after.

**For the reviewers**
- **New since the last OKs, please read this part.** #3277, #3368 and the changes beside them brought code that took an outage share as entered. Where a repair is shorter than a time step, the simulation draws more time out than that. So a rare outage could have looked rarer than it is. These places now use the share that is drawn:
  - `mc.py`: the start of the counted hours when a run-up comes before them.
  - `rare_outages.py`: the time a rare outage lasts, links that are out together, and `serving_chance` (#3368), the chance of an outage in the hours in which a unit reaches a load.
  - `joint_outages.py`: outages that rarely come together.
- **Plants of several units** (`plant_chain.py`): figures that draw no outages keep the entered share and need no repair time (`table_law`). The simulation draws as often as entered and refuses a missing repair time.
- Two older tests changed with the join. Their hand-written study records now carry the mark that every real record has, because the template's public supply has a short repair. `test_adequacy_pocket_send_back.py` moves from 52.30 to 52.43 h: its draws cover 38 years and now hold 6 one-hour outages of the public supply, where 5.6 are expected. They held 1 before.
- **The capacity table and an import link:** the table takes a *unit* without a repair time and gives its row "no outage data", as before. An import *link* with a rate and no repair time is refused there too, because the site's boundary is read by the same code as the study's. Before, it counted as never failing.
- `test_adequacy_grid_connection.py` came with master and expected that a common outage without a repair time is left out. It now expects the refusal.

**Checks**
@@CHECKS@@
- **Mutants** (`scripts/coord/mutants.py`, run before the merge): six gaps closed with tests. Left over, none of which changes a result:
  - `mc.py`: a repair time equal to the step gives the same chain in both forms; a draw exactly equal to its limit.
  - `eh_stages.py`: `src != missing` (the rate is blank then) and `cap_max <= 0` (a positive capacity is refused further down).
  - `study_rules.py`: the empty table yields nothing either way.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude Code.)

**If applicable:**
- [ ] Changes in configuration options are reflected in `scripts/lib/validation`.
- [ ] For new data sources or versions, [these instructions](https://pypsa-eur.readthedocs.io/en/latest/data_sources.html) have been followed.
- [ ] New rules are documented in the appropriate `doc/*.md` files.




