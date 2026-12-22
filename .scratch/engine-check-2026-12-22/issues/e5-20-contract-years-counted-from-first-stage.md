<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-20 · A · A contract on plant from a later stage loses its first years, or is never paid

Status: needs-triage

**Wrong.** A contract's length counts from the start of the whole case, not from the start of the plant it covers (`services/finance/cashflow.py:214`, `k` from the first stage). In a staged project a contract on plant that starts in 2035, in a case that starts in 2027, has already used eight years.

`eh_microgrid_staged`, 1 000 000 EUR a year on `pv_new_2035`, case years 2026 to 2044:

| Contract length | Years paid | Right | NPV added, shown | NPV added, right |
|---|---|---|---|---|
| 5 years | none, no message | 2035-2039 | 0 | about 1.8 m EUR |
| 10 years | 2035, 2036 | 2035-2044 | 793 948 EUR | 3 084 236 EUR |

For 10 years a note says the contract "pays until 2036"; for 5 years there is nothing, because the note is written only for years that are paid. Projects built in one stage are right.

**Routes.** (1) The engine (`e5-scripts/tenor.py`), with the contract as typed and with the lost years added back. (2) By hand: ten payments in 2035-2044 at the case's discount rate are worth 4 087 788 EUR before tax against 1 052 283 EUR for the two paid. (The 5-year "right" value is the hand figure of 2 386 352 EUR before tax, less tax at the same share as for 10 years.)

The contract form has no start date, so the user cannot correct it except by typing a longer contract.

**Owner's choice.**
1. (Recommended) Count from the start of the contract's plant (the earliest, if it covers several), and add an optional start year for contracts signed otherwise.
2. Only add the start year, empty meaning the start of the case, and say on the form which year that is.

**Test.** The table above; and a contract that is never paid always raises a message.

## Plan (22 December). Built, but not merged before the owner's answer

**Rule.** A contract's years count from its own first year:

1. The start year typed on the contract, if there is one.
2. Otherwise the first year of its plant: the earliest stage actually built. A stage with 0 MW does not count.
3. Otherwise the start of the case: contracts without plant (retail, demand response) and plant that already stands.

The contract pays from its first year to first year + length − 1, within the case.

| Case | First year | What is said |
|---|---|---|
| Plant from 2035, 10 years | 2035 | pays 2035 to 2044 |
| Typed start 2030, plant from 2035, 10 years | 2030 | pays 2035 to 2039; five years pass before the plant exists |
| Typed start before the case | as typed | the years before the case are used up |
| Length runs past the case | | pays until the last year of the case, then is cut |
| Ends before the plant or after the case | | **never paid**, in the report's warnings |

**Whose plant.** `asset_cod` names only what the owner invests in. For leased or third-party plant the year comes from the network's build year and installed size.

**Changes.**

1. `models/commercial.py`: an optional `start_year` on every contract with a length (PPA, contract for difference, lease, energy-as-a-service, retail). Empty by default, so stored contracts stay valid.
2. `finance_case.py`: works out each contract's first year and puts it on its lines (`TemplateLine.start_year`, empty when it is the start of the case, so the hash of single-stage cases stays the same). Stored staged cases read out of date through the rule `contract_first_year` (mechanism in E5-08's plan).
3. `cashflow.py`: counts the length from there. The flag `contract_ends` becomes `contract_pays:<contract>:<first>:<last>`, with `contract_never_paid:<contract>` and `contract_cut_by_horizon:<contract>:<year>`.
4. `timeline.py`: refuses nothing new.
5. Contract form and report: first and last paid year; the start-year field, with the year used when it is empty.

**Other places that read the length.** Only `cashflow.py` and `timeline.py` read a contract's length. The debt's length is a separate field.

**Growth.** Prices are already stated in each period's year and grow from there. A later first year does not change the price of a given year.

**Tests, red first.** The table in the finding, all four cells; the five rows above; 0 MW in 2027 and 40 MW in 2035 counts from 2035; plant of two stages in one contract; leased plant; retail; a single-stage case unchanged to the cent and with the same hash; a contract never paid always raises the message.

**Shipped templates.** No staged template has a contract with a length, to be confirmed by the measured table.

## Finance ruling (22 December), over the plan where they differ

Approved for building after the owner's answer; the hand figures match. An indexed contract without a base year restarts its price each period (`indexed()`): count from the contract's first year, or refuse. A baseload contract pays nothing before its first year.
