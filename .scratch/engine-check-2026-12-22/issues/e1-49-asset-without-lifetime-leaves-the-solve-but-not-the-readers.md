<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-49 An asset without an entered lifetime leaves the solve, but the results still count it

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after E1-47; GK A rules first on the question below
Rank: GK A decides
Found by: its builder, while building E1-47, 2026-12-24

Build year 2030, no lifetime entered, upfront cost, periods 2030 and 2060. The default lifetime (25 years) takes the asset out of the solve before 2060, while the readers count it as in service. PyPSA takes the yearly cost and the end of service from the same lifetime column; investment budget and upfront cost read that column too.

**Question for GK A: which side is right after the default lifetime ends?**
1. The asset ends, the readers follow the solve, and the result says that the 25 years are assumed and can be changed. No service without a cost.
2. The asset runs on (its builder's proposal), the yearly cost stays the one of the default lifetime. Then what does the service after 25 years cost, and who sees that it is assumed?

**In both cases:** solve, readers, budget, upfront cost and finance use one lifetime and one end of service; the assumed lifetime is named (SOURCE-FLAG-1). Lengthening the lifetime only for the solve is out: it lowers the yearly cost (about 7 % at 7 % interest over 31 instead of 25 years). Test: the case above; one with an entered lifetime (unchanged); existing plant without build year.

**Ruling GK A, 2026-12-24:** rank A, option 1. The asset ends after the assumed 25 years, all results follow the solve, and the assumed lifetime is named. An old plant that leaves the plan only because of that assumption is named before the solve.
