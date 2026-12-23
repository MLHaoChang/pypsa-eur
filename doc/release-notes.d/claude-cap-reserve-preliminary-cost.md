<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

* Feat(gridspine, pypsa-gui): The campus study buys capacitor banks, reactors and STATCOMs without a 20 % design margin: the grid operator's reactive limits at every hour decide, checked by load flow. The page shows the smallest distance to the limit per direction, each hour against its own limit, with everything in service; outages are not judged against it. Transformers and cables keep the 20 % margin, and the recommended Mvar is named an estimate.

* Feat(pypsa-gui): The campus equipment's cost reads "preliminary" until a joint optimisation has run to its end and still matches the study, and "incomplete" when the study could not meet every need. The mark goes with the cost to the investment page, the investment case and its report, the results workbook and the assistant. Each stored investment case with campus equipment asks for one new run.
