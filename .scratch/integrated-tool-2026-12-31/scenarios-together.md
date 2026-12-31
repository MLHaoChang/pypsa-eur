# Many scenarios: quick to make, calculated together, compared (owner, 31 December 2026)

Owner: "around the project we can create quick scenarios and have a scenario tree that allow comparison of results between multiple scenarios? How feasible is it that we run all scenarios together? I.e. we parametrize once all scenarios and run all together?"

Read on master 20b89ef806. Paths are under `pypsa-gui/backend/`. Tasks 104 to 112 build on this; tasks 37 and 43 keep what they already own (storing differences, the tree's page, the compare page).

## Short answer

Yes. The parts exist, but each has a narrow limit: three scenarios, one kind of site, four values, one calculation at a time, two results compared. Nothing found makes N scenarios of any template impossible. "Set up once, calculate all" needs: a table of what differs, a runner that starts as many as the machine holds, and a comparison that reads every result. A different thing is solving all futures as **one** model with one common first investment (last section): possible with the installed PyPSA, but it answers another question.

## 1. What is there, and what limits it

| Part | Where | Limit today |
|---|---|---|
| Scenario as a child project | `models/schemas.py:1208` (`parent_project`) | a full copy; a change of the parent doesn't reach it (task 37 changes that) |
| Scenario bundle | `services/study_chain/bundle.py:66` | exactly three (`FORK_COUNT = 3`, checked at `:441`) |
| | `services/study_chain/bundle.py:73` | four values only: stress member, load growth, fuel price, availability goal |
| | `services/study_chain/bundle.py:4` | the data centre's study chain only |
| | `services/study_chain/bundle_run.py:880` to `:899` | one after the other: the next is queued when the one before ends |
| Comparison | `routers/compare.py:65` | the open project against one other |
| Queue of projects | `services/solve_queue.py:78` | one at a time (`PYPSA_GUI_MAX_CONCURRENT_SOLVES`, default 1), for all users of the server |
| Sensitivity of the investment case | `services/ic_sensitivity.py`, `solve_queue.py:164` | one step after the other, money only |
| Stress bundle | `services/adequacy/stress_bundle.py` | three weather and price members of one site |

## 2. Several side by side: what is safe today

- **Built for it:** every queued job has its own network, lock and run state (`solve_queue.py:9` to `:45`); a test proves that two jobs share neither (`tests/test_solve_queue_concurrency.py:88`). Reading and writing result files goes through one lock for the whole process, so files can't be mixed.
- **Not proven:** that two real solves at once give the same figures as one after the other. The performance review lists "more than one solve at a time" as not measured (`.scratch/performance-2026-12-22/README.md:176`).
- **One process, threads:** all jobs run as threads of the app's process. The solver keeps one set of threads per process (`services/adequacy/product_workers.py:7`; that is why the product simulation and `solver/process_uc.py` use separate processes). Building a model is Python work, so threads wait for each other there, and the pages get slow for everyone: 18 to 23 requests a second while one project solves, against 110 to 140 (`README.md:127` on). A solve that runs out of memory takes the whole app with it.
- **No memory guard:** nothing reads free memory before a run starts (no such call in `services/` or `routers/`). The number is the fixed setting.
- **Not covered by the queue at all:** the plan of the open project, the reliability study and every loop start their own thread on the open project (`routers/simulation.py:1836`, `adequacy/eh_study_runner.py:790`, `adequacy/coupling_loop_runner.py:965`, `adequacy/margin_loop_runner.py:1171`, `adequacy/mc_loop_runner.py:560`). They aren't counted by the setting and can't run for a project that isn't open. The integrated design has a lane of its own, one at a time (`solve_queue.py:361`, `:1141`). Load flow after the plan runs inside the plan's job; outage counts with several cores already use processes.
- **Two app processes:** wrong data and double jobs, measured (`README.md:127` on). So "more processes" must mean worker processes started by the one app, never a second app.

**What decides how many:** free memory divided by the memory one run needs; cores minus one for the app, divided by the solver's threads per run; at most the number of scenarios. Measured for one small site: the app's peak grows from 656 MB (24 hours) to 1,647 MB (8,760 hours), so about 1 GB for a full-year run and under 0.1 GB for a week (`README.md:127`). A large site in stages with N-1 is **not measured**; estimated 4 to 8 GB a run on the full year. Task 104 measures it with task 85's runs.

**Measured on 31 December for a large case** (staged mining site, full year, start and stop checks on 3 helpers): count 3 GB plus 0.5 GB per helper, so 4.1 GB with three; without helpers 2.6 GB. The run was stopped at 100 minutes, so a later peak is not ruled out. Two such runs with their own helpers need about 8 GB: share the helpers between runs.

| Memory | Full year, small site (1 GB, measured) | Full year, large site in stages (6 GB, estimated) | Sample weeks |
|---|---|---|---|
| 16 GB | 12 | 2 | cores decide |
| 32 GB | 28 | 4 | cores decide |
| 64 GB | 60 | 10 | cores decide |

With 4 GB kept for the app and the system. Cores cap all of these: with one solver thread a run, 8 cores carry 7 at once, 16 cores 15. More at once than cores makes all of them slower.

## 3. What scenarios can share without changing a figure

| Shared | Safe | How |
|---|---|---|
| Input data (series, weather, library values, the template's ledger) | yes | a scenario stores only what differs (task 37); the bundle's forks already read the base's ledger (`bundle.py:10`) |
| A result that the change can't reach | yes | every stage of the chain has a fingerprint of its inputs (`integrated_design/store.py:118`, `services/run_separability.py`); a scenario whose fingerprint for a stage equals the base's takes that stage's record instead of calculating it. Example: a fuel price changes the plan, but not the short-circuit check of unchanged equipment |
| The check before the run | yes | the checks that don't read a changed value run once |
| The built model, with only prices or limits swapped | later | saves the build time; a second path into the solver, so only if task 104 shows that building is the larger part |
| The first solution as the start of the next | **no, not by default** | where several plans cost the same, a different start gives a different one of them: sizes can differ in the last digits, or more. The review saw this for a smaller change (`README.md:167`). Allowed only as a marked speed option that the owner switches on after a before-and-after table |

## 4. All scenarios as one model (an option of its own)

Installed: PyPSA 1.1.2 with linopy 0.8.0 (`pixi.lock`). Since 1.0 PyPSA has two-stage planning under uncertainty: `n.set_scenarios(...)` with a weight per scenario; sizes are decided once for all scenarios, running is decided per scenario; 1.1 adds a preference against bad outcomes (CVaR). This is from PyPSA's release notes; it was not run for this note (task 112 does). The app doesn't use it; three places refuse such a network (`commercial/lp_bindings.py:1910`, `:2111`, `site_facts.py:276`).

- **Answers:** "which one design is best if I don't know which future comes?" It gives **one** design and its cost in every future. Running scenarios together gives one design **per** scenario and compares them. Both are useful; they aren't the same.
- **Size:** the model has the hours of all scenarios, so memory and time grow at least with their number: five futures on a full year are about five full-year models in one solve, and can't be spread over cores the way separate runs can.
- **Worth it:** two to five futures that differ in prices, load or weather; sample weeks or a small site; a user who must build once.
- **To check before it is offered:** whether it combines with several years (stages), with the app's own rules (reserve, island, limits) and with whole units. Task 112 is that check, with a prototype; no page before it.

## Decided on 31 December 2026 (coordinator; the owner may change it)
- Runs go into worker processes, so a crash stops one scenario only.
- A run never starts from another scenario's solution, because that can move figures.
- One model for all futures: prototype first (task 112), then the owner decides.
- When other users wait, one slot stays free for them.
