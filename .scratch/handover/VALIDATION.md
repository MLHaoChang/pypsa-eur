<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# How to prove that a change is right

For a tool that starts on a fresh Linux machine with only a clone. Checked on master `20b89ef8`, 31 December 2026.
**Tried** = run that day with this result, on a 4-core, 15 GB container. **Not tried** = read from the code or from CI.
All commands start at the repository root unless a `cd` is shown. Set `R=$PWD` first.

## 1. Environment

### Way A: pixi, what CI uses (not tried here; CI does it on every run)

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_VERSION=v0.68.1 bash     # exactly this version
pixi install --frozen -e default -e test                              # never without --frozen
cd pypsa-gui/frontend && pixi run -- npm ci --no-audit --no-fund
```

`pixi.lock` is never changed by hand. When `pixi.toml` changes, the workflow `lock-branch.yaml` makes the lock (steward skill, step 3). On ordinary machines a full environment needs several GB of disk.

### Way B: small virtual environment, enough for nearly all work

The recipe is `.claude/hooks/session-start.sh` (it only runs in Claude's cloud, so repeat it by hand):

```bash
python3.12 -m venv ~/.venv-pypsa-gui        # 3.12 is needed, 3.11 cannot import the backend
~/.venv-pypsa-gui/bin/pip install "pypsa==1.1.2" "linopy==0.8.0" "highspy==1.16.1" "xarray<2025.7" \
  "pandas==2.3.3" "numpy==2.4.6" "scipy==1.17.1" netcdf4 openpyxl geopandas pytest pytest-asyncio pytest-xdist \
  python-dotenv jsonschema "pandapower==3.1.2" "pywebview==6.2.1" "lightsim2grid==0.10.1" "ruff==0.15.9" \
  -r pypsa-gui/backend/requirements.txt
cd pypsa-gui/frontend && npm ci --no-audit --no-fund                  # Node 22 or newer
```

Then for every shell:

```bash
export PY=$HOME/.venv-pypsa-gui/bin/python R=$PWD
export PYTHONPATH=$R:$R/pypsa-gui/backend
```

Traps that cost us time:
- `requirements.txt` has lower bounds only, so web packages come newer than in the shipped app. The container used here even had highspy 1.14.0. **When a figure differs from CI, compare versions first.** CI's versions decide.
- `ruff` must be 0.15.9 (`.pre-commit-config.yaml`); the guard refuses another version.
- `pytest-xdist` is needed for `-n`; without it leave `-n` and `--dist` out.
- Use a full checkout with history. A sparse one fails the route and source-register tests, because they read `.scratch/`.
- One checkout needs about 1 GB, a virtual environment and `node_modules` about 1.5 GB more. "No space left" shows up as strange test errors.

### Where versions are pinned

| Part | Version | File |
|---|---|---|
| Python | 3.12 | `pixi.toml` |
| PyPSA, linopy, HiGHS | 1.1.2, 0.8.0, 1.16.1 | `pixi.toml`, `pypsa-gui/gui-requirements.txt` |
| pandapower, lightsim2grid | 3.1.2, 0.10.1 | same |
| pandas, numpy, scipy, xarray | 2.3.3, 2.4.6, 1.17.1, 2025.6.1 | `gui-requirements.txt` (the desktop app); looser in `pixi.toml` |
| FastAPI, uvicorn, starlette, pydantic | 0.139.2, 0.51.0, 1.3.1, 2.13.4 | `gui-requirements.txt` |
| Node | 22 | `.github/workflows/test.yaml` |
| React, Vite, Vitest, TypeScript | 19, 6, 4, 5.8 | `pypsa-gui/frontend/package-lock.json` |
| Playwright | 1.63.0, not in `package.json` | `test.yaml` (`PLAYWRIGHT_VERSION`) |
| SCIP | 10.0.2 with pyscipopt 6.2.0 | `pixi.toml` |

`gui-requirements.txt` is what the desktop app ships. A new import in the backend needs a line there.

## 2. Tests

### Backend (about 2,050 test files)

```bash
cd pypsa-gui/backend
$PY -m pytest tests/test_solve_rules.py -q -p no:warnings                       # one file. Tried: passed, 39 s
$PY -m pytest tests/test_a.py tests/test_b.py -n 4 --dist loadfile -q -p no:warnings   # several, by file
$PY -m pytest -m "not slow" -q                                                   # quick loop. Not tried
$PY -m pytest --collect-only -q --num-shards=8 --shard-id=0                      # what one CI part holds. Tried: works, 3 to 8 min
pixi run gui-tests --num-shards=8 --shard-id=0 -n auto --dist loadfile --no-loadscope-reorder -vv   # as CI. Not tried here
```

- Never run the whole suite locally: about 11 hours on one worker. Use `affected-tests.py` and let CI do the rest.
- Test files named `qa_*.py` are scripts, not pytest files.
- A chat tool test that touches a network needs the `bound_ctx` fixture (`pypsa-gui/TESTING.md`).

```bash
scripts/coord/affected-tests.py --base origin/master --jobs 4 --wait       # tests your changes reach. Not tried today, in daily use
scripts/coord/affected-tests.py --shuffle                                  # the same once in random order, finds leaks
```

### Engine package `gridspine` (265 files) and repository scripts

```bash
$PY -m pytest tests/gridspine/<file> -q        # Tried with the first file: 99 passed, 15 s
$PY -m pytest tests/gridspine -n 4 --dist loadfile -q      # whole suite, 16 to 21 min per half in CI
$PY -m pytest test/test_coord_gates.py -q      # scripts/coord. Tried: 89 passed, 8 s
```

`pixi run unit-tests` runs `test/`. The three files `tests/test_coord_*.py` are in **no** CI job: `tests/test_coord_brief.py` has 2 failures on master today (old expectations on the text). Not a regression.

### Frontend

```bash
cd pypsa-gui/frontend
npx vitest run src/api/campusElectrical.gridCodes.test.ts    # one file. Tried: 2 s
npx tsc --noEmit -p .                                        # type check. Tried: clean, 70 s
npm run build                                                # Tried: 1 min 40 s, needed for browser tests
npx vitest run                                               # everything, about 18 min in CI
```

Give `vitest run` a file that exists: without a match for the argument it runs everything. Before a new run stop your own hanging `vitest` workers.

### Lists, fixtures and drivers that a green unit test does not cover

| Check | Command (in `pypsa-gui/backend` unless said) | Result 31 Dec |
|---|---|---|
| Assistant's list of tools | `$PY smoke/assistant_inventory.py --check`; after a wanted change `--write`, never by hand | Tried: 435 tools match, 1 s |
| Every route has a tool or a stated limit | `$PY smoke/assistant_route_parity.py --check` (needs `node_modules`) | Tried: ok, 68 s |
| Every control has a place in the assistant's matrix | `$PY smoke/assistant_control_matrix.py --check` | Tried: ok, 63 s |
| Both modes show the same template fields | `$PY smoke/template_parity_fixture.py --check`; `--write` after a template or catalogue change | Tried: ok, 10 s |
| Investment case: no finance figure without its rule | `$PY -m pytest tests/test_investment_case_tripwires.py -q` | Tried: 16 passed, 21 s |
| 35 `qa_*.py` drivers | `$PY tests/run_qa_drivers.py`, or one: `$PY tests/<qa file>` | One tried: 0 failures, 27 s. All: 16 min in CI |
| Checked answers of the assistant, no paid model | `pixi run gui-pilot-evaluation`, `gui-trajectory-evaluation` | Not tried, in CI |
| Lint for changed files | `PATH=$HOME/.venv-pypsa-gui/bin:$PATH .github/scripts/ruff_guard.sh origin/master` (root) | Tried: ok |
| Agent documents stay small | `python3 .github/scripts/doc_size_guard.py` (root) | Tried: ok |
| Release note | one new file in `doc/release-notes.d/`; `doc/release_notes.md` unchanged (guard in `guards.yaml`) | - |

Before the last review of a PR always run the template parity fixture, the tripwires and the QA drivers. They were the ones most often forgotten.

### Before every push

```bash
PREPUSH_PYTHON=$PY PREPUSH_RUFF=$HOME/.venv-pypsa-gui/bin/ruff scripts/coord/prepush.sh          # all; --plan only lists. --plan tried
```

`CUT` in its output means a step reached its time limit. It is not a pass: look at the named files yourself or in CI.

### Browser

```bash
mkdir -p /tmp/pw && npm install --no-save --prefix /tmp/pw playwright@1.63.0 && /tmp/pw/node_modules/.bin/playwright install --with-deps chromium
export PLAYWRIGHT_MODULE_PATH=/tmp/pw/node_modules/playwright/package.json PYPSA_COMPOSER_PYTHON=$PY
cd pypsa-gui/frontend && npm run build
TJ_ARTIFACTS=/tmp/tj node scripts/smoke-template-journey-carriers.mjs       # Tried (Chromium was there already): passed, 27 s
node scripts/template-journeys.mjs --mode short                             # all ten templates; full = nightly. Not tried
```

Each script starts its own backend with its own data. The nine scripts of the CI job are in `test.yaml`, job "GUI owner journeys".

## 3. Start the app and sign in

Tried in an own data folder: up after 11 s, sign-in answered 200.

```bash
export PYPSA_GUI_AUTH_ENABLED=true PYPSAGUI_DEV=1 DATABASE_URL=sqlite+pysqlite:////tmp/gs/a.db HOME=/tmp/gs   # own shell, own data
mkdir -p /tmp/gs; (umask 077; $PY -c "import secrets;print(secrets.token_urlsafe(18))" > /tmp/gs/pw)
cd pypsa-gui/backend && $PY tools/bootstrap_super_admin.py --email admin@example.com --password "$(cat /tmp/gs/pw)"
$PY -m uvicorn main:app --host 127.0.0.1 --port 8000        # health: /api/health
cd pypsa-gui/frontend && npm run dev                        # second shell, http://127.0.0.1:5173
```

With `pixi`: `pixi run gui`. The chat stays off without a model key; everything else works.

## 4. Screens

- Pictures of each state, in Guided **and** Expert, light and dark where colours change. Take them with a script like the ones in `pypsa-gui/frontend/scripts/*-shots.mjs`, shrink with `scripts/coord/shots.sh <png>`, commit only `*.small.png` (longest side 800 px) under `.scratch/`. The Guards job refuses others.
- The rules a UX reviewer applies: `docs/agents/review-ux.md`. Verdict `UX OK @<full sha>: ...` as the first line of a PR comment.
- Rebuilt pages (tasks of area C and D): the **Design check** instead, against `.scratch/one-template-2026-12-30/design-rules.md` on this branch and the approved pictures. No page starts before the owner has approved the new design.
- Two readers walk through every new page from start to result on every template, without reading the code: Guided (knows their own industry, not power systems) and Expert (knows both, comes from similar tools). Their descriptions: `.scratch/one-template-2026-12-30/personas.md`. A page is ready when neither has an open finding that misleads or blocks. A first-click test goes with it: at least 9 of 10 tasks found at once.

## 5. CI

| Workflow | When | Holds up a merge |
|---|---|---|
| `test.yaml` | PR, push to master, every night 05:00 UTC, by hand | yes |
| `guards.yaml` (lint, repr, release note, pictures, document size) | PR | yes |
| `assistant-inventory`, `assistant-route-parity` | PR and master, when their files change | yes |
| `security-scan` (packages) | `pixi.lock` changes, daily | yes on such a PR |
| `codeql` | master, weekly | no |
| `desktop-macos` | by hand only, up to 240 min; needs its own runner time | after a packaging change |
| `owner-journeys-live` | by hand only, **paid** | never |
| `push-images`, `release`, `validate`, `update-lockfile`, `lock-branch`, `site-scene-blender-sc00b` | see the file | no |

"Yes" means: `premerge.sh` blocks on every check of the head that is not success or skipped. We cannot read GitHub's own branch rules with our access.

**What runs on a PR**
- Ordinary PR: only the tests its files reach ("GUI backend (affected tests only)"), plus frontend and engine tests when their files change. Enough to join a batch, never enough to merge.
- Batch PR (`claude/batch-*`), master, night, by hand: everything. The branch name decides, so a batch made by Codex must also start with `claude/batch-` until `test.yaml` and `batch_check.py` know another name. Both are gate files and need the owner's yes.
- Label `lands-in-batch`: the PR's own tests are skipped; the batch tests it.
- Night: also the full template journeys. Sunday: integration on Windows too.

**Durations** (night run 30 December): backend parts 68 to 97 min, earlier batches 79 to 101, limit 120; engine 16 and 21 min, limit 40; frontend 18; browser journeys 7 (limit 20); template journeys 37 (limit 150); QA drivers 16; a whole batch 2 to 3 hours. #3598 (in batch #3624) spreads the parts more evenly; #3609 uses four workers.

**Reruns:** one per run, only for a machine fault, only the failed part, and count the whole run afterwards:
`gh api -X POST repos/MLHaoChang/pypsa-eur/actions/runs/<id>/rerun-failed-jobs`. First find out whether a member of the batch made it slower: #3560 looked like a slow machine and was a real fault. Never skip or weaken a test, never push an empty commit.

**Merge gate** (rules: `REVIEW-AND-MERGE.md`):

```bash
PREMERGE_REVIEWER_LOGINS=MLHaoChang python3 scripts/coord/gates.py <pr> [<pr>...]      # what is missing. Tried: 2 s
PREMERGE_REVIEWER_LOGINS=MLHaoChang PREMERGE_PYTHON=$PY scripts/coord/premerge.sh <pr>  # whole gate; exit 0 merge (batch only), 3 ready for a batch
PREMERGE_REVIEWER_LOGINS=MLHaoChang scripts/coord/premerge.sh --verdicts <pr>          # reviews only
```

Both need `gh` signed in. Not tried today: `premerge.sh`.

## 6. Known failures

| What | State |
|---|---|
| Night run, "GUI template journeys": 9 of 10 templates stop at the step "save a goal of 2 h/yr in section 8" (field `hub-goal-lole` not found within 8 s), 24 of 25 steps pass | Red since the goal field moved. Fix is a test change after #3186 and #3416, with a browser proof for all ten |
| "Expected-fail gaps 02 to 08" in the same log | Known gaps written into the journey, not failures |
| `test_ic_sensitivity_e2e.py::test_each_bar_equals_the_case_re_run_by_hand` over its 300 s | Real, caused by #3560; it comes back with reused solves. Never raise the limit |
| `test_project_flow.py::test_flow_answers_within_the_preflights_time[eh_site]` 3.6 s against 3.0 s | Depends on machine speed; red once on master 31 December, green on the next runs |
| Parts or the engine half cut at the time limit | Slow machine if no test is red; rerun once |
| `tests/test_coord_brief.py` | 2 failures, not in CI |
| Night run of 30 December, macOS integration cancelled | Unexplained; next night to be compared |
| macOS app build | Last green 13 October 2026; one manual run is due after #3611 lands |

## 7. Tests that need a key, money or outside data

All of them skip themselves; the normal suite needs no key. Never set a key for the whole shell: only for the one command.

| Test | Needs |
|---|---|
| `test_owner_journeys_live.py` via `tools/run_owner_journeys.py --live --cap-usd <n>` | a provider key; without `--live` it only checks collection |
| `test_openai_live_stress.py`, `test_openai_comprehensive_live.py` | `OPENAI_API_KEY` and `PYPSA_GUI_TEST_LIVE_OPENAI_STRESS=1` or `PYPSA_GUI_TEST_LIVE_COMPREHENSIVE=1` |
| Anthropic calls | `ANTHROPIC_API_KEY` and `PYPSA_GUI_TEST_LIVE_ANTHROPIC` |
| Live assistant tests on all templates (in work, branch `claude/assistant-live-tests` once pushed) | key and a spending limit held by the coordinator |
| `test_llm_provider_seam.py`, local model | `PYPSA_GUI_TEST_OLLAMA_URL` |
| Year run with the real time budget | `PYPSA_GUI_YEAR_BUDGET_LIVE` |
| Snakemake integration (`pixi run integration-tests`) | downloads several GB of open data; a Swiss file's host fails at times, #3609 keeps it in a cache |
| PSS/E, PowerFactory, PLEXOS | the owner has no access; files are exported and compared with open tools and literature |

## 8. How figures are proven

Rule: a test that repeats the code's own formula proves nothing. Use one of these, best first:

1. **Published case.** `tests/benchmark_data/` (RBTS, RTS-79) with `test_adequacy_benchmarks.py`, `test_independent_benchmarks.py`; short circuit by IEC TR 60909-4 in `tests/outside_comparison/` (its README says what each case does *not* show). Values still waiting for an engine: `.scratch/independent-benchmarks/handoff.md` on master.
2. **Second tool or own exact calculation without backend imports.** `benchmark_data/site_reference.py`, `zonal_oracle.py`, `test_network_cost_oracle.py`, `test_golden_oracle.py`; the island calculation against two independent tools in #3556.
3. **Hand calculation in the test**, with the formula and units in words.
4. **Every surface shows the same figure.** `test_golden_economics.py`; Excel in `test_excel_workbook_golden.py` and `tests/gridspine/excel_golden.json`. A golden file changes only with a reason in the PR.
5. **Broken on purpose.** `$PY scripts/coord/mutants.py <changed file> <test>` changes your lines one by one; each survivor is named in the PR, or explained. Engine gatekeepers ask for it.
6. **Before and after for the owner.** When a figure of a template moves: a table over all ten templates, old, new, cause, source, before it goes live.

- Rates and prices name source, year, currency and money year. Sources that forbid publication are never in this repository.
- Assumed failure data are shown as a range. Example: the time without supply after a transformer fault rests on FNN 2013 multiplied by NERC 2016.
- All engine faults found by the big check, with scripts that reproduce them: `.scratch/engine-check-2026-12-22/` (`issues/`, `repro/`, `status-e5-chain.md`) and `.scratch/gridspine-coherence-2026-12-22/repro/` on master.
- More than one stage: check **every** stage, not the average. More than one template: check all; the data centre is only the example.

## 9. Unfinished test work

- Night journeys, see section 6.
- Loops that judge the average instead of the worst stage: `claude/loops-judge-every-stage`, two tests red on purpose (issue 53).
- Three ways to plan years, every engine with each: task 93; what is not verified stands in `../integrated-tool-2026-12-31/solve-years.md`.
- `tests/gridspine/test_campus_island_frequency_driver.py::test_a_lost_import_that_fails_is_found_at_an_hour_the_ranking_did_not_pick` fails on the branch of the microgrid fixes (fault 5), not looked at yet; see `work/hvoffYqe.md`.
- Mutants that survive in `window_state.py` (exact ties) and in #3594 (`island.py` and four modules).
- Full-year run times and memory of all templates: task 85; three ways side by side: task 94.
- #3408: comparison of nine templates, one takes 15 to 95 minutes.
- `tests/test_inactive_parts.py` doubles wrappers: `claude/inactive-parts-test-restore`.
- Two gensets with two batteries and three branches have no independent case yet.
- Every session's own open tests: `work/*.md`.
