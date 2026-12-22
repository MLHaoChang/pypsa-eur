# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-12: the Results Summary's readiness line when the grid checks after the run fail. Run from pypsa-gui/backend."""
from services.adequacy.grid_readiness import readiness_count
s = {"pass": 5, "warn": 0, "fail": 0, "unknown": 2, "assumed": 3, "red_flags": 0, "pass_after_mitigation": 0}
for rows in (None, [{"status_with_measures": "fail", "detail": "x"}] * 3 + [{"status_with_measures": "pass", "detail": "x"}]):
    c = readiness_count(s, rows); print(c["after_run"]); [print("   ", k, "|", v) for k, v in c["text"].items()]
