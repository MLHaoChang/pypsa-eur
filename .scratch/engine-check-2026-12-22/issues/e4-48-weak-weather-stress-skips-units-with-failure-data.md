<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-48 The stress test with weak sun or wind skips units that have failure data

Status: in progress (values PR, session_01G7qCujivZVhezLxTxntsGc)
Rank: A
Found by: the failure-data builder, 2026-12-23

The reliability study's stress test with weak sun or wind leaves out every solar or wind park that has failure data. The figure then looks better than the stress asked for. With the sourced failure data, every park would have some, so the stress would be switched off in all templates.

**Done when:** the stress applies to a park with and without failure data alike; a test of its own on today's data shows the difference; templates before and after with the stress on.
