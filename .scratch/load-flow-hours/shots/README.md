<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

Real solves in the running app, on a two-bus network, in Guided and Expert.

| Shot | State |
|---|---|
| 1-partly | the flow solved 18 of 24 snapshots |
| 2-none | no snapshot has a solution |
| 3-above | the gas plant runs above its limit to supply the losses; `-dark` is the dark theme |
| 4-failed | the flow failed. `serve.py` makes it raise, since no known network still does |
| 5-dispatch | Dispatch with the AC power flow as source, for the project of shot 1 |

`serve.py` starts the API, `seed.py <folder>` makes the four projects, `shoot.mjs <folder> [shot] [dark]` takes the shots.
