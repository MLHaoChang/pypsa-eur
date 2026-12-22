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
