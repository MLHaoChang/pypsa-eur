<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Three ct/kWh wordings can put a wrong price in a project

Status: needs-triage

Follow-up to #3045 (owner decision SCU05-CTKWH-1), from its second pass. All three are in `pypsa-gui/backend/services/document_values_commercial.py`.

| Quote | Cited as | Today | Right |
| --- | --- | --- | --- |
| PPA price "7.25 ct/kWh" | EUR/MWh | applies 7.25, with only the note that the quote does not state the unit | 72.50, or a refusal that names ct/kWh |
| "1200 ct netto je kW/month" | EUR/kW/month | applies 1200, no note | 12, or a refusal |
| "Kosten in Euro (nicht Cent): 0.25 je kWh" | EUR/kWh | read as cents: refuses and points to ct/kWh, which applies 0.0025 | 0.25 |

## Causes

- The first: `_foreign_sub_unit` checks the quote against the sub-units declared for any item (`_DECLARED_MINOR`), not for the cited one. ct/kWh is declared for `per_kwh`, so a PPA price does not refuse it.
- The second: a cent word is only recognised for items that declare a cent unit, and `per_kw_month` declares none. `_SUB_UNIT` also needs the "je" right after "ct".
- The third: `_own_unit` takes the last money word before the number as its heading, and "nicht" is not read.

## Proposed fix

Refuse by name wherever a cent word heads or follows the number and the cited item has no cent unit. No new conversion: ct/kWh into a PPA price stays out unless the owner asks for it. For the third, a heading that names both euro and cent decides nothing, so the cited unit applies with a note. The plan goes to the gatekeeper first.
