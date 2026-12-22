<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-22 (B): "not needed" for a capacitor bank that is needed, because another need stopped the loop

Status: needs-triage

**What is wrong.** Once one need has no candidate in the library, the least-cost loop makes one more check and stops. What that check finds wrong with the *other* needs is neither repaired nor listed.

**Numbers.** Campus of the joint test, 25 MW at power factor 0.85, band +-19.21 Mvar, cheapest transformer with 14 % impedance:

| Switchgear in the library | Reactive need | Reactive power at the connection | Listed as not met |
|---|---|---|---|
| 31.5 kA | 1 bank of 4 Mvar bought | 17.57 Mvar, pass | nothing |
| 2 kA (too weak) | **not needed** | 19.61 Mvar, **fail** | only the two switchgear needs |

The bank is in the same library both times. The compliance table on the page does show the fail; the investment table says "not needed" and the list of unmet needs, which also goes to the investment case, leaves it out.

**Line at fault.** `gridspine/static/campus_invest.py` `select_assets`: `if not fails or stop: break`.

**Fix.** Keep escalating the needs that still have candidates; stop when no need can move. Whatever still fails at the end is marked unresolved with its check. Test: the two rows above give the same bank.
