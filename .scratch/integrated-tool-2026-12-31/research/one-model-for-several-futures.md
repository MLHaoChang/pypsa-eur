# One model for several futures

With PyPSA 1.1.2, linopy 0.8.0 and HiGHS 1.16.1, the prototype's
`set_scenarios` solve chooses one capacity vector before the future is known
and dispatches that design separately in each future. The template runs use
one solver thread and minimize equally weighted expected cost.

## Input futures and cost basis

The smoke script takes the first rows of this table for each run.

| Future | Time-varying load | Fuel marginal cost | Solar and wind availability |
|---|---:|---:|---:|
| f1 | ×0.90 | ×1.15 | ×0.90 |
| f2 | ×1.00 | ×1.00 | ×1.00 |
| f3 | ×1.10 | ×0.85 | ×1.10 |
| f4 | ×0.95 | ×1.25 | ×0.80 |
| f5 | ×1.05 | ×0.75 | ×1.20 |

The fuel factor applies to gas, diesel and fuel-oil generators. The load
factor applies to time series, so the hydrogen hub's static hydrogen
offtake stays at 25 MW. In f1–f3, load and weather move together and fuel
cost moves the other way. The separate microgrid costs cluster at
€3.29–3.36 million per year. Futures 4 and 5 break that relationship.
These are sensitivity cases. The script multiplies availability without
capping it, so peak solar availability reaches 110% of rated power in f3
and 120% in f5 when the unscaled peak is 1.0.

Cost is in EUR per year and includes the annualized cost of priced
extendable equipment plus modeled operation. The common model charges
shared investment once and averages operating cost with equal future
weights. Fixed equipment's capital cost, taxes and a reliability target
are outside this objective. The result is a planning cost comparison.
The 168-hour cases weight operation by 8,760/168 and use unit weights for
storage physics. The 8,760-hour case repeats the template week where
needed with unit hourly weights, so storage can operate across repeated
weeks and the objectives can differ at the same installed sizes.

## Investments and cost by future

A future's premium is the cost of dispatching the shared design there,
including its annualized investment, minus that future's own optimized
cost. Missed load is **not modeled** in these template cases. The solves
balance fixed demand and contain no shedding variable, so the JSON's
numeric zeros are placeholders for this comparison.

| 168-hour case | Future | Separate (EUR/yr) | Shared (EUR/yr) | Premium (EUR/yr) |
|---|---|---:|---:|---:|
| Microgrid, 3 futures | f1 | 3,349,132.08 | 3,357,382.01 | 8,249.92 |
| | f2 | 3,363,290.95 | 3,383,461.62 | 20,170.67 |
| | f3 | 3,294,969.62 | 3,306,712.23 | 11,742.61 |
| Microgrid, 5 futures | f1 | 3,349,132.08 | 3,407,433.40 | 58,301.32 |
| | f2 | 3,363,290.95 | 3,423,984.06 | 60,693.11 |
| | f3 | 3,294,969.62 | 3,316,706.15 | 21,736.53 |
| | f4 | 5,592,837.74 | 5,718,810.95 | 125,973.21 |
| | f5 | 2,197,864.29 | 2,202,277.63 | 4,413.35 |
| Data centre, 3 and 5 futures | f1 | 30,902,675.12 | 30,902,675.12 | 0.00 |
| | f2 | 36,554,439.30 | 36,554,439.30 | 0.00 |
| | f3 | 40,375,050.30 | 40,375,050.30 | 0.00 |
| Data centre, 5 futures only | f4 | 35,291,552.95 | 35,291,552.95 | 0.00 |
| | f5 | 36,398,936.76 | 36,398,936.76 | 0.00 |
| Hydrogen hub, 3 futures | f1 | 8,953,598.65 | 8,960,638.11 | 7,039.47 |
| | f2 | 8,441,447.48 | 8,447,794.06 | 6,346.58 |
| | f3 | 7,902,689.22 | 7,938,458.75 | 35,769.52 |

Premiums use unrounded costs. The microgrid average premium over the
separate optima rises from 0.40% with three futures to 1.52% with five
futures, reaching 2.25% in f4 relative to f4's separate optimum.

The microgrid's only sized asset is `bess_new`. Its four-hour duration
sets energy capacity to four times power, so MWh is derived from MW.

| Microgrid plan | Battery power (MW) | Battery energy (MWh) |
|---|---:|---:|
| f1 separate | 6.17 | 24.67 |
| f2 separate | 7.52 | 30.08 |
| f3 separate | 8.87 | 35.48 |
| f4 separate | 2.80 | 11.19 |
| f5 separate | 3.68 | 14.71 |
| Shared, 3 futures | 6.53 | 26.10 |
| Shared, 5 futures | 4.53 | 18.12 |

Both shared battery sizes lie inside their respective ranges of separate
sizes. The new diesel capacity stays at 0 MW. In the data centre all
candidate capacities stay at zero in every separate and shared solve
shown: `genset_new` is 0 MW, and both `bess_new` and
`bess_smoothing_new` are 0 MW / 0 MWh. The zero premium therefore measures
dispatch at a fixed site and supplies no evidence about a shared
investment decision. The timing and memory results still measure that
fixed site's dispatch workload.

The hydrogen hub provides a second sizing case. It builds 40.69, 54.24
and 52.57 MW of solar separately and 43.47 MW in the shared design.
Only the separate f3 design adds wind (12.35 MW). The fuel-cell link
stays at its 10 MW input floor, equivalent to 5 MW electric output at
50% efficiency. New battery capacity stays at 0 MW / 0 MWh, and the
existing hydrogen store stays fixed at 2,000 MWh.

## Choosing a design before the future is known

A separate optimum assumes its future is known when sizing equipment.
A practical comparison picks one of those candidate designs before the
future is known. For each candidate, fix all its sized capacities at the
solved values, reoptimize dispatch in every future, average the annual
costs using the same equal weights, and choose the lowest average among
feasible candidates. Keeping the original capital terms while fixing
the nominal capacity bounds prices both approaches on the same basis.

| 168-hour case | Best separate design when fixed | Average fixed cost (EUR/yr) | Average shared cost (EUR/yr) | Shared savings (EUR/yr) |
|---|---|---:|---:|---:|
| Microgrid, 3 futures | f1 | 3,349,456.92 | 3,349,185.28 | 271.64 (0.008%) |
| Microgrid, 5 futures | f5 | 3,616,799.78 | 3,613,842.44 | 2,957.34 (0.082%) |
| Data centre, 3 futures | all tied at zero build | 35,944,054.91 | 35,944,054.91 | 0.00 |
| Data centre, 5 futures | all tied at zero build | 35,904,530.89 | 35,904,530.89 | 0.00 |

The fixed-capacity reruns also reproduced the shared design's per-future
costs. In the three-future microgrid the f2 and f3 designs cost
€3,367,848.94 and €3,432,420.31 on average. Savings are relative to the
best fixed candidate. The data-centre match is the consequence of every
run selecting the same zero-build vector.

## Time and memory

Separate times sum the individual solves. Peak RSS is sampled after the
separate solves and then after the shared solve in the same process. The
second reading is a cumulative high-water mark. The first build includes
cold initialization.

| Template | Hours | Futures | Build seconds separate / shared | Solve seconds separate / shared | Peak MiB separate / shared |
|---|---:|---:|---:|---:|---:|
| eh_microgrid | 168 | 1 | 5.00 / 0.30 | 1.69 / 2.21 | 342 / 353 |
| eh_microgrid | 168 | 2 | 4.57 / 0.31 | 3.62 / 2.40 | 352 / 366 |
| eh_microgrid | 168 | 3 | 4.85 / 0.54 | 5.31 / 2.36 | 361 / 386 |
| eh_microgrid | 168 | 5 | 5.62 / 0.41 | 8.14 / 2.96 | 366 / 413 |
| eh_datacenter | 168 | 1 | 4.90 / 0.41 | 1.71 / 2.40 | 349 / 361 |
| eh_datacenter | 168 | 2 | 5.30 / 0.78 | 3.26 / 2.73 | 360 / 377 |
| eh_datacenter | 168 | 3 | 6.01 / 0.45 | 5.21 / 2.47 | 364 / 399 |
| eh_datacenter | 168 | 5 | 6.42 / 0.47 | 8.11 / 3.20 | 388 / 447 |
| eh_h2_hub | 168 | 3 | 10.19 / 0.35 | 6.95 / 3.36 | 363 / 395 |
| eh_microgrid | 8,760 | 2 | 5.36 / 0.50 | 21.21 / 22.46 | 994 / 1,805 |

The authorized full-year run was the two-future microgrid with a 6 GiB
address-space cap and a 60-minute timeout. At 8,760 hours and five
futures, the reviewer measured the microgrid with another solve running
alongside it. The microgrid took 37 s separately and 143 s shared, with
1,732 and 2,771 MiB peak RSS respectively. The five-future data centre
was still unfinished after nine minutes. [Reviewer observations](https://github.com/MLHaoChang/pypsa-eur/pull/3809#issuecomment-8281808845)

No three-future full-year result is available. Fresh three- and
five-future full-year comparisons require a separate compute scope
release. The two-future results are insufficient to estimate latency at
five futures.

## Verification and compatibility

The smoke script reconstructs cost from solved sizes, annualized rates,
dispatch, effective prices and snapshot weights, and checks it against
the solver objective. Missed energy is shedding dispatch times hours
when shedding is present. Both original templates passed one-future
equality with the separate solve. Repeats reproduced the one- and
three-future objectives, capacities and future costs.

In a two-hour hand check, 2 MW of reserved capacity at 100 EUR/MW costs
200 EUR. Mild operation costs 7 MWh × 3 EUR/MWh = 21 EUR. Severe operation
costs 8 MWh × 3 EUR/MWh plus 13 MWh × 1,000 EUR/MWh = 13,024 EUR. The shared
objective is 200 + (21 + 13,024)/2 = 6,722.50 EUR. The solver agrees and
the severe future sheds 13 MWh in this test.

Minimal cases reproduced with PyPSA 1.1.2, linopy 0.8.0 and HiGHS 1.16.1:

| Case | Result |
|---|---|
| Two investment periods (2030 and 2040), two hours each, two futures | `ok / optimal` |
| One committable generator, two hours, two futures | `KeyError: "not all values found in index 'scenario'"` |
| Two-hour annual CO₂ proxy, two futures | `ok / optimal`. With each hour representing 4,380 hours for emissions, the severe future reaches the cap of 30,660 t/year. |
| Two hours, two futures with `set_risk_preference(alpha=0.5, omega=0.5)` | `ok / optimal`. A 50/50 blend of mean operating cost and worst-half operating cost plus investment gives 9,973.25 EUR. |

The template cost and timing tables use the expected-cost setting. The
period probe verifies that the minimal multi-period case solves.

The app's commercial bindings for net energy groups and dispatch-changing
PPAs explicitly refuse scenario-indexed networks. Application semantics
for reserve, island operation, yearly limits and N-1 still need checking.
The PyPSA probes test the library directly.

## Reproduction

Run from `pypsa-gui/backend` in the pinned environment. For the two
original templates use 1, 2, 3 and 5 futures at 168 hours. Add `--check`
for one future. The JSON includes every sized asset. Use `--out` to
choose the path. The default is `one-model-futures.json` in the system
temporary directory.

```sh
PYTHONPATH=. python smoke/one_model_futures.py --template eh_microgrid --futures 1 --hours 168 --check --out /tmp/futures-one.json
PYTHONPATH=. python smoke/one_model_futures.py --template eh_datacenter --futures 5 --hours 168 --out /tmp/futures-five.json
PYTHONPATH=. python smoke/one_model_futures.py --template eh_h2_hub --futures 3 --hours 168 --out /tmp/futures-h2.json
PYTHONPATH=. python smoke/one_model_futures.py --template eh_microgrid --futures 2 --hours 8760 --out /tmp/futures-year.json
```

From the same directory, run this Python block in the pinned environment
with `PYTHONPATH=.` to reproduce the hand check and compatibility probes.

```python
from math import isclose

import pandas as pd
import pypsa

from smoke.one_model_futures import _apply_scenario, _measure


def site():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", "fuel", co2_emissions=1.0)
    n.add("Bus", "site")
    n.add("Load", "load", bus="site",
          p_set=pd.Series([6.0, 8.0], index=n.snapshots))
    n.add("Generator", "existing", bus="site", carrier="fuel",
          p_nom=4, capital_cost=100000, marginal_cost=3)
    n.add("Generator", "load_shedding", bus="site",
          p_nom=20, marginal_cost=1000)
    n.add("Generator", "reserved capacity", bus="site",
          p_nom_extendable=True, p_nom_min=2, p_nom_max=2,
          p_max_pu=0.0, capital_cost=100)
    return n


for case in ("expected", "two_periods", "committable", "co2", "cvar"):
    n = site()
    if case == "two_periods":
        n.set_investment_periods([2030, 2040])
    elif case == "committable":
        n.generators.at["existing", "committable"] = True
    elif case == "co2":
        n.snapshot_weightings.loc[:, "generators"] = 4380.0
        n.add("GlobalConstraint", "annual_co2", type="primary_energy",
              carrier_attribute="co2_emissions", sense="<=", constant=30660.0)
    n.set_scenarios({"mild": 0.5, "severe": 0.5})
    _apply_scenario(n, "mild", 0.5, 1.0, 1.0)
    _apply_scenario(n, "severe", 1.5, 1.0, 1.0)
    if case == "cvar":
        n.set_risk_preference(alpha=0.5, omega=0.5)
    try:
        status = n.optimize(solver_name="highs", solver_options={"threads": 1},
                            include_objective_constant=False,
                            multi_investment_periods=(case == "two_periods"))
    except KeyError as error:
        assert case == "committable"
        assert error.args == ("not all values found in index 'scenario'",)
        print(case, type(error).__name__, str(error))
        continue
    assert case != "committable"
    assert status == ("ok", "optimal")
    print(case, status, n.objective)
    if case == "expected":
        assert isclose(n.objective, 6722.50, abs_tol=1e-6)
        assert _measure(n, "severe")["missed_load_mwh"] == 13.0
    elif case == "co2":
        dispatch = n.generators_t.p.loc[:, ("severe", "existing")]
        tonnes = float(dispatch @ n.snapshot_weightings.generators)
        assert isclose(tonnes, 30660.0, abs_tol=1e-6)
        print("severe CO2 (t/year)", tonnes)
    elif case == "cvar":
        assert isclose(n.objective, 9973.25, abs_tol=1e-6)
```

## Proposal to the owner

**Not yet.** For the two main templates the shared model found one actual
sizing decision, the microgrid battery. The data centre built nothing,
and cross-evaluating the separate microgrid designs came within 0.1% of
the shared design on this cost basis. The hydrogen hub confirms that the
method can size other equipment. The available full-year evidence leaves
the five-future resource requirements uncertain, and application rules
need explicit scenario support.

A later screen could show one chosen design with separate MW and MWh,
the future weights, operating and total cost per future, missed MWh where
modeled, and the premium over each future's own separate optimum. It
could also show the improvement over the best dispatch-tested candidate
design. The production comparison should retain applicable app rules
when testing fixed designs in each future.

**Owner decision.** Keep the shared model as a prototype and evaluate
candidate designs with the existing separate-solve workflow
(recommended), or authorize a bounded follow-up to test representative
cases with multiple sizing decisions, application rules and full-year
resource limits? Revisit offering the shared model if those cases show
a material cost or feasibility gain over cross-evaluated separate
designs within an agreed latency and memory budget.
