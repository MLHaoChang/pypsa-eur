# One model for several futures

This prototype uses the shipped EH network builders with PyPSA 1.1.2,
linopy 0.8.0 and HiGHS 1.16.1. The common solve has one capacity vector and
separate dispatch in each equally weighted future. Each future scales load,
fuel price and renewable availability. All models use one solver thread.

## Size and time

Separate times sum the individual solves. Memory is process peak RSS after
the separate solves and again after the common solve in the same process.
The first build includes cold initialization. Treat build times as observed
elapsed times for these commands.

| Template | Hours | Futures | Build seconds separate / common | Solve seconds separate / common | Peak MiB separate / common |
|---|---:|---:|---:|---:|---:|
| eh_microgrid | 168 | 1 | 5.00 / 0.30 | 1.69 / 2.21 | 342 / 353 |
| eh_microgrid | 168 | 2 | 4.57 / 0.31 | 3.62 / 2.40 | 352 / 366 |
| eh_microgrid | 168 | 3 | 4.85 / 0.54 | 5.31 / 2.36 | 361 / 386 |
| eh_microgrid | 168 | 5 | 5.62 / 0.41 | 8.14 / 2.96 | 366 / 413 |
| eh_datacenter | 168 | 1 | 4.90 / 0.41 | 1.71 / 2.40 | 349 / 361 |
| eh_datacenter | 168 | 2 | 5.30 / 0.78 | 3.26 / 2.73 | 360 / 377 |
| eh_datacenter | 168 | 3 | 6.01 / 0.45 | 5.21 / 2.47 | 364 / 399 |
| eh_datacenter | 168 | 5 | 6.42 / 0.47 | 8.11 / 3.20 | 388 / 447 |
| eh_microgrid | 8,760 | 2 | 5.36 / 0.50 | 21.21 / 22.46 | 994 / 1,805 |

The long case repeats shorter template inputs to 8,760 hours where needed.
It has a 6 GiB address-space cap and a 60-minute timeout.

## Cost compared with separate futures

The representative-week cases keep the template's 8,760/168 objective and
generator weights. Their operating cost and shed energy are annualized from a
week, with unit storage weights. The 8,760-hour case uses unit hourly weights.
The two bases can produce different objectives at the same installed sizes.
The shipped templates balance fixed loads without modeled shedding. This
does not establish reliability under unmodeled outages.

| Template | Future | Separate cost | Common cost | Premium | Modeled missed MWh |
|---|---|---:|---:|---:|---:|
| eh_microgrid | f1 | 3,349,132.08 | 3,357,382.01 | 8,249.92 | 0.000 |
| eh_microgrid | f2 | 3,363,290.95 | 3,383,461.62 | 20,170.67 | 0.000 |
| eh_microgrid | f3 | 3,294,969.62 | 3,306,712.23 | 11,742.61 | 0.000 |
| eh_datacenter | f1 | 30,902,675.12 | 30,902,675.12 | 0.00 | 0.000 |
| eh_datacenter | f2 | 36,554,439.30 | 36,554,439.30 | -0.00 | 0.000 |
| eh_datacenter | f3 | 40,375,050.30 | 40,375,050.30 | 0.00 | 0.000 |

Every shared eh_microgrid capacity is within its separate range to 1e-6.

Every shared eh_datacenter capacity is within its separate range to 1e-6.

## Verification and recommendation

The cost reconstruction uses solved sizes, annualized rates, dispatched
quantities, effective time-varying prices and snapshot hours. It refuses an
unexplained difference from the solver objective. Existing fixed capacity
is outside the objective. Missed energy is shedding dispatch times hours.
Both templates passed one-future equality with the separate solve and
reproduced the same objective, capacities, and future values on a repeat.
The two-hour hand check charges 200 for 2 MW at 100/MW. Mild operation costs
7 MWh × 3 = 21. Severe operation costs 8 MWh × 3 plus 13 MWh × 1,000 = 13,024.
The common objective is 200 + (21 + 13,024)/2 = 6,722.50. The solver agrees
and the severe future records 13 MWh shed.

The minimal compatibility probes used PyPSA 1.1.2:
- Two investment periods. ok / optimal.
- One committable generator. KeyError / "not all values found in index 'scenario'".

The app rejects scenario-indexed networks in services/commercial/lp_bindings.py.
Reserve, island, annual-limit and N-1 integration are unverified. The
measurements use expected cost only. Keep this as a
prototype until those rules have explicit shared-design semantics. A later
screen could show one design with each future's operating cost, missed load
and premium over its separate optimum, alongside the weights.

## Reproduction

From the pinned backend environment, run for both templates with 1, 2, 3 and
5 futures. Add --check for one future. The JSON includes every sized unit.

    PYTHONPATH=. python smoke/one_model_futures.py --template eh_microgrid --futures 1 --hours 168 --check --out /tmp/futures-one.json
    PYTHONPATH=. python smoke/one_model_futures.py --template eh_datacenter --futures 3 --hours 168 --out /tmp/futures-three.json
    PYTHONPATH=. python smoke/one_model_futures.py --template eh_microgrid --futures 2 --hours 8760 --out /tmp/futures-year.json
