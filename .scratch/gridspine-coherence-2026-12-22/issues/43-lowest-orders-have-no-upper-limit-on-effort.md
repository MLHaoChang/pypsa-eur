<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 43 The exact cut orders have no upper limit on effort

Status: ready-for-agent
Size: S
Review: GK A (plan first) and Security
Source: Security review of #3505, 2026-12-29 (OK, this as a request for a next change)

## What

`fmeca.lowest_orders` (issue 38) runs inside a read request that holds the project's network lock, and nothing stops it on a very large diagram. Units of one size stay fast. Units that all differ in size do not (Security's measurements):

| Diagram | Time |
|---|---|
| 1 000 units of one size | 0.2 s |
| 400 units, all of different size, 10 groups | 9.8 s |
| 1 000 units, all of different size | 24 s (4.4 s in the measurement for #3505) |
| 2 000 units, all of different size | 90 s |

No template comes near this: each takes at most 0.003 s.

## Acceptance

- [ ] A highest effort, measured and named in the result, above which the rows read "not established". GK's condition for issue 38 holds: "not established" only beyond a limit that was measured.
- [ ] The limit is known before the calculation starts (from the number of different units and groups), not by a clock, so that the same diagram always reads the same.
- [ ] Below it every order stays exact.
- [ ] Agreed together with issue 42: the availability figures of the same table are slower still, and moving the calculation out of the lock may serve both.

## Files

`pypsa-gui/backend/services/adequacy/fmeca.py` (`lowest_orders`, `_reach`, `fmeca_table`), `pypsa-gui/backend/routers/results.py` (`_fmeca_payload`)
