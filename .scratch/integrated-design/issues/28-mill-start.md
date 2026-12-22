<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 Concentrator: mill start method and its remedy

Status: PR #3117 open (22 December), session_01G7qCuk3U2uW1Dzu6ubSdNa. After it: the motor-start and restart gates read "not evaluated", no motor data for crusher and flotation, 150 MVA still assumed
Size: S
Review: GK GridSpine, UX for new words
Blocked by: -

A 6 MW mill motor starts direct on line (`MILL_START_METHOD = "dol"`, a demo value) at a connection of 150 MVA. The dip of 30 % is calculated correctly. By the same formula a soft starter gives about 15 % and a variable-speed drive about 1.6 %; the limit of 3 % is itself assumed.

1. Give start method and fault level a source, or choose a method that fits so weak a connection. Until then the fail stands, marked as resting on assumed data.
2. The failed check names its remedy: the start method, with the dip for each. More units are no remedy here.
