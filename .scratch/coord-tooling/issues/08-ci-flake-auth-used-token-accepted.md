<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# CI flake: auth test accepts an already-used password token

Status: needs-triage
Review: GK B
Size: S
Source: #2635 (te 55) CI, GUI backend shard 2/8 on 0e32d052

## What

`pypsa-gui/backend/tests/test_auth_api.py::test_set_password_rejects_already_used_token` failed once (`assert 200 == 400`: the second use of a token was accepted). It passed on the one re-run and passes 3/3 locally in isolation, so it may be order-dependent under xdist.

## Comments
