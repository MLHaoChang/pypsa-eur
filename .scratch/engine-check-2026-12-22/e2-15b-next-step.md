<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-15, rating assumptions as inputs: unfinished, no pull request yet

Stands on #3115. Six study settings go from the panel to the engine: voltage drop, load power factor, fault duration
(cables and switchgear), rated short-time duration, breaking-current factor, heat factor. Types pass.

Left:
- Four tests in `CampusElectricalPanel.test.tsx` compare the whole settings object: add the six keys. New page tests.
- Backend tests: refusals by name, the values reach the schedule ("declared"), 0.2 s gives a smaller section than 1 s,
  an old saved run still counts as fresh. Router and byte-identity tests compare the settings too.
- The `n` row for cables in `test_campus_ratings.py`, generated catalogue files, release note, pictures, pre-push check.
- The conductor stays fixed: the library's cables are aluminium, so a study-wide "copper" would overstate them.
