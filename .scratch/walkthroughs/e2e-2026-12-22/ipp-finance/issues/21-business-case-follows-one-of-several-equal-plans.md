# The business case follows one of several plans that cost the same

Status: needs-triage
Severity: wrong or unstable figure
Area: IPP and investment

## What I saw

HiGHS 1.16.1 (#3496) gives the single-year H2 hub the same cost (6,461,640 EUR a year) and the same sizes as 1.14.0, but
another split between wind farm and solar park. The business case reads that split:

| Project NPV before tax | 1.14.0 | 1.16.1 |
|---|---|---|
| With the grey hydrogen purchase | 9,130,180 | 9,150,106 |
| Without it | 12,807,558 | 12,948,785 (+1.1 %) |

Solar ages 0.5 % a year in this example and wind does not, so the split between them moves the value. The value after
tax moves too (-1,065,792 to -1,050,761).

Nothing says that the figure depends on which of the equal plans the solver returns. Eight of the nine templates have
such plans. Found by `tests/test_eh_staged_hubs.py`
and `tests/test_template_finance_defaults.py`.

## Suggested fix (GK A, #3496)

One of two: the case chooses between equal plans by a fixed rule, or it says how far the figure can move between them.
Related: `.scratch/engine-prices/issues/03-equal-cost-battery-hours.md`, where the campus study has the same trouble; a
small cost in the solve would change every project's plan.
