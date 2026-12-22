<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 69 — An ordinary queued solve writes the pack's settings but not the pack's pin

Status: needs-triage
Type: task
Likely files: pypsa-gui/backend/services/solve_queue.py; pypsa-gui/backend/routers/projects.py (`_save_context`)

With a market pack applied and not yet saved, an ordinary queued solve writes the config that holds the pack's values and leaves the pin pending on the open project. The next save writes it; a restart before that loses it, and the values then read as typed by the user. Reproduced while building issue 66: with a pending pin on the open project, an ordinary queued solve ends with the pin still pending and no `market_pack.json`. The assistant's captured solve writes the pin with the config.

The job solves the config it was queued with, so a fix must check that the pin still belongs to that config.
