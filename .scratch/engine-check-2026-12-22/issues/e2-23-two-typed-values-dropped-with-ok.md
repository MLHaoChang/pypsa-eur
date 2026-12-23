<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-23 The API answers "saved" and drops two kinds of value

Status: ready-for-agent
Rank: D
Size: S

**What.** Seen at the API; the form in the app offers a list for the first and was not tried for the second.

1. A transformer type that does not exist is stored as empty, with status 200. The same for a line is refused by name.
2. The lifetime or yearly cost share of an investment part (battery power, for one) sent before its price is not stored, with status 200. Sent together with the price it is stored; the price alone is refused with the reason.

**Who meets it.** The assistant and scripts, which take "200" as saved.

**Fix.** Refuse the first by name, as for a line. For the second, store the value or say that the price is missing.
