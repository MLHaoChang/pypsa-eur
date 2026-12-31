# Process walk 05: Renewables IPP: the shipped template carries the warning 'Export pays more than import after storage losses'

Status: needs-triage (rechecked 2026-12-22 on f11b1555: reworded, still shown on the shipped template); partly done (#2455), checked 2026-12-30; left: The warning now says grid charging can be intended, but the untouched example still opens with it.
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

The `eh_ipp_hybrid` template prices import and export on the same day-ahead series on purpose, so the battery can charge from the grid and arbitrage (spec 3: 'import_price_ref = da_base ... arbitrage is valued correctly'). Preflight `commercial.arbitrage_loop_via_storage` compares the cheapest import hour (-31.44, 9 May) with the dearest export hour (184.46, 1 Feb) and warns 'the run will trade through the grid, not only store the site's own output ... Check the export price against the tariff'. It shows in Expert Issues (shot 30) and at the top of Guided section 7 on a project nobody has edited.

## Why it matters

A first-time user is told the setup looks wrong when it is the example working as designed, and 'if the tariff really pays this, the result is real' invites them to change correct data. With any varying price series the check fires, so it carries no information for this template.

## Suggested fix

Owner call: either mark the warning as expected when the template declares grid charging (an `intended` flag on the template), or reword it for storage that may charge from the grid ('arbitrage is on: the battery earns the spread between hours'). Engine file (`services/commercial/preflight.py`), GK B.

Files: pypsa-gui/backend/services/commercial/preflight.py:562 _materialised_cross_interval
