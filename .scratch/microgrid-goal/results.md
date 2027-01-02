# CX-157-r1 microgrid reliability measurements

## Baseline and provenance

The starting portfolios are the solved CX-143 Guided Island Microgrid fixtures from `7de2ec37364f0cf30adff3fcf1a56944d51d29fb` (tree `1bba2d63f20f209dd75c513eb479c243b6ffa2b3`). Those fixtures use the original typed machine outage rates and the published good-case hospital feeder and transformer rates. The one-year and staged app targets are 3 hours per year and 36 hours over 18 years, respectively. The 0.94% and 1.88% start cases use ordinary and adverse common-cause shares, respectively. Each table range comes from the app's goal assessment. A lower bound alone is sufficient for a miss when it exceeds the target.

The CX-157 full native baseline replay reproduced the four CX-143 starting results in the tables, including their draw counts and goal ranges. Prior evidence is in each CX-143 archive's `bracket-usual.jsonl` and `bracket.jsonl` receipts. Baseline costs are from the first optimal solve in each archive's `loop.json`. The CX-157 one-year 500-draw smoke replay imported the archived network and produced 2.052180 [1.947917, 113.142072] and 2.886280 [1.947917, 278.607400] h/yr, both undecided.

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

The driver reports the actual draw count, seed, goal range, system cost and source file SHA-256 values in JSON lines. Its default is the archived app schedule, seed 0, first look of 500 draws and limit of 256,000. A larger draw limit is available when a range still crosses the target. Local tests checked both archived fixtures, failed-start overrides, library prices, whole diesel size, independent battery power and energy increments, and the staged native critical pocket. The tests failed before implementation because the measurement driver was absent, then passed.

## Staged second feeder

The staged test adds a 1 km 11 kV cable on an independent route between the island and the hospital. The equipment screen uses the campus library CB_11_AL95 rating of 0.22 kA and a 0.90 power factor, giving 3.772 MW against the archived 2.04 MW hospital peak. The reliability model uses the library buried cable and two terminations (`bop.cable_feeder`), 0.02084898 failures per year and 93.45063 hours per repair. The native critical pocket identifies both full-capacity feeders, with no missing data. Their product unavailability of 0.00000004945717 is about 0.00780 hours over 18 years versus 35.06159 hours with a single feeder. The route-independence assumption excludes shared trench and common switching failures. A detailed feeder design would need the actual route, equipment ratings, protection and common failure modes.

| Staged portfolio | 0.94%, h/18 yr | 1.88%, h/18 yr | Added overnight | Added fixed cost, discounted | Baseline plus fixed cost, discounted | Separate board-fault addition to integrated-design upper bound |
| --- | --- | --- | ---: | ---: | ---: | --- |
| Starting portfolio | 37.574588, ≥36.392860, miss (16,000) | 40.549329, ≥37.169194, miss (4,000) | €0 | €0 | €38,462,235.94 | No estimate for this portfolio. Integrated design refuses sites with investment periods. |
| Add second hospital feeder | 2.245053 [1.466095, 19.215043], pass (32,000) | 7.933512 [6.409757, 35.333190], pass (32,000) | €129,000.00 | €125,558.10 | €38,587,794.04 | No estimate for this portfolio. Integrated design refuses sites with investment periods. |

Defaults pack 2026-12-25 prices the cable at €48,400 per km and two 11 kV bays at €40,300 each, with 40-year lives and fixed O&M of 0.51% and 1.5% per year, respectively. The fixed cost uses annuities at the fixture's real rate of 4.90196% and the app's discounted 2027, 2030 and 2035 objective weights. Its total holds the baseline dispatch cost fixed. The remaining reliability loss is fleet-related plus the small joint feeder term, and the adverse goal bound has 0.66681 hours of headroom. On a grid of one 3 MW set, 1 MW power steps and 1 MWh energy steps, the feeder costs less than any other nonempty addition on both cost bases. A second execution at seed 0 reproduced both goal ranges and draw counts exactly.

Install a second independently routed feeder as the staged screening recommendation. It clears both failed-start cases with today's fleet and costs less than the other discrete additions under the stated comparison.

## One-year outage sensitivity

The archived site has no entered failure data for the mainland supply, PV or wind. The mainland tie is normally open, so assigning the library mainland service-index proxy changes neither supplied power nor the native site's sampler. PV and wind use the native solar-park inverter and wind-farm turbine data at their good and adverse ends. The reported deltas compare independent goal evaluations at the same seed, with app stopping rules and different realized draw counts.

| One-year fixed portfolio | 0.94% shortfall, h/yr | 1.88% shortfall, h/yr | Added cost | Baseline plus annual fixed cost | Separate integrated-design upper-bound additions, h/yr |
| --- | --- | --- | ---: | ---: | --- |
| Starting portfolio | 3.195199, ≥3.020062, miss (256,000) | 5.440712, ≥3.288520, miss (4,000) | €0 | €3,642,289.09 | 9.188021 electrical (8.868554 board and load breakers, 0.266667 protection trip, 0.052800 uncleared fault), plus 0.200000 cooling |
| Library outage data, good | 3.405964, ≥3.024716, miss (64,000), +0.210765 | 5.896861, ≥3.502630, miss (4,000), +0.456149 | €0 | €3,642,289.09 | 9.188021 electrical (8.868554 board and load breakers, 0.266667 protection trip, 0.052800 uncleared fault), plus 0.200000 cooling |
| Library outage data, adverse | 3.691056, ≥3.115652, miss (32,000), +0.495858 | 7.421700, ≥4.139376, miss (4,000), +1.980988 | €0 | €3,642,289.09 | 9.188021 electrical (8.868554 board and load breakers, 0.266667 protection trip, 0.052800 uncleared fault), plus 0.200000 cooling |
| Add 1 MWh battery energy | 3.148769 [2.977721, 3.319817], undecided (256,000) | 5.336449, ≥3.232362, miss (4,000) | €189,861 overnight, €13,339.04/yr | €3,655,628.13 | 9.188021 electrical (8.868554 board and load breakers, 0.266667 protection trip, 0.052800 uncleared fault), plus 0.200000 cooling |
| Add 1 MW battery power | 3.195199, ≥3.020062, miss (256,000) | 5.440712, ≥3.288520, miss (4,000) | €213,927.90 overnight, €28,294.90/yr | €3,670,583.99 | 9.188021 electrical (8.868554 board and load breakers, 0.266667 protection trip, 0.052800 uncleared fault), plus 0.200000 cooling |
| Add one 3 MW diesel set | 2.178639 [2.105879, 2.929917], pass (256,000) | 2.745363 [2.563958, 2.953727], pass (128,000) | €1,374,541.50 overnight, €130,425.95/yr | €3,772,715.04 | 8.531867 electrical (8.207600 board and load breakers, 0.266667 protection trip, 0.057600 uncleared fault), plus 0.200000 cooling |
| Add one 3 MW diesel set, good library outages | 2.186988 [2.089522, 2.982596], pass (128,000) | 2.647617 [2.423967, 2.921861], pass (64,000) | €1,374,541.50 overnight, €130,425.95/yr | €3,772,715.04 | 8.531867 electrical (8.207600 board and load breakers, 0.266667 protection trip, 0.057600 uncleared fault), plus 0.200000 cooling |
| Add one 3 MW diesel set, adverse library outages | 2.180879 [2.082272, 2.977731], pass (128,000) | 2.885516 [2.812049, 2.963340], pass (1,024,000) | €1,374,541.50 overnight, €130,425.95/yr | €3,772,715.04 | 8.531867 electrical (8.207600 board and load breakers, 0.266667 protection trip, 0.057600 uncleared fault), plus 0.200000 cooling |

The added-hours column is a separate calculation with `services.integrated_design.known_effects.of` on the same frozen one-year topologies, using the engine's excluded buses, annual demand and load peaks. These are upper-bound additions in the integrated engine, separate from the native Reliability page ranges and from its event-resolution allowance. The earlier integrated-design review (#3806, comment 8280990311) found about 9.2 h/yr for existing electrical faults and a minimum of 5.5 h/yr across its 20 plans. The fixed diesel portfolio here still exceeds 3 h/yr on electrical additions alone. A split board with viable supply on both sections, or a second independently fed board for critical loads, targets the common board failure. Distributing generators across sections and giving critical loads a second protected path can retain supply after a section or breaker fault. A separately designed layout and protection study must quantify any reduction. The staged feeder improves route redundancy, and a shared hospital board still needs its own check.

To repeat the fixed-topology additions from the same directory and environment:

```bash
../.venv/bin/python - <<'PY'
import importlib.util
import json
from pathlib import Path

import pypsa
from services.adequacy.link_supply import loop_scope
from services.integrated_design import engine, known_effects
from services.solver_service import SolverConfig

spec = importlib.util.spec_from_file_location("measure", ".scratch/microgrid-goal/measure.py")
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)
project = next(Path("../.cache/CX143-measure/one").glob("tmp/**/solve_snapshot.nc")).parent
cfg = SolverConfig(**json.loads((project / "solver_config.json").read_text()))
for name in ("starting", "one_mw", "one_mwh", "one_diesel"):
    network = pypsa.Network(project / "solve_snapshot.nc")
    if name == "one_diesel":
        measure.add_diesel(network, 1, "")
    if name in ("one_mw", "one_mwh"):
        measure.add_battery(network, int(name == "one_mw"), int(name == "one_mwh"), "")
    outside = frozenset(map(str, loop_scope(network).excluded_buses))
    demand = engine._demand(network, cfg, outside)
    peaks = engine.offers._demand(network, cfg)[list(demand)].max().to_dict()
    parts = known_effects.of(network, outside=outside, loads_mwh=demand, peaks_mw=peaks)["lole"]
    print(name, json.dumps({part.id: part.adds for part in parts}))
PY
```

One-year sensitivity rates come from the native assumed-ranges library: good PV 0.33 failures/yr and 9 h repair, adverse PV 0.61 and 776 h; good wind 1.9 and 14 h, adverse wind 1.5 and 158 h. The battery energy-only row is priced from `battery.energy.overnight` and `battery.energy.lifetime` of defaults pack 2026-12-25 with the existing battery output unchanged. An adverse miss rules it out as a joint-endpoint pass even while the ordinary endpoint remains undecided.

The one-set test adds an independent generator row with the baseline engine's outage and repair data and retains the app's diesel common-cause groups. The `diesel-genset.investment` row in defaults pack 2026-12-25 prices the set. A second execution at seed 0 under the starting outage assumptions reproduced the point estimates, goal ranges, verdicts and draw counts exactly. At the adverse library endpoint, 256,000 draws were undecided at 1.88% (2.921306 [2.773394, 3.075081] h/yr). The app estimated 977,522 draws to settle. The seeded 1,024,000-draw run cleared the 3-hour limit with an upper bound of 2.963340 h/yr.

Carry a single 3 MW diesel set forward for the one-year template. It has the lowest annual fixed cost among passing options on the measured grid under the starting outage assumptions and also clears both start chances at the good and adverse renewable outage endpoints.

Repeat commands (using the same environment as the baseline and a free solve lock):

```bash
run() {
  flock -n ../state/codex-d/solve.lock ../.venv/bin/python \
    .scratch/microgrid-goal/measure.py "$@"
}
run ../.cache/CX143-measure/staged --feeder
run ../.cache/CX143-measure/one --library-outages good
run ../.cache/CX143-measure/one --library-outages bad
run ../.cache/CX143-measure/one --energy 1
run ../.cache/CX143-measure/one --power 1
run ../.cache/CX143-measure/one --diesel 1
run ../.cache/CX143-measure/one --diesel 1 --library-outages good
run ../.cache/CX143-measure/one --diesel 1 --library-outages bad
run ../.cache/CX143-measure/one --diesel 1 --library-outages bad \
  --start-case adverse --limit 1024000
```

Battery screening used the starting outage assumptions and ranked fixed annualized cost from the same library, €28,294.90 per additional MW and €13,339.04 per additional MWh. The 29 nonempty battery additions below one diesel set consisted of 0 MW with 1–9 MWh, 1 MW with 0–7 MWh, 2 MW with 0–5 MWh, 3 MW with 0–3 MWh and 4 MW with 0–1 MWh. Every pair missed at 1.88%; their point estimates ran from 4.652227 to 5.466778 h/yr and their lower bounds from 3.031964 to 3.594453 h/yr at 4,000 or 8,000 draws. To replay each pair use `run ../.cache/CX143-measure/one --power P --energy E --start-case adverse` with the listed increments. The adverse misses rule out a joint pass, so separate ordinary evaluations of the other 27 battery additions were unnecessary. The cost ranking covers this grid and fixed dispatch. Fractional equipment changes and dispatch repricing would require a separate comparison.
