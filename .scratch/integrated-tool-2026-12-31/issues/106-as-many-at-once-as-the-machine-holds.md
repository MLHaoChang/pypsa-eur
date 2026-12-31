# As many at once as the machine holds, the rest waits

Status: ready-for-agent
Blocked by: PR 1: -. PR 2: 104; the 8 open PRs in `services/solve_queue.py` (#3231 #3243 #3276 #3335 #3392 #3401 and two more). PR 3: 29, 30
Size: 3 PRs: about 400 (new file), 700, 700
Can start before the new pages: PR 1 yes, now; no page

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios together**. Led by: planning lead. Reviewed by: GK app, GK A2, SP18, Security (PR 2: worker processes).

## What

One runner for every kind of calculation: the existing queue (`services/solve_queue.py`). No second queue.

**PR 1, new `services/run_slots.py`:** how many may run now. Free memory (read from the system) less a reserve, divided by what one run needs: the measured peak of this project's last run, else task 104's figure for its template and hours; cores less one, divided by the solver's threads per run; never more than the administrator's upper limit (`PYPSA_GUI_MAX_CONCURRENT_SOLVES` becomes that limit). It answers with a number and the reason in words ("3 at once: 11 GB free, about 3 GB each"). Pure function with the readings passed in, so it is tested without a machine.

**PR 2, the queue uses it:** a waiting job starts when `run_slots` says there is room; asked again when a job ends. A job that works on a private copy of a saved project runs in a worker process of its own, started by the app (as `solver/process_uc.py` and `adequacy/product_workers.py` do): the solver's threads are its own, the pages stay fast, and a run that dies or runs out of memory ends alone, with "stopped: out of memory" as its cause, while the others go on. Progress, log and stop per job as today. If the machine has room for one only, everything is as today.

**PR 3, what the queue doesn't carry today:** the reliability study and the loops run only as a thread on the open project (`adequacy/eh_study_runner.py:790`, `coupling_loop_runner.py:965`, `margin_loop_runner.py:1171`, `mc_loop_runner.py:560`). They get a job kind on a private copy, like the integrated design has (`solve_queue.py:183`), and the integrated design's single lane joins the count. After this, the whole chain of a scenario is one job that can run beside others.

## Done when

- Task 104's test passes with worker processes: same figures as one after the other.
- Ten scenarios on a machine with room for three: three run, seven wait with their place in the line; one is killed from outside, nine finish.
- Free memory falls while runs are under way (another program): no new run starts, none is stopped.
- Other users' jobs keep their turn: no project takes every slot (one slot stays for other projects when someone waits).

## Tests

`run_slots` with given readings, including no reading at all (then one at a time); the kill test; mutant: ignore the reserve.

## Not in it

A second machine or a second app process (wrong data today, see the facts).

- [ ] The campus study opens its own helpers (`gridspine/static/parallel.py`, up to 4 by default): they must be counted too. A run that starts alone keeps all helpers, so on 4 cores a second one waits; giving the first fewer is a later choice.
