<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-08 research record: candidate European tariff pilots (2026-12-18)

Rights: Energi Data Service data is CC BY 4.0 (EU-C03, owner clearance `common`, 2026-10-21; register id DK-TARIFF).
Access evidence: `https://api.energidataservice.dk/dataset/DatahubPricelist` answered 200 on 2026-12-18.
Energinet's own catalogue: `https://www.energinet.dk/media/ikylsqle/energinets-tarifkatalog-2026.pdf` (rights not yet recorded; used only to cross-check).

## Candidate 1: Energinet charges for a consumer connected at 132/150 kV: NO GO as "complete"

DataHub rows for GLN 5790000432752 valid 2026: effektabonnement (40022) 59 187 DKK/MW/year; system tariff (41000) 0.072 DKK/kWh; system subscription (41004) 187 DKK/year; elafgift transmission (TrEA-001) 0.008 DKK/kWh. These are all representable.
Blocker: the 2026 tariff catalogue (p. 8) says a transmission-connected consumer also pays a **nettabstarif of 1.42 % of the spot price per kWh**. The engine has no spot-indexed energy rate. DataHub code 40020 (0.038 DKK/kWh, "132/150 kV") is not in the 2026 catalogue and must not be billed in its place without Energinet confirming it.

## Candidate 2: a Danish DSO time-of-use tariff (TREFOR El-net, B lav, code BL10, GLN 5790000392261): NO GO as "complete"

Hourly prices (24 values) with weekday and weekend rows are representable. Danish public holidays (for example 24-26 December and 1 January) carry the weekend rows, and the engine has no holiday calendar. LG-08-05 requires such a schedule not to be called complete.

## Further search after the coordinator chose option A (2026-12-18)

- DataHub price list: Danish distribution tariffs are almost all hourly (PT1H) rows split by weekday/weekend and by dated holiday spans; daily-resolution (flat) network tariffs were not found for a DSO class. Not exhaustive: the API date filter does not select by validity, so a full scan was not done.
- ACM regional operators (Stedin, Enexis, Liander, Coteq, Rendo; 2026 decisions on acm.nl): the decision PDFs (checked: Stedin electricity 2026) hold allowed revenue only, no tariff table; the tariffs sit in a separate tariff-module workbook not yet read. These are new documents beyond the cleared EU-C09 TenneT decision, so they need an owner clearance before any value ships, and the product structure (monthly peak, contracted kW, any time-dependent charge) is unverified.

## Open options

B: ship the Energinet bundle with the spot-linked nettabstarif unsupported (partial, not complete).
C: close LG-08 as NO GO and commission an engine brief for holiday calendars and spot-indexed rates.
D: owner clears an ACM regional-operator 2026 tariff workbook, then check its structure for representability.
