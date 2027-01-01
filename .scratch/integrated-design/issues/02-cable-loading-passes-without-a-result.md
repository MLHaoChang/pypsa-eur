<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 The cable loading of the purchases can pass without a result

Status: ready-for-agent
Size: S
Review: GK GridSpine
Source: reviews of the switches slices, 22 December 2026; read in the code, not reproduced
Before: purchases open to a campus with switches

## What

`_compliance` in `gridspine/static/campus_invest.py` adds the row `cable_loading`:

- With no cable result at all the row reads "pass", also when the campus has cables.
- `idxmax` skips a cable without a loading (NaN), for example one on a board without supply. The others then pass for it.
- `status_with_measures` is a copy of the status as is.

A case without a load flow solution no longer passes (`hold_back_unsolved`). A cable without *supply* is the open part.

## Wanted

The row counts cables without a loading, names them, and does not pass beside them. "No cable" stays a pass. The status with measures comes from the state that was solved with them.

## Answer

Fixed on `claude/checks-cable-loading`: a cable in service without a loading figure is named and the row reads "unknown" (a failing cable still fails). Not counted: an open cable, a cable outside the studied years, and a board without supply in that hour. "No cable" stays a pass (issue 35). The status with measures already came from the state solved with them.
