<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 Concentrator: mill start method and its remedy

Status: ready-for-agent; session_01G7qCujfujxKpm3zCBww1Jf has it after 24, but it waits for nothing
Size: S
Review: GK GridSpine, UX for new words
Blocked by: -

A 6 MW mill motor starts direct on line (`MILL_START_METHOD = "dol"`, a demo value) at a connection of 150 MVA. The dip of 30 % is calculated correctly. By the same formula a soft starter gives about 15 % and a variable-speed drive about 1.6 %; the limit of 3 % is itself assumed.

1. Give start method and fault level a source, or choose a method that fits so weak a connection. Until then the fail stands, marked as resting on assumed data.
2. The failed check names its remedy: the start method, with the dip for each. More units are no remedy here.
