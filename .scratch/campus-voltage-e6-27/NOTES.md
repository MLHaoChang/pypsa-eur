# E6-27: notes from #3291 on the staged data centre's voltage

**Update, 28 Dec 2026.** The template no longer shows this case. Solved as the app solves it (its own settings and island
rows), it passes in all 504 hours: 0.9545 pu at the worst, `SITE_TRANSFO` out, 2035 hour 155, with one 5 Mvar capacitor bank
from 2035. The study reads the project's own files there, so the IT load has its own power factor (0.98 instead of the
general 0.95), which lowers the largest need from 24.9 to 19.6 Mvar, and the UPS counts as a UPS, which gives the site no
reactive power (inverters up to 3.0 Mvar instead of 7.6). The UPS is why the bank is bought. Without those files: 0.9528 pu,
hour 24, no bank. The figures below belong to a plan of the same cost from a bare `n.optimize`, in which the UPS battery recharges in other hours
(`.scratch/engine-prices/issues/03-equal-cost-battery-hours.md`). The fault in the search is still there: a user's project
can meet it.

**Case.** Template `eh_datacenter_staged`, generic grid code (`sagc_dc`), campus study with purchases. Period 2035, hour 24,
`SITE_TRANSFO` out: `IT_BUS` at 0.94897 pu, limit 0.95 (the campus's design band, assumed). 48 of 504 hours fail, all other
checks pass. Before every hour was judged (26 of 504), the study read "pass" at 0.95054 pu.

**Cause.** `campus_invest` buys `CAP_33_5M` (2 steps of 2.5 Mvar at `DC_MV`, 68,100 EUR) for the voltage. The dispatch
(`campus_invest_dispatch.csv`) leaves it at step 0 in all 504 hours, because it sets compensation for the reactive
power at the connection only. The row then ends "unresolved". No transformer of the template has tap data.

**That hour with one thing changed** (`solve_cases`, IT bus with `SITE_TRANSFO` out):

| Change | IT bus, pu | Q at the connection, Mvar |
|---|---|---|
| none (UPS inverter 1.13 Mvar) | 0.94897 | 18.95 |
| UPS inverter 1.5 Mvar | 0.95026 | 18.54 |
| UPS inverter 2 Mvar | 0.95201 | 17.98 |
| bank, 1 step | 0.95303 | 16.41 |
| bank, 2 steps | 0.95713 | 13.86 |
| site transformers, tap 1.25 % | 0.96169 | 18.88 |
| site transformers, tap 2.5 % | 0.97473 | 18.82 |
| import transformer, tap 1.25 % | 0.96254 | 18.79 |

The hour with the least IT load (2027, 130) with a 2.5 % tap: 1.011 pu, limit 1.05. The limit at the connection is
18.095 Mvar; an outage isn't judged against it today (CAP-RESERVE-2).

**The other hours.** `hour.py` finds 40 of the 48: it puts all of the inverters' reactive power on the UPS, while the study
may share it with the PV inverter. They lie between 0.94897 and 0.94998 pu. With one step of the bank all 40 pass, the
lowest at 0.95303. The other 8 are not solved here. Not checked: what the change does to the other checks.

**To run it again.** Run the campus study of the template (solved with a bare `n.optimize`, see the update),
then `python hour.py <run folder of the study>`. Its first line must give 0.94897.

**Conditions of GK GridSpine (12).** Banks and inverters may be set for a voltage, in outages too. In the normal case the
setting still holds the reactive band at the connection. Steps used in an outage must be ones that can be switched in time,
or already stand before it. A bank that no case uses leaves the purchase list and its cost. Plan to GK GridSpine first.
