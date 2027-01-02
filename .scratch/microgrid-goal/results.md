# CX-157-r1 microgrid reliability measurements

## Baseline and provenance

The starting portfolios are the solved CX-143 Guided Island Microgrid fixtures from `7de2ec37364f0cf30adff3fcf1a56944d51d29fb` (tree `1bba2d63f20f209dd75c513eb479c243b6ffa2b3`). Those fixtures use the original typed machine outage rates and the published good-case hospital feeder and transformer rates. The one-year and staged app targets are 3 hours per year and 36 hours over 18 years, respectively. The 0.94% and 1.88% start cases use ordinary and adverse common-cause shares, respectively. Each table range comes from the app's goal assessment. A lower bound alone is sufficient for a miss when it exceeds the target.

| One-year portfolio | 0.94% shortfall, h/yr | 1.88% shortfall, h/yr | Added cost | App system cost |
| --- | --- | --- | ---: | ---: |
| Starting portfolio | 3.195199, ≥3.020062, miss (256,000 draws) | 5.440712, ≥3.288520, miss (4,000 draws) | €0 | €3,642,289.09 |

| Staged portfolio | 0.94% shortfall, h/18 yr | 1.88% shortfall, h/18 yr | Added cost | App system cost, NPV |
| --- | --- | --- | ---: | ---: |
| Starting portfolio | 37.574588, ≥36.392860, miss (16,000 draws) | 40.549329, ≥37.169194, miss (4,000 draws) | €0 | €38,462,235.94 |

Baseline figures above are from the CX-143 `bracket-usual.jsonl` and `bracket.jsonl` receipts. Baseline costs are from the first optimal solve in each archive's `loop.json`. The CX-157 one-year 500-draw smoke replay imported the archived network and produced 2.052180 [1.947917, 113.142072] and 2.886280 [1.947917, 278.607400] h/yr, both undecided. The full replays and additional portfolios are in progress.

### Replay

From the CX-157 checkout with the team's virtual environment and CX-143 measurement input archives available:

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD:$PWD/pypsa-gui/backend"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
for case in one staged; do
  flock -n ../state/codex-d/solve.lock ../.venv/bin/python \
    .scratch/microgrid-goal/measure.py "../.cache/CX143-measure/$case"
done
```

The driver reports the actual draw count, seed, goal range, system cost and source file SHA-256 values in JSON lines. Its default is the archived app schedule, seed 0, first look of 500 draws and limit of 256,000. A larger draw limit is available when a range still crosses the target. Local tests checked the fixture goal, seed, draw limit and input hashes for both templates, and that a start replay changes only assumed rates and leaves explicit rates intact. The tests failed before implementation because the measurement driver was absent, then passed.

### Remaining measurements

Measure the staged second feeder with a library price and its own outage rate, then compare whole diesel machines and separate battery power and energy additions at both start chances. Check one-year sensitivity to the mainland path and renewable outage assumptions before recommending a portfolio. The baseline establishes neither a least-cost portfolio nor a recommendation.
