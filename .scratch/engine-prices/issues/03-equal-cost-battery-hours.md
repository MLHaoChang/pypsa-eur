# The campus study designs for one of several equally cheap plans

Status: needs-triage

Found in E5-31 (#3357) by `tests/test_run_profile_datacenter_shipped_campus.py`.

The staged data centre, solved with a bare `n.optimize`, has several plans of exactly the same cost
(454,842,424 EUR): the UPS battery may recharge at different hours, up to 10.5 MW, in 5 of 504 hours. Which one the
solver returns depends on details that should not matter. Here it was the price of gensets that are neither built nor run.

The campus study then designs the transformers for the plan it is given. For one of these plans the design holds the
0.95 pu voltage limit. For the other, IT_BUS falls to 0.9492 pu at (2035, hour 0) with SITE_TRANSFO out; the study adds
a capacitor bank that doesn't help and reads "unresolved".

Solved as the app does, with the template's settings and island rows, the study reads the same with both genset prices and the check passes
(0.9528 pu), so the shipped example is not affected. A user's own project can be.

Recommended by GK GridSpine (#3357): leave the solve alone, because even a small cost on battery use would change every
project's plan. Instead the campus result says it, when a check misses its limit while a battery recharges: another hour
may be as cheap.
