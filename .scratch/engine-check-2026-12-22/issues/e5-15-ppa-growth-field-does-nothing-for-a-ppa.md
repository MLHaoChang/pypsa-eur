<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-15 · D · The growth rate "ppa" has no effect on a PPA

Status: needs-triage

The finance inputs offer a growth rate named `ppa`. A power purchase contract and a contract for difference grow at the contract's own indexation instead, which is 0 % when not typed and so never falls back to this field. The IPP's NPV is 12 888 498.92 EUR with `ppa` at 0, 2, 5 % and left out (`e5-scripts/ppa_growth.py`). The field acts only on leases, demand response and energy-as-a-service, and on business-case lines set to follow it.

A user who raises it to model an indexed PPA sees nothing change and is not told why.

**Fix, for the builder.** Name the field after what it does ("Lease and service contracts") and say beside it that a PPA grows at the indexation set on the contract.
