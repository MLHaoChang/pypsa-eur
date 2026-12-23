Status: ready-for-agent

# E1-26: a stage's capital counts from the first period on

With size limits per period, the solve builds an asset in stages, one per build year, and folds them into the asset afterwards. The cost breakdown then charges the whole size from the asset's own build year on: too much for every stage that comes later, and too long for a stage that retires inside the horizon.

Found by the second pass on #3218: limits of 2 MW in 2030 and 3 MW in 2035 gave a total 43.15 above the objective. None of the nine templates has limits per period, so none of their figures is wrong.

## Wanted

- Each stage costs from its build year to the end of its life, on every surface that spreads capital over the periods.
- The size that stood before keeps the asset's own build year.
- The breakdown's total equals the objective, tested over all nine templates.

## Not here

- The cost per kg of hydrogen and ammonia (`lcoh.py`, `lcoa.py`) follows by itself once #3232 is in: it reads the same years in service. A test for it belongs in the change that lands second.
- The finance case refuses limits per period, as before.
