# Compare per-asset LCOH counts output on the objective weights

Status: done
Severity: minor
Area: reports / compare economics (found while fixing issue 12)
Source: Reports 12 builder, from GK B (88) R3 on issue 12

## What

`services/compare/economics.py`'s per-asset LCOH divides by `output_t = |p0| x efficiency x weights`, where `weights` is the objective column. `services/results/lcoh.py` counts H2 on the generators column (`energy_weights`), the energy basis `services/period_utils.snapshot_weights` prescribes. Where the two columns differ (representative-week runs), the two LCOH figures differ by objective / generators. With objective 2 and generators 3, Compare shows 67.9 EUR/MWh_H2 and Results shows 45.3 EUR/MWh_H2 for the same electrolyser.

Also, the Compare figure counts |p0|, so reverse flow counts as output, while lcoh.py counts only p0 > 0.

## Repro

`tests/test_lcoh_time_varying_vom.py::_network()`, which has unequal weights, compared with `test_the_lcoh_and_the_economics_figure_agree_on_an_hourly_vom`. That test runs with equal weights for this reason.

## Resolution

Both figures count output through `services.compare.economics.link_output_t` (p0 > 0 x efficiency x generators weight). Pinned in `tests/test_lcoh_time_varying_vom.py` with objective 2 / generators 3, a reverse-flow hour, and two periods; the agree test now runs on unequal weights. The same PR moves every VOM figure to one rule (`vom_t`): negative prices booked on both paths, a non-finite hour books only itself.
