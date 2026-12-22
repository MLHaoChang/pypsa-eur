# Staged projects: the certificate's per-stage shortfall is 0 while the total is 87.6 h/yr

Status: ready-for-human
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`eh_microgrid_staged` in the app: `lole_h_per_horizon` 1576.8, `by_period` 2027/2030/2035 all 0.0.
Cause: `services/adequacy/critical_feeders.py` `compose` (and `bound_undrawn`) match `str(label)` against `by_period` keys, but the MC keys them by integer period, so the feeder is added to the total only.
Repro (`repro/by_period_int_keys.py` on the audit branch) prints `str 60.0 {20, 40}` and `int 60.0 {0, 0}`.
Fix (~6 lines): match on `str(key)`. Adequacy code: plan to GK A first. No screen found that shows `by_period` today.

## Comments

GK A (66), plan verdict, 2026-12-22, verbatim:

> False passes plan 1 (stage certificate period keys), GO with K1–K6. Record this GO verbatim in the issue file under ## Comments (GK A (43)).
>
> K1 (pairing never fails silently): match on the period value, not str(): 2030, "2030" and 2030.0 must pair, so map both sides through one normaliser (the network's own investment_periods values). If the MC reports every period but a block pairs with no key, refuse by name, naming the period and the MC's keys. Don't drop into the whole-horizon branch: that silent fall-through is this bug. Test it with int network periods against str MC keys, and with float against int.
> K2 (the partial case, GK A (59) 6): when the MC reports only some periods, the whole-horizon fallback may stay for the total. But by_period entries are then hub-only, while the total includes the pocket. Mark each one with a named "pocket not composed per stage" reason, or withhold it, and never leave it reading as certified. Test it.
> K3 (the total moves): say which case holds. If the MC's hours are indexed over the whole horizon, periods are disjoint, so the union over the horizon equals the sum of per-period unions and nothing moves. If they are hour-of-year indices, the old union merged the same hour across periods, and the sum is the right one. Give the before/after per shipped staged template in the PR body, and pin one with a literal.
> K4 (weights): the stages must sum to the total under the MC's own weighting, per-period counts against per-year averages × years. Use the MC's own convention, never a re-derived one. The study-level test asserts Σ stages == total with that weighting, and pins the interval bounds per stage too.
> K5 (readers): re-check the readers of by_period (eh_study.py:722 and any report or export). A stored certificate keeps its old zeros until re-run, because a read never rewrites (GK A (60) 1). The release note says to re-run staged certifications.
> K6: tests red on master 7f170830, as listed. mutants.py on critical_feeders.compose, bound_undrawn and the helper, with survivors argued (GK A (63) 1). One release-note fragment. SAGC-1.
