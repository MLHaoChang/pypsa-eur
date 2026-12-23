<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-14 · The investment case charges the size that the site already has

Status: ready-for-agent

**What happened.** For an asset that may grow from a start size and has a price, the case charged the whole final size. The site it is compared with kept the start size for free, so the start size was bought on one side only.

**Rule (owner decision CASE-EXISTING-1).** The case charges only the size added. It asks per asset whether the start size is already on the site or bought by the project, and the NPV and the IRR read "not established" until that is answered. A start size bought by the project is charged in full, and the compared site does not have it.

**Templates.** Wind and PV of the hybrid plant start at 0; its figures do not change. The 10 MW fuel cell of both hydrogen hubs is bought (owner decision HUB-FC-1).
