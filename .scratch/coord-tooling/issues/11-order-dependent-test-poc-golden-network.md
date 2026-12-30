<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Order-dependent test: `test_poc_is_none_when_no_grid_import_link`

Status: done (#3461); merged 2026-12-28, checked against master 2026-12-30
Review: GK B
Size: S
Source: a random-order run on #3084; fails the same way on master 05ac647b

## What

`pypsa-gui/backend/tests/test_physical_quantities_seam.py::test_poc_is_none_when_no_grid_import_link` fails when `test_poc_flows_when_a_link_is_tagged_grid_import` runs before it: `pq["poc"]` holds the `electrolyzer` link instead of `None`. The second test sets `eh_role = "grid_import"` on the network from the `golden` fixture, and that network is shared between tests.

Reproduce, from `pypsa-gui/backend`:

    F=tests/test_physical_quantities_seam.py
    python -m pytest $F::test_poc_flows_when_a_link_is_tagged_grid_import $F::test_poc_is_none_when_no_grid_import_link

## Done when

- the command above passes, with each test getting a network no other test has changed, and no assertion weakened.

## Comments
