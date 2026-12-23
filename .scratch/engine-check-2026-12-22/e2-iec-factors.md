<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The IEC factors behind our fault levels

Checked 2026-12-23 against published texts; pandapower does not count as a source, since part of our values come from it.

**Result:** one factor differs, the minimum voltage factor at low voltage: we use 0.95, the standard has had 0.90 since 2016. The others that decide a verdict are confirmed.

**Edition:** the current IEC 60909-0 is edition 3.0 of July 2026 [1]. It replaced edition 2.0 (2016), which replaced edition 1.0 (2001). Its foreword names restructured clauses and subscripts as the significant changes, and no factor. We did not have its full text. Our code names no edition.

| Factor | Ours | Where we use it | Published source | Verdict |
|---|---|---|---|---|
| c, maximum | 1.10 at every voltage | every maximum fault level; K_G, K_T | low voltage at 10 % tolerance [2]; above 1 kV [3] | confirmed |
| c, minimum, above 1 kV | 1.00 | minimum fault level, relay check, grid strength | [3] | confirmed |
| **c, minimum, up to 1 kV** | **0.95** | the same on low-voltage buses; test files for PSS/E and EMT | **0.90 at 10 % tolerance, 0.95 only at 6 %** [2]; "new" in the 2016 edition [4] | **differs** |
| κ (peak) | 1.02 + 0.98 exp(-3 R/X) | peak current ip | [5] eq. (16), [3] | confirmed |
| κ in a meshed grid | R/X at 20 Hz (50 Hz) or 24 Hz (60 Hz) | same | [5] method C | confirmed |
| μ (decay of a generator's current) | 0.84 + 0.26 exp(-0.26 x); 0.71 + 0.51 exp(-0.30 x); 0.62 + 0.72 exp(-0.32 x); 0.56 + 0.94 exp(-0.38 x), for 0.02, 0.05, 0.10 and 0.25 s; 1 when x is 2 or less | island relay check | [5] eq. (47), all eight numbers | confirmed, in the 1988 text |
| μ for switchgear | 1 | breaking current | μ is never above 1 | safe side |
| q (decay of a motor's current) | not used; motors count in full | breaking current, #3238 | [5] eq. (67): at most 1 | safe side |
| m (heat of the DC part) | (exp(4 f T ln(κ-1)) - 1) / (2 f T ln(κ-1)) | thermal current Ith | no independent text found; equals the integral of the decaying DC current to 10 digits in three cases | derived, text not found |
| n (heat of the AC part) | 1 | same | a current that decays gives less than 1 | safe side, text not found |
| K_G (generator) | Un/UrG x c / (1 + x''d sin φ) | gensets | [5] eq. (36), [6] | confirmed |
| K_T (transformer) | 0.95 c / (1 + 0.6 xT) | transformers | [7] | confirmed |
| Motors, R/X (#3238) | 0.10 above 1 kV, 0.42 up to 1 kV; drives that feed back: 3 times, 0.10 | maximum and peak | [5] 11.5.3.5. Above 1 kV it gives 0.15 for motors under 1 MW per pole pair; 0.10 gives the higher peak | confirmed; 0.10 is the safe side |
| Rated peak over rated short-time current | 2.5 at 50 Hz, 2.6 at 60 Hz | switchgear verdict | [8] 4.6, for a DC time constant of 45 ms | confirmed |
| Rated short-circuit duration | 1 s | thermal check of switchgear | [8] 4.7 | confirmed |
| Cable constant k, XLPE 90 to 250 °C | 143 copper, 94 aluminium | cable withstand | [9]; own calculation 143.1 and 94.5 | confirmed |

Not in the standard, our own assumption: 3 times rated current for a genset with field forcing, and the steady-state current of a genset (λ), which does not follow the standard's curves. Both are named as assumed in the results.

## What the difference does

A minimum current on a bus up to 1 kV comes out 5.6 % too high (0.95 / 0.90). That is the unsafe side: a relay can read "sees the fault" when it is just blind. Above 1 kV nothing changes. The nine templates have no relay.

**Fix:** `C_LV["min"]` in `gridspine/static/voltage_factor.py` (#3204) to 0.90, and the same in `handoff/test_battery.py:c_min` and the note `LV_C_NOTE`. pandapower has 0.95 built in, so the wrapper `calc_sc` has to correct it there. In the test files c_min makes the strongest grid, so 0.90 widens that range as well. Name the edition (2016 and 2026) in the assumptions.

## What stays open

- The 2026 text itself: c is confirmed for it [2]; μ and κ only in older editions.
- m and n: the formula is derived, not read. Annex B of the 2026 edition holds it.

Neither can turn a verdict that we know of. No owner decision is needed.

## What it takes to close E2's "not checked" list

| Item | What it takes |
|---|---|
| Typed values survive a solve, a copy, export and import | First. One test that types a value into every electrical field of a project and compares after each of the four steps; it needs only the app |
| IEC texts | Done here, except the two points above |
| Minimum one-phase and two-phase fault currents | The own sequence calculation that already checked the maximum, run with the minimum values |
| Earth-fault relays | The same calculation, with each relay's branch current by hand |
| Remedial walk, redispatch, angle limit | A five-bus case small enough to try every remedy, against the walk's choice |
| λ | The standard's curves (2016 or 2026 text), or a genset maker's decrement curve |
| Three-winding transformers, series capacitors | A hand case for each, star equivalent and -jXc, in load flow and fault |
| Generator reactive limits, slack sharing | Nothing to check: the flow has neither. Building them is new work |

## Sources

1. IEC 60909-0:2026, contents and foreword: https://www.vde-verlag.de/iec-normen/preview-pdf/info_iec60909-0%7Bed3.0%7Den.pdf
2. DIgSILENT knowledge base, on Table 1 of IEC 60909-0:2026: https://www.digsilent.de/en/faq-reader-powerfactory/why-are-the-results-of-short-citcuit-calculation-depending-on-max-voltage-tolerance.html
3. Schneider Electric, Cahier technique 158, figure 25 and the κ formula (older edition): https://sti.eduscol.education.fr/sites/eduscol.education.fr.sti/files/ressources/techniques/3357/3357-ect158.pdf
4. Elektropraktiker, "Planung von Elektroanlagen (Teil 4)", on the 2016 edition: https://www.elektropraktiker.de/nachrichten/nachricht/planung-von-elektroanlagen-teil-4?p=all
5. IS 13234:1992, the Indian edition of IEC 909:1988, full text: https://law.resource.org/pub/in/bis/S05/is.13234.1992.pdf
6. DIgSILENT, on K_G in the 2026 edition: https://faq.digsilent.de/en/faq-reader-powerfactory/why-are-the-results-for-short-circuit-calculation-different-depending-on-power-station-unit-detection-option.html
7. IET Hamburg, on K_T: https://iet-hamburg.de/kurzschlussstrom-berechnung/
8. IS/IEC 62271-1:2007, full text: https://law.resource.org/pub/in/bis/S05/is.iec.62271.1.2007.pdf (the 2017 edition was not read)
9. The adiabatic equation, table of k: https://mycableengineering.com/the-adiabatic-equation/

One source disagrees on c: https://mycableengineering.com/iec-60909-fault-calculations/ gives 0.95 at 10 % and names no edition for it. Two sources that name the later editions give 0.90.
