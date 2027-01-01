# The island check of a full year can run out of time where it once had a verdict

Status: needs-triage

The check of the plan as built (`_mg_island` in `services/run_actions.py`) has 60 s (`MG_TIME_LIMIT_S`) for its rows and its solve together. The runner that starts it holds its place for 90 s, so the limit can't simply go up.

Since the critical loads are served over the site's own network (E1-60), the rows of a site on several buses take longer. A small test site (three buses, a ring of three lines, 8,760 hours) with line losses on and a critical load that is different in every hour needs about 140 s for the check. Before, it took about 44 s and had a verdict. Now the check says that it reached its time limit and gives none. It never gives a wrong one.

**Possible fix:** the runner renews its lease while a check is running, and the limit goes up. The owner accepts long runs for accuracy.

**To check first:** what else waits for the runner while a check holds it, and whether a stop from the user still ends the check.
